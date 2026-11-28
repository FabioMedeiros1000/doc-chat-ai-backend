import logging
from dataclasses import replace
from functools import partial
from typing import Callable

from fastapi import UploadFile
from agno.agent import RunOutput
from agno.exceptions import ModelProviderError
from agno.run.base import RunStatus
from openai import APIError

from schemas.chat_request import ChatRequest
from schemas.chat_router_decision import ChatRoute, ChatRouterDecision
from schemas.chat_history_delete_response import ChatHistoryDeleteResponse
from schemas.chat_message_item import ChatMessageItem
from schemas.chat_response import ChatResponse
from schemas.upload_response import UploadResponse
from schemas.delete_response import DeleteResponse
from schemas.file_item import FileItem
from api import usage
from api.chat_progress import ROUTING, SEARCHING, Emit, consume_agent_stream, emit_status
from api.agno_session_cleanup import delete_agno_sessions_for_user
from api.chat_history.store import ChatHistoryStore
from api.exceptions import AgentError, IncompatibleDocumentsError, InvalidApiKeyError
from api.ingestion.constants import MAX_USER_STORAGE_BYTES
from api.ingestion.orchestrator import UploadOrchestrator
from api.ingestion.job_store import JobStore
from api.ingestion.reindexer import Reindexer
from api.provider_errors import FALLBACK_STATUS, provider_error, status_of
from celery_app import celery_app
from config.env_settings import get_settings
from config.llm_settings import LLMSelection, get_embedder, resolve_key
from config.providers import FALLBACK_PROVIDER_ID, PROVIDERS, parse_embedding_ref
from vectordb.files_repository import FileRepository

from agents.chat_responder import get_chat_responder_agent, get_chat_router_agent
from db.session import get_session
from vectordb.knowledge import KnowledgeProvider

logger = logging.getLogger(__name__)

SEARCH_UNAVAILABLE = "Busca nos documentos indisponível"
NO_COMPATIBLE_DOCUMENTS = (
    "Nenhum dos seus documentos foi indexado com o modelo de embedding atual, então não posso consultá-los. "
    "Reindexe um documento na lista \"Seus documentos\" ou envie o arquivo novamente."
)


class LeiService:
    def __init__(self, upload_orchestrator: UploadOrchestrator | None = None) -> None:
        self._upload_orchestrator = upload_orchestrator or UploadOrchestrator()
        self._knowledge_provider = KnowledgeProvider()
        self._file_repository = FileRepository()
        self._job_store = JobStore()
        self._chat_history_store = ChatHistoryStore()
        self._usage_store = usage.UsageStore()
        self._reindexer = Reindexer()

    def check_chat_request(self, payload: ChatRequest, selection: LLMSelection) -> str:
        """Recusas que precisam virar erro HTTP antes de qualquer resposta. Devolve o userHash."""
        user_hash = payload.userHash.strip() if payload.userHash else ""
        if not user_hash:
            raise AgentError("userHash is required.")

        if selection.api_key is None:
            self._usage_store.ensure_within_limit(user_hash, usage.CHAT)

        if payload.documentIds:
            self._validate_selected_documents(user_hash, payload.documentIds, selection)

        return user_hash

    def chat(self, payload: ChatRequest, selection: LLMSelection) -> ChatResponse:
        user_hash = self.check_chat_request(payload, selection)
        return self.answer_chat(user_hash, payload, selection)

    def answer_chat(
        self,
        user_hash: str,
        payload: ChatRequest,
        selection: LLMSelection,
        emit: Emit | None = None,
    ) -> ChatResponse:
        """Roteia, responde e grava. Com emit, avisa o progresso e envia o texto aos poucos."""
        selected_document_ids = payload.documentIds or []
        uses_app_key = selection.api_key is None
        if emit:
            emit_status(emit, ROUTING)

        route = ChatRoute.KNOWLEDGE
        router_answer: str | None = None
        chat_selection = selection
        try:
            router_result, chat_selection = self._run_chat(
                selection,
                lambda current: get_chat_router_agent(current).run(input=payload.question, user_id=user_hash),
            )
            if uses_app_key:
                self._record_chat_usage(user_hash, router_result)
            router_content = router_result.content
            if isinstance(router_content, ChatRouterDecision):
                route = router_content.route
                router_answer = router_content.answer
            else:
                logger.warning("Roteador sem saida estruturada (modelo %s): %.200s", selection.chat_model, router_content)
        except InvalidApiKeyError:
            raise
        except Exception:
            logger.warning("Falha no roteador (modelo %s)", selection.chat_model, exc_info=True)
            route = ChatRoute.KNOWLEDGE

        model = "router-small"
        run_id = None
        metrics = None
        if route == ChatRoute.SOCIAL:
            content = (
                router_answer.strip()
                if isinstance(router_answer, str) and router_answer.strip()
                else "Ola! Posso ajudar com perguntas sobre os documentos enviados."
            )
        else:
            result = self._answer_with_documents(
                user_hash, payload.question, selected_document_ids, selection, chat_selection, emit
            )
            if result is None:
                content = NO_COMPATIBLE_DOCUMENTS
            else:
                content = result.content if isinstance(result.content, str) else str(result.content)
                metrics = result.metrics
                model = result.model
                run_id = result.run_id
                if uses_app_key:
                    self._record_chat_usage(user_hash, result)

        self._chat_history_store.create_message(
            user_hash=user_hash,
            role="user",
            content=payload.question,
            status="completed",
            model=model,
            run_id=run_id,
        )
        self._chat_history_store.create_message(
            user_hash=user_hash,
            role="assistant",
            content=content,
            status="completed",
            model=model,
            run_id=run_id,
            input_tokens=getattr(metrics, "input_tokens", None) if uses_app_key else None,
            output_tokens=getattr(metrics, "output_tokens", None) if uses_app_key else None,
            total_tokens=getattr(metrics, "total_tokens", None) if uses_app_key else None,
        )

        return ChatResponse(answer=content)

    def _validate_selected_documents(self, user_hash: str, document_ids: list[str], selection: LLMSelection) -> None:
        ready = self._file_repository.list_ready_content_hashes_for_user(user_hash)
        if any(doc_id not in ready for doc_id in document_ids):
            raise AgentError("Invalid documentIds for user.")

        compatible = self._file_repository.list_ready_documents_by_model(user_hash).get(selection.embedding_ref, [])
        if any(doc_id not in compatible for doc_id in document_ids):
            raise IncompatibleDocumentsError(
                "Um documento selecionado foi indexado com outro modelo de embedding. "
                "Reindexe o documento ou desmarque-o."
            )

    def _record_chat_usage(self, user_hash: str, result: RunOutput) -> None:
        self._usage_store.record(user_hash, usage.CHAT, getattr(result.metrics, "total_tokens", None))

    def _run_chat(
        self,
        selection: LLMSelection,
        run: Callable[[LLMSelection], RunOutput],
    ) -> tuple[RunOutput, LLMSelection]:
        """
        Executa um agente. Se o provedor padrao falhar, repete com o de fallback (so com a chave do app).
        Devolve tambem a selecao que atendeu.
        """
        try:
            return self._checked_run(run, selection), selection
        except (ModelProviderError, APIError) as exc:
            fallback = self._fallback_for(selection, exc)
            if fallback is None:
                raise provider_error(PROVIDERS[selection.provider_id].label, exc) from exc
            logger.warning("Falha em %s (%s); usando %s", selection.chat_model, status_of(exc), fallback.chat_model)

        try:
            return self._checked_run(run, fallback), fallback
        except (ModelProviderError, APIError) as exc:
            label = PROVIDERS[fallback.provider_id].label
            raise provider_error(label, exc, "O provedor reserva também falhou") from exc

    def _checked_run(self, run: Callable[[LLMSelection], RunOutput], selection: LLMSelection) -> RunOutput:
        result = run(selection)
        if result.status == RunStatus.error:
            raise ModelProviderError(message=str(result.content))
        return result

    def _fallback_for(self, selection: LLMSelection, error: Exception) -> LLMSelection | None:
        fallback = PROVIDERS[FALLBACK_PROVIDER_ID]
        if (
            selection.api_key is not None
            or selection.provider_id == fallback.id
            or status_of(error) not in FALLBACK_STATUS
            or not getattr(get_settings(), fallback.app_key_setting)
        ):
            return None
        return replace(selection, provider_id=fallback.id, chat_model=fallback.default_chat_model)

    def _build_search_source(
        self,
        user_hash: str,
        content_hashes: list[str],
        selection: LLMSelection,
    ) -> tuple:
        provider, _, _ = parse_embedding_ref(selection.embedding_ref)
        key = resolve_key(provider, selection.provider_id, selection.api_key)
        on_usage = None
        if not key.owned_by_user:
            self._usage_store.ensure_within_limit(user_hash, usage.EMBEDDING)
            on_usage = partial(self._usage_store.record, user_hash, usage.EMBEDDING)
        return selection.embedding_ref, get_embedder(selection.embedding_ref, key.value, on_usage), content_hashes

    def _answer_with_documents(
        self,
        user_hash: str,
        question: str,
        document_ids: list[str],
        selection: LLMSelection,
        chat_selection: LLMSelection,
        emit: Emit | None = None,
    ) -> RunOutput | None:
        """Busca so nos documentos do modelo de embedding atual. None quando existem documentos, mas nenhum serve."""
        grouped = self._file_repository.list_ready_documents_by_model(user_hash, set(document_ids) or None)
        compatible = grouped.get(selection.embedding_ref, [])
        if grouped and not compatible:
            return None

        knowledge = None
        names: dict[str, str] = {}
        if compatible:
            source = self._build_search_source(user_hash, compatible, selection)
            knowledge = self._knowledge_provider.get_search_knowledge(user_hash, [source])
            if emit:
                names = self._file_repository.get_document_names(user_hash, compatible)

        def run(current: LLMSelection) -> RunOutput:
            agent = get_chat_responder_agent(knowledge=knowledge, selection=current)
            arguments = {
                "input": question,
                "user_id": user_hash,
                "knowledge_filters": {"meta_data.hash": document_ids} if document_ids else None,
            }
            if emit is None:
                return agent.run(**arguments)

            if knowledge is not None:
                emit_status(emit, SEARCHING, list(names.values()))
            events = agent.run(**arguments, stream=True, stream_events=True, yield_run_output=True)
            return consume_agent_stream(events, emit, knowledge, names)

        try:
            result, _ = self._run_chat(chat_selection, run)
        finally:
            # O Agno engole falhas da busca; sem isto a resposta sairia sem os documentos
            if knowledge is not None and knowledge.vector_db.errors:
                _, error = knowledge.vector_db.errors[0]
                label = PROVIDERS[selection.provider_id].label
                raise provider_error(label, error, SEARCH_UNAVAILABLE) from error

        return result

    async def enqueue_upload(
        self,
        file: UploadFile,
        selection: LLMSelection,
        userHash: str | None = None,
    ) -> UploadResponse:
        if not userHash or not userHash.strip():
            raise AgentError("userHash is required.")
        normalized_user_hash = userHash.strip()

        provider, _, _ = parse_embedding_ref(selection.embedding_ref)
        key = resolve_key(provider, selection.provider_id, selection.api_key)
        if not key.owned_by_user:
            self._usage_store.ensure_within_limit(normalized_user_hash, usage.EMBEDDING)

        result = await self._upload_orchestrator.enqueue_upload(
            file,
            normalized_user_hash,
            embedding_ref=selection.embedding_ref,
            max_bytes=MAX_USER_STORAGE_BYTES,
        )

        if not result.is_existing and result.job_id:
            celery_app.send_task("process_upload", args=[result.job_id, selection.api_key])

        return UploadResponse(
            success=result.success,
            message=result.message,
            job_id=result.job_id,
            status=result.status,
        )

    def process_upload_job(self, job_id: str, api_key: str | None = None) -> None:
        self._upload_orchestrator.process_upload_job(job_id, api_key=api_key)

    def enqueue_reindex(self, content_hash: str, userHash: str, selection: LLMSelection) -> UploadResponse:
        user_hash = userHash.strip()
        jobs = self._job_store.find_jobs_by_content_hash(user_hash, content_hash, status="ready")
        if not jobs:
            raise AgentError("Documento não encontrado ou ainda em processamento.")
        if any(job.embedding_model == selection.embedding_ref for job in jobs):
            return UploadResponse(
                success=True,
                message="O documento já usa o modelo atual.",
                job_id=jobs[0].job_id,
                status="ready",
            )

        provider, _, _ = parse_embedding_ref(selection.embedding_ref)
        key = resolve_key(provider, selection.provider_id, selection.api_key)
        if not key.owned_by_user:
            self._usage_store.ensure_within_limit(user_hash, usage.EMBEDDING)

        for job in jobs:
            self._job_store.update_job(job.job_id, status="processing", error_message="")
        try:
            celery_app.send_task(
                "reindex_document",
                args=[user_hash, content_hash, selection.embedding_ref, selection.api_key],
            )
        except Exception:
            for job in jobs:
                self._job_store.update_job(job.job_id, status="ready")
            raise

        return UploadResponse(success=True, message="Reindexação iniciada.", job_id=jobs[0].job_id, status="processing")

    def reindex_document(self, user_hash: str, content_hash: str, target_ref: str, api_key: str | None = None) -> None:
        self._reindexer.reindex(user_hash, content_hash, target_ref, api_key=api_key)

    def list_files(self, userHash: str, selection: LLMSelection) -> list[FileItem]:
        return self._file_repository.list_files_for_user(userHash, selection.embedding_ref)

    def list_chat_history(self, userHash: str) -> list[ChatMessageItem]:
        return self._chat_history_store.get_messages_for_user(userHash)

    def delete_chat_history(self, userHash: str) -> ChatHistoryDeleteResponse:
        normalized_user_hash = userHash.strip() if userHash else ""
        if not normalized_user_hash:
            raise AgentError("userHash is required.")

        session = get_session()
        try:
            delete_agno_sessions_for_user(session, normalized_user_hash)
            deleted_count = self._chat_history_store.delete_messages_for_user_in_session(
                session, normalized_user_hash
            )
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        return ChatHistoryDeleteResponse(
            success=True,
            message="Chat history deleted successfully.",
            deleted_count=deleted_count,
            user_hash=normalized_user_hash,
        )

    def delete_file(self, file_id: str, userHash: str) -> DeleteResponse:
        if not userHash or not userHash.strip():
            raise AgentError("userHash is required.")
        if not file_id or not file_id.strip():
            raise AgentError("file_id is required.")

        normalized_user_hash = userHash.strip()
        normalized_file_id = file_id.strip()
        content_hash = (
            normalized_file_id.replace("upload_", "", 1)
            if normalized_file_id.startswith("upload_")
            else normalized_file_id
        )

        self._file_repository.delete_file_for_user(normalized_user_hash, content_hash)
        self._job_store.delete_jobs_for_user(normalized_user_hash, content_hash)

        return DeleteResponse(
            success=True,
            message="File deleted successfully.",
            content_hash=content_hash,
        )
