import asyncio
from pathlib import Path
from typing import Dict

from agno.knowledge.reader.markdown_reader import MarkdownReader
from qdrant_client.http.models import FieldCondition, Filter, MatchValue

from api.exceptions import AgentError
from api.ingestion.chunking import LosslessRecursiveChunking
from api.provider_errors import provider_error
from config.embedder import StrictEmbedding
from config.providers import parse_embedding_ref
from vectordb.knowledge import KnowledgeProvider


class Indexer:
    def __init__(self, knowledge_provider: KnowledgeProvider | None = None) -> None:
        self._knowledge_provider = knowledge_provider or KnowledgeProvider()

    async def index_markdown_file(
        self,
        path: Path,
        content_hash: str,
        metadata: Dict,
        userHash: str,
        embedding_ref: str,
        embedder: StrictEmbedding,
    ) -> None:
        try:
            reader = MarkdownReader(
                chunking_strategy=LosslessRecursiveChunking(chunk_size=700, overlap=100)
            )
            knowledge = self._knowledge_provider.get_indexing_knowledge(userHash, embedding_ref, embedder)

            await knowledge.add_content_async(
                name=f"upload_{content_hash}",
                path=path,
                reader=reader,
                metadata=metadata,
                skip_if_exists=True,
            )
            # O Agno apenas registra falhas de indexacao, entao conferimos o resultado
            indexed = await self._has_points(knowledge.vector_db, content_hash)
        except Exception as e:
            raise AgentError(f"Error indexing file: {str(e)}") from e

        if embedder.last_error is not None or not indexed:
            provider, _, _ = parse_embedding_ref(embedding_ref)
            error = embedder.last_error or "nada foi indexado"
            raise AgentError(str(provider_error(provider.label, error, "Falha ao indexar o documento")))

    async def _has_points(self, vector_db, content_hash: str) -> bool:
        query = Filter(must=[FieldCondition(key="meta_data.hash", match=MatchValue(value=content_hash))])
        # A gravacao no Qdrant e assincrona (wait=False)
        for _ in range(20):
            if vector_db.client.collection_exists(vector_db.collection):
                if vector_db.client.count(collection_name=vector_db.collection, count_filter=query).count:
                    return True
            await asyncio.sleep(0.5)
        return False
