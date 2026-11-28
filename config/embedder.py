from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from agno.knowledge.embedder.openai import OpenAIEmbedder

UsageCallback = Callable[[int], None]


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


@dataclass
class StrictEmbedder(OpenAIEmbedder):
    """OpenAIEmbedder que propaga erros (o do Agno devolve vetor vazio) e informa o consumo."""

    on_usage: Optional[UsageCallback] = None
    last_error: Optional[Exception] = None
    _query_cache: Dict[str, List[float]] = field(default_factory=dict)

    def _params(self, payload) -> dict:
        params = {"input": payload, "model": self.id, "encoding_format": self.encoding_format}
        if self.id.startswith("text-embedding-3"):
            params["dimensions"] = self.dimensions
        return params

    def _read(self, response, texts: List[str]) -> Tuple[List[List[float]], Optional[dict]]:
        data = response.data or []
        vectors = [item.embedding for item in data]
        if len(vectors) != len(texts) or any(len(vector) != self.dimensions for vector in vectors):
            raise ValueError(
                f"Resposta de embedding inesperada do modelo {self.id}: "
                f"{len(vectors)} vetores de dimensao {len(vectors[0]) if vectors else 0}, "
                f"esperados {len(texts)} de dimensao {self.dimensions}."
            )
        usage = response.usage.model_dump() if response.usage else None
        if self.on_usage:
            reported = (usage or {}).get("total_tokens")
            self.on_usage(reported or sum(estimate_tokens(text) for text in texts))
        return vectors, usage

    def _embed(self, texts: List[str]) -> Tuple[List[List[float]], Optional[dict]]:
        try:
            return self._read(self.client.embeddings.create(**self._params(texts)), texts)
        except Exception as exc:
            self.last_error = exc
            raise

    async def _async_embed(self, texts: List[str]) -> Tuple[List[List[float]], Optional[dict]]:
        try:
            return self._read(await self.aclient.embeddings.create(**self._params(texts)), texts)
        except Exception as exc:
            self.last_error = exc
            raise

    def get_embedding(self, text: str) -> List[float]:
        # A mesma pergunta pode ser buscada mais de uma vez na mesma requisicao
        if text not in self._query_cache:
            self._query_cache[text] = self._embed([text])[0][0]
        return self._query_cache[text]

    def get_embedding_and_usage(self, text: str):
        vectors, usage = self._embed([text])
        return vectors[0], usage

    async def async_get_embedding(self, text: str) -> List[float]:
        return (await self._async_embed([text]))[0][0]

    async def async_get_embedding_and_usage(self, text: str):
        vectors, usage = await self._async_embed([text])
        return vectors[0], usage

    async def async_get_embeddings_batch_and_usage(self, texts: List[str]):
        all_vectors: List[List[float]] = []
        all_usage: List[Optional[dict]] = []
        for start in range(0, len(texts), self.batch_size):
            batch = texts[start : start + self.batch_size]
            vectors, usage = await self._async_embed(batch)
            all_vectors.extend(vectors)
            all_usage.extend([usage] * len(vectors))
        return all_vectors, all_usage
