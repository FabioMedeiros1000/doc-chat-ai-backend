import logging
from functools import partial

from fastapi import UploadFile
from agno.agent import RunOutput
from agno.exceptions import ModelProviderError
from agno.run.base import RunStatus
from openai import AuthenticationError, RateLimitError

from schemas.chat_request import ChatRequest
from schemas.chat_router_decision import ChatRoute, ChatRouterDecision
from schemas.chat_history_delete_response import ChatHistoryDeleteResponse
from schemas.chat_message_item import ChatMessageItem
from schemas.chat_response import ChatResponse
from schemas.upload_response import UploadResponse
from schemas.delete_response import DeleteResponse
from schemas.file_item import FileItem
from api import usage
from api.agno_session_cleanup import delete_agno_sessions_for_user
from api.chat_history.store import ChatHistoryStore
from api.exceptions import AgentError, InvalidApiKeyError, ProviderRateLimitError
from api.ingestion.constants import MAX_USER_STORAGE_BYTES
from api.ingestion.orchestrator import UploadOrchestrator
from api.ingestion.job_store import JobStore
from celery_app import celery_app
from config.llm_settings import LLMSelection, get_embedder, resolve_key
from config.providers import parse_embedding_ref
from vectordb.files_repository import FileRepository

from agents.chat_responder import get_chat_responder_agent, get_chat_router_agent
from db.session import get_session
from vectordb.knowledge import KnowledgeProvider

logger = logging.getLogger(__name__)

INVALID_KEY_MESSAGE = "Chave de API inválida ou sem permissão para o provedor."
RATE_LIMIT_MESSAGE = "O provedor do modelo recusou a requisição por limite de uso. Tente novamente mais tarde."


NO_CREDITS_MESSAGE = "A conta no provedor do modelo está sem créditos."


def _provider_error(status_code: int | None, message: str) -> Exception:
    lowered = message.lower()
    # A OpenAI responde 429 e a OpenRouter 402 quando falta saldo
    if status_code == 402 or "insufficient_quota" in lowered or "no credits" in lowered:
        return ProviderRateLimitError(NO_CREDITS_MESSAGE)
    if status_code == 401 or "incorrect api key" in lowered or "invalid_api_key" in lowered:
        return InvalidApiKeyError(INVALID_KEY_MESSAGE)
    if status_code == 429 or "rate limit" in lowered:
        return ProviderRateLimitError(RATE_LIMIT_MESSAGE)
    return AgentError(f"Error executing model provider: {message}")


class LeiService:
    def __init__(self, upload_orchestrator: UploadOrchestrator | None = None) -> None:
        self._upload_orchestrator = upload_orchestrator or UploadOrchestrator()
        self._knowledge_provider = KnowledgeProvider()
        self._file_repository = FileRepository()
        self._job_store = JobStore()
        self._chat_history_store = ChatHistoryStore()
        self._usage_store = usage.UsageStore()

    def chat(self, payload: ChatRequest, selection: LLMSelection) -> ChatResponse:
        user_hash = payload.userHash.strip() if payload.userHash else ""
        if not user_hash:
            raise AgentError("userHash is required.")
        selected_document_ids = payload.documentIds or []

        uses_app_key = selection.api_key is None
        if uses_app_key:
            self._usage_store.ensure_within_limit(user_hash, usage.CHAT)

        if selected_document_ids:
            valid_hashes = self._file_repository.list_ready_content_hashes_for_user(user_hash)
            invalid_ids = sorted(doc_id for doc_id in selected_document_ids if doc_id not in valid_hashes)
            if invalid_ids:
                raise AgentError("Invalid documentIds for user.")

        route = ChatRoute.KNOWLEDGE
        router_answer: str | None = None
        try:
            chat_router = get_chat_router_agent(selection)
            router_result: RunOutput = chat_router.run(
                input=payload.question,
                user_id=user_hash,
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

        if route == ChatRoute.SOCIAL:
            content = (
                router_answer.strip()
                if isinstance(router_answer, str) and router_answer.strip()
                else "Ola! Posso ajudar com perguntas sobre os documentos enviados."
            )
            model = "router-small"
            run_id = None
            metrics = None
        else:
            result = self._answer_with_documents(user_hash, payload.question, selected_document_ids, selection)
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

    def _record_chat_usage(self, user_hash: str, result: RunOutput) -> None:
        self._usage_store.record(user_hash, usage.CHAT, getattr(result.metrics, "total_tokens", None))

    def _build_search_sources(
        self,
        user_hash: str,
        document_ids: list[str],
        selection: LLMSelection,
    ) -> list:
        """Um embedder por modelo presente nos documentos consultados."""
        grouped = self._file_repository.list_ready_documents_by_model(user_hash, set(document_ids) or None)
        sources = []
        for embedding_ref, content_hashes in grouped.items():
            provider, _, _ = parse_embedding_ref(embedding_ref)
            key = resolve_key(provider, selection.provider_id, selection.api_key)
            on_usage = None
            if not key.owned_by_user:
                self._usage_store.ensure_within_limit(user_hash, usage.EMBEDDING)
                on_usage = partial(self._usage_store.record, user_hash, usage.EMBEDDING)
            sources.append((embedding_ref, get_embedder(embedding_ref, key.value, on_usage), content_hashes))
        return sources

    def _answer_with_documents(
        self,
        user_hash: str,
        question: str,
        document_ids: list[str],
        selection: LLMSelection,
    ) -> RunOutput:
        sources = self._build_search_sources(user_hash, document_ids, selection)
        knowledge = self._knowledge_provider.get_search_knowledge(user_hash, sources) if sources else None
        agent = get_chat_responder_agent(knowledge=knowledge, selection=selection)

        try:
            result: RunOutput = agent.run(
                input=question,
                user_id=user_hash,
                knowledge_filters={"meta_data.hash": document_ids} if document_ids else None,
            )
        except AuthenticationError as exc:
            raise InvalidApiKeyError(INVALID_KEY_MESSAGE) from exc
        except RateLimitError as exc:
            raise _provider_error(429, str(exc)) from exc
        except ModelProviderError as exc:
            raise _provider_error(exc.status_code, str(exc)) from exc

        # Sem isto, uma falha na busca viraria uma resposta sem os documentos
        if knowledge is not None and knowledge.vector_db.errors:
            _, error = knowledge.vector_db.errors[0]
            raise _provider_error(getattr(error, "status_code", None), str(error)) from error
        if result.status == RunStatus.error:
            raise _provider_error(None, str(result.content))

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

    def list_files(self, userHash: str) -> list[FileItem]:
        return self._file_repository.list_files_for_user(userHash)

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
