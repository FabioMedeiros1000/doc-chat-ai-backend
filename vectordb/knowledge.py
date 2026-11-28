from __future__ import annotations

from typing import List, Sequence, Tuple

from agno.knowledge.knowledge import Knowledge

from config.embedder import StrictEmbedding
from vectordb.connection import VectorDbConnection
from vectordb.filtered_qdrant import FilteredQdrant


# Trechos devolvidos por busca (o padrao do Agno e 10)
SEARCH_MAX_RESULTS = 5


class KnowledgeProvider:
    def __init__(self, vector_db_connection: VectorDbConnection | None = None) -> None:
        self._vector_db_connection = vector_db_connection or VectorDbConnection()

    def _build(self, userHash: str, vector_db: FilteredQdrant) -> Knowledge:
        return Knowledge(
            name=userHash,
            description=f"Vector store do usuario com a hash {userHash}",
            vector_db=vector_db,
            max_results=SEARCH_MAX_RESULTS,
        )

    def get_indexing_knowledge(self, userHash: str, embedding_ref: str, embedder: StrictEmbedding) -> Knowledge:
        return self._build(userHash, self._vector_db_connection.get_vector_db(userHash, embedding_ref, embedder))

    def get_search_knowledge(
        self,
        userHash: str,
        sources: Sequence[Tuple[str, StrictEmbedding, List[str]]],
    ) -> Knowledge:
        return self._build(userHash, self._vector_db_connection.get_search_db(userHash, sources))
