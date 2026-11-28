from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Set

from qdrant_client.http.models import FieldCondition, Filter, MatchValue
from sqlalchemy import select

from api.exceptions import AgentError
from config.providers import describe_embedding_ref
from db.models import IngestionJob
from db.session import get_session
from schemas.file_item import FileItem
from vectordb.client_factory import VectorDbClientFactory
from vectordb.collections import collection_name


# Documentos enviados antes disso foram divididos com perda de texto
LOSSLESS_CHUNKING_SINCE = datetime(2026, 11, 27)


class FileRepository:
    def __init__(self, client_factory: VectorDbClientFactory | None = None) -> None:
        self._client_factory = client_factory or VectorDbClientFactory()

    def list_files_for_user(self, user_hash: str, current_ref: str) -> List[FileItem]:
        if not user_hash or not user_hash.strip():
            raise AgentError("userHash is required.")

        session = get_session()
        try:
            stmt = (
                select(IngestionJob)
                .where(IngestionJob.user_hash == user_hash.strip())
                .order_by(IngestionJob.updated_at.desc())
            )
            jobs = list(session.execute(stmt).scalars().all())
        finally:
            session.close()

        if not jobs:
            return []

        seen_hashes: Dict[str, bool] = {}
        items: List[FileItem] = []
        # Havendo o mesmo documento em dois modelos, mostra o compativel
        for job in sorted(jobs, key=lambda item: item.embedding_model != current_ref):
            if job.status == "ready" and job.content_hash:
                if seen_hashes.get(job.content_hash):
                    continue
                seen_hashes[job.content_hash] = True
            items.append(
                FileItem(
                    id=job.content_hash if job.status == "ready" else None,
                    name=job.filename,
                    status=job.status,
                    job_id=job.job_id,
                    error_message=job.error_message or None,
                    embedding_model=describe_embedding_ref(job.embedding_model),
                    compatible=job.embedding_model == current_ref,
                    recommend_reupload=job.created_at.replace(tzinfo=None) < LOSSLESS_CHUNKING_SINCE,
                )
            )
        return items

    def list_ready_content_hashes_for_user(self, user_hash: str) -> Set[str]:
        if not user_hash or not user_hash.strip():
            raise AgentError("userHash is required.")

        session = get_session()
        try:
            stmt = (
                select(IngestionJob.content_hash)
                .where(IngestionJob.user_hash == user_hash.strip())
                .where(IngestionJob.status == "ready")
                .where(IngestionJob.content_hash.is_not(None))
            )
            rows = list(session.execute(stmt).scalars().all())
        finally:
            session.close()

        return {row for row in rows if row}

    def list_ready_documents_by_model(self, user_hash: str, content_hashes: Set[str] | None = None) -> Dict[str, List[str]]:
        """embedding_ref -> hashes dos documentos prontos indexados com ele."""
        session = get_session()
        try:
            stmt = (
                select(IngestionJob.embedding_model, IngestionJob.content_hash)
                .where(IngestionJob.user_hash == user_hash.strip())
                .where(IngestionJob.status == "ready")
                .where(IngestionJob.content_hash.is_not(None))
                .distinct()
            )
            if content_hashes:
                stmt = stmt.where(IngestionJob.content_hash.in_(content_hashes))
            rows = list(session.execute(stmt).all())
        finally:
            session.close()

        grouped: Dict[str, List[str]] = {}
        for embedding_ref, content_hash in rows:
            grouped.setdefault(embedding_ref, []).append(content_hash)
        return grouped

    def get_document_names(self, user_hash: str, content_hashes: List[str]) -> Dict[str, str]:
        """content_hash -> nome do arquivo."""
        session = get_session()
        try:
            stmt = (
                select(IngestionJob.content_hash, IngestionJob.filename)
                .where(IngestionJob.user_hash == user_hash.strip())
                .where(IngestionJob.content_hash.in_(content_hashes))
            )
            rows = list(session.execute(stmt).all())
        finally:
            session.close()

        return {content_hash: filename for content_hash, filename in rows}

    def _list_models_for_document(self, user_hash: str, content_hash: str) -> Set[str]:
        session = get_session()
        try:
            stmt = (
                select(IngestionJob.embedding_model)
                .where(IngestionJob.user_hash == user_hash)
                .where(IngestionJob.content_hash == content_hash)
            )
            return set(session.execute(stmt).scalars().all())
        finally:
            session.close()

    def delete_file_for_user(self, user_hash: str, content_hash: str) -> None:
        if not user_hash or not user_hash.strip():
            raise AgentError("userHash is required.")
        if not content_hash or not content_hash.strip():
            raise AgentError("content_hash is required.")

        client = self._client_factory.get_client()
        try:
            for embedding_ref in self._list_models_for_document(user_hash.strip(), content_hash.strip()):
                name = collection_name(user_hash.strip(), embedding_ref)
                if not self._client_factory.collection_exists(client, name):
                    continue
                client.delete(
                    collection_name=name,
                    points_selector=Filter(
                        must=[
                            FieldCondition(
                                key="meta_data.hash",
                                match=MatchValue(value=content_hash.strip()),
                            )
                        ]
                    ),
                )
        except Exception as exc:
            raise AgentError(f"Error deleting file for user: {str(exc)}") from exc
