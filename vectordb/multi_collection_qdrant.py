from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from agno.filters import FilterExpr
from agno.knowledge.document import Document

from vectordb.filtered_qdrant import FilteredQdrant

# Constante usual do Reciprocal Rank Fusion
RRF_K = 60


class MultiCollectionQdrant(FilteredQdrant):
    """
    Busca somente leitura em uma colecao por modelo de embedding e junta os resultados pela posicao,
    porque as notas de similaridade de modelos diferentes nao sao comparaveis.
    """

    def __init__(self, *args, sources: Sequence[Tuple[FilteredQdrant, List[str]]], **kwargs):
        super().__init__(*args, **kwargs)
        # (colecao, hashes dos documentos indexados com o modelo dela)
        self._sources = list(sources)
        # Knowledge.search engole excecoes, entao o chamador consulta esta lista
        self.errors: List[Tuple[FilteredQdrant, Exception]] = []
        # Trechos da ultima busca, para avisar de quais documentos vieram
        self.last_results: List[Document] = []

    def exists(self) -> bool:
        # Impede o Knowledge de criar colecoes vazias durante uma busca
        return True

    def search(
        self,
        query: str,
        limit: int = 5,
        filters: Optional[Union[Dict[str, Any], List[FilterExpr]]] = None,
    ) -> List[Document]:
        scores: Dict[str, float] = {}
        documents: Dict[str, Document] = {}

        for source, content_hashes in self._sources:
            try:
                if not source.client.collection_exists(source.collection):
                    continue
                results = source.search(query=query, limit=limit, filters={"meta_data.hash": content_hashes})
            except Exception as exc:
                self.errors.append((source, exc))
                raise

            for position, document in enumerate(results, start=1):
                key = document.content
                scores[key] = scores.get(key, 0.0) + 1.0 / (RRF_K + position)
                documents.setdefault(key, document)

        ranked = sorted(scores, key=scores.__getitem__, reverse=True)
        self.last_results = [documents[key] for key in ranked[:limit]]
        return self.last_results

    async def async_search(
        self,
        query: str,
        limit: int = 5,
        filters: Optional[Union[Dict[str, Any], List[FilterExpr]]] = None,
    ) -> List[Document]:
        return self.search(query=query, limit=limit, filters=filters)
