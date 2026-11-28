"""
Embedders com o mesmo contrato: propagam erros (os do Agno podem devolver vetor vazio), conferem a
dimensao, enviam em lote e informam o consumo.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from agno.knowledge.embedder.google import GeminiEmbedder
from agno.knowledge.embedder.openai import OpenAIEmbedder
from google.genai import types

UsageCallback = Callable[[int], None]

# O Agno usa get_embedding para a pergunta e os demais metodos para os documentos
QUERY = "query"
DOCUMENT = "document"


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


class StrictEmbedding:
    """Contrato comum. A classe concreta implementa _request e _async_request."""

    def _request(self, texts: List[str], purpose: str) -> Tuple[List[List[float]], Optional[int]]:
        raise NotImplementedError

    async def _async_request(self, texts: List[str], purpose: str) -> Tuple[List[List[float]], Optional[int]]:
        raise NotImplementedError

    def _check(self, texts: List[str], vectors: List[List[float]], tokens: Optional[int]) -> Optional[dict]:
        if len(vectors) != len(texts) or any(len(vector) != self.dimensions for vector in vectors):
            raise ValueError(
                f"Resposta de embedding inesperada do modelo {self.id}: "
                f"{len(vectors)} vetores de dimensao {len(vectors[0]) if vectors else 0}, "
                f"esperados {len(texts)} de dimensao {self.dimensions}."
            )
        if self.on_usage:
            self.on_usage(tokens or sum(estimate_tokens(text) for text in texts))
        return {"total_tokens": tokens} if tokens else None

    def _embed(self, texts: List[str], purpose: str):
        try:
            vectors, tokens = self._request(texts, purpose)
            return vectors, self._check(texts, vectors, tokens)
        except Exception as exc:
            self.last_error = exc
            raise

    async def _async_embed(self, texts: List[str], purpose: str):
        try:
            vectors, tokens = await self._async_request(texts, purpose)
            return vectors, self._check(texts, vectors, tokens)
        except Exception as exc:
            self.last_error = exc
            raise

    def get_embedding(self, text: str) -> List[float]:
        # A mesma pergunta pode ser buscada mais de uma vez na mesma requisicao
        if text not in self._query_cache:
            self._query_cache[text] = self._embed([text], QUERY)[0][0]
        return self._query_cache[text]

    def get_embedding_and_usage(self, text: str):
        vectors, usage = self._embed([text], DOCUMENT)
        return vectors[0], usage

    async def async_get_embedding(self, text: str) -> List[float]:
        return (await self._async_embed([text], DOCUMENT))[0][0]

    async def async_get_embedding_and_usage(self, text: str):
        vectors, usage = await self._async_embed([text], DOCUMENT)
        return vectors[0], usage

    async def async_get_embeddings_batch_and_usage(self, texts: List[str]):
        all_vectors: List[List[float]] = []
        all_usage: List[Optional[dict]] = []
        for start in range(0, len(texts), self.batch_size):
            batch = texts[start : start + self.batch_size]
            vectors, usage = await self._async_embed(batch, DOCUMENT)
            all_vectors.extend(vectors)
            all_usage.extend([usage] * len(vectors))
        return all_vectors, all_usage


@dataclass
class StrictOpenAIEmbedder(StrictEmbedding, OpenAIEmbedder):
    """OpenAI e provedores compativeis (OpenRouter)."""

    on_usage: Optional[UsageCallback] = None
    last_error: Optional[Exception] = None
    _query_cache: Dict[str, List[float]] = field(default_factory=dict)

    def _params(self, texts: List[str]) -> dict:
        params = {"input": texts, "model": self.id, "encoding_format": self.encoding_format}
        if self.id.startswith("text-embedding-3"):
            params["dimensions"] = self.dimensions
        return params

    @staticmethod
    def _parse(response) -> Tuple[List[List[float]], Optional[int]]:
        usage = getattr(response, "usage", None)
        return [item.embedding for item in response.data or []], getattr(usage, "total_tokens", None)

    def _request(self, texts, purpose):
        return self._parse(self.client.embeddings.create(**self._params(texts)))

    async def _async_request(self, texts, purpose):
        return self._parse(await self.aclient.embeddings.create(**self._params(texts)))


# O gemini-embedding-2 recebe a finalidade no proprio texto
_GEMINI_PREFIXES = {QUERY: "task: search result | query: ", DOCUMENT: "title: none | text: "}


@dataclass
class StrictGeminiEmbedder(StrictEmbedding, GeminiEmbedder):
    on_usage: Optional[UsageCallback] = None
    last_error: Optional[Exception] = None
    _query_cache: Dict[str, List[float]] = field(default_factory=dict)

    def _params(self, texts: List[str], purpose: str) -> dict:
        prefix = _GEMINI_PREFIXES[purpose]
        return {
            "model": self.id,
            # Um Content por texto: uma lista de strings geraria um unico vetor
            "contents": [types.Content(parts=[types.Part(text=prefix + text)]) for text in texts],
            "config": types.EmbedContentConfig(output_dimensionality=self.dimensions),
        }

    @staticmethod
    def _parse(response) -> Tuple[List[List[float]], Optional[int]]:
        # A API do Gemini nao informa os tokens usados
        return [item.values for item in response.embeddings or []], None

    def _request(self, texts, purpose):
        return self._parse(self.client.models.embed_content(**self._params(texts, purpose)))

    async def _async_request(self, texts, purpose):
        return self._parse(await self.client.aio.models.embed_content(**self._params(texts, purpose)))
