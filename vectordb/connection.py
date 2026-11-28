from __future__ import annotations

from typing import List, Sequence, Tuple

from qdrant_client.http.models import Distance

from config.embedder import StrictEmbedding
from config.env_settings import get_settings
from vectordb.collections import collection_name
from vectordb.filtered_qdrant import FilteredQdrant
from vectordb.multi_collection_qdrant import MultiCollectionQdrant


class VectorDbConnection:
    def __init__(self, settings=None) -> None:
        self._settings = settings or get_settings()

    def get_vector_db(self, userHash: str, embedding_ref: str, embedder: StrictEmbedding) -> FilteredQdrant:
        """Colecao de um unico modelo, usada na indexacao e como fonte de busca."""
        return FilteredQdrant(
            collection=collection_name(userHash, embedding_ref),
            url=self._settings.QDRANT_URL,
            embedder=embedder,
            distance=Distance.COSINE,
        )

    def get_search_db(
        self,
        userHash: str,
        sources: Sequence[Tuple[str, StrictEmbedding, List[str]]],
    ) -> MultiCollectionQdrant:
        """sources: (embedding_ref, embedder, hashes dos documentos)."""
        collections = [
            (self.get_vector_db(userHash, ref, embedder), content_hashes)
            for ref, embedder, content_hashes in sources
        ]
        # A colecao base nao e consultada; o Agno exige apenas nome e embedder
        return MultiCollectionQdrant(
            collection=userHash,
            url=self._settings.QDRANT_URL,
            embedder=sources[0][1],
            distance=Distance.COSINE,
            sources=collections,
        )
