"""
Gera vetores com outro modelo a partir dos trechos ja guardados no Qdrant, sem precisar do arquivo original.
Os vetores antigos so sao apagados depois que os novos forem conferidos.
"""

from __future__ import annotations

import asyncio
from functools import partial

from qdrant_client.http.models import FieldCondition, Filter, MatchValue, PointStruct

from api import usage
from api.exceptions import AgentError
from api.ingestion.job_store import JobStore
from api.provider_errors import provider_error
from config.embedder import estimate_tokens
from config.llm_settings import get_embedder, resolve_key
from config.providers import parse_embedding_ref
from vectordb.client_factory import VectorDbClientFactory
from vectordb.collections import collection_name
from vectordb.connection import VectorDbConnection


def _document_filter(content_hash: str) -> Filter:
    return Filter(must=[FieldCondition(key="meta_data.hash", match=MatchValue(value=content_hash))])


class Reindexer:
    def __init__(
        self,
        job_store: JobStore | None = None,
        usage_store: usage.UsageStore | None = None,
        client_factory: VectorDbClientFactory | None = None,
        connection: VectorDbConnection | None = None,
    ) -> None:
        self._job_store = job_store or JobStore()
        self._usage_store = usage_store or usage.UsageStore()
        self._client_factory = client_factory or VectorDbClientFactory()
        self._connection = connection or VectorDbConnection()

    def reindex(self, user_hash: str, content_hash: str, target_ref: str, api_key: str | None = None) -> None:
        """Os registros do documento devem estar como 'processing'. Voltam para 'ready' com sucesso ou falha."""
        jobs = self._job_store.find_jobs_by_content_hash(user_hash, content_hash, status="processing")
        if not jobs:
            return
        try:
            self._reindex(user_hash, content_hash, target_ref, api_key, jobs)
        except Exception as exc:
            for job in jobs:
                self._job_store.update_job(job.job_id, status="ready", error_message=f"Reindexação falhou: {exc}"[:500])

    def _reindex(self, user_hash, content_hash, target_ref, api_key, jobs) -> None:
        client = self._client_factory.get_client()
        source_refs = {job.embedding_model for job in jobs} - {target_ref}
        points = self._read_points(client, user_hash, content_hash, source_refs)
        if not points:
            raise AgentError("Nenhum trecho guardado para este documento. Envie o arquivo novamente.")

        provider, _, _ = parse_embedding_ref(target_ref)
        key = resolve_key(provider, provider.id, api_key)
        texts = [point.payload["content"] for point in points]
        on_usage = None
        if not key.owned_by_user:
            self._usage_store.ensure_within_limit(
                user_hash, usage.EMBEDDING, extra_tokens=sum(estimate_tokens(text) for text in texts)
            )
            on_usage = partial(self._usage_store.record, user_hash, usage.EMBEDDING)
        embedder = get_embedder(target_ref, key.value, on_usage=on_usage)

        try:
            vectors, _ = asyncio.run(embedder.async_get_embeddings_batch_and_usage(texts))
        except Exception as exc:
            raise provider_error(provider.label, exc) from exc

        target = self._connection.get_vector_db(user_hash, target_ref, embedder)
        if not client.collection_exists(target.collection):
            target.create()
        try:
            client.upsert(
                collection_name=target.collection,
                wait=True,
                points=[
                    PointStruct(id=point.id, vector=vector, payload=point.payload)
                    for point, vector in zip(points, vectors)
                ],
            )
            written = client.count(collection_name=target.collection, count_filter=_document_filter(content_hash)).count
            if written < len({point.id for point in points}):
                raise AgentError("Os novos vetores não foram gravados por completo.")
        except Exception:
            client.delete(collection_name=target.collection, points_selector=_document_filter(content_hash))
            raise

        for job in jobs:
            self._job_store.update_job(job.job_id, status="ready", error_message="", embedding_model=target_ref)
        for ref in source_refs:
            name = collection_name(user_hash, ref)
            if client.collection_exists(name):
                client.delete(collection_name=name, points_selector=_document_filter(content_hash))

    def _read_points(self, client, user_hash, content_hash, source_refs) -> list:
        for ref in source_refs:
            name = collection_name(user_hash, ref)
            if not client.collection_exists(name):
                continue
            points, _ = client.scroll(
                collection_name=name,
                scroll_filter=_document_filter(content_hash),
                limit=10000,
                with_payload=True,
                with_vectors=False,
            )
            if points:
                return points
        return []
