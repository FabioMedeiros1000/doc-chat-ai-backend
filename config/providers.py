"""Cadastro de provedores de LLM. Para incluir um provedor, acrescente uma entrada em PROVIDERS."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional, Tuple, Type

from agno.models.openai import OpenAIChat
from agno.models.openrouter import OpenRouter


@dataclass(frozen=True)
class Provider:
    id: str
    label: str
    chat_class: Type[OpenAIChat]
    base_url: Optional[str]
    # Nome da variavel em Settings com a chave do app
    app_key_setting: str
    # O primeiro modelo de cada lista e o padrao
    chat_models: Tuple[str, ...]
    # modelo -> dimensao do vetor
    embedding_models: Dict[str, int]
    chat_params: Tuple[Tuple[str, object], ...] = ()

    @property
    def default_chat_model(self) -> str:
        return self.chat_models[0]

    @property
    def default_embedding_model(self) -> str:
        return next(iter(self.embedding_models))


PROVIDERS: Dict[str, Provider] = {
    "openrouter": Provider(
        id="openrouter",
        label="OpenRouter",
        chat_class=OpenRouter,
        base_url="https://openrouter.ai/api/v1",
        app_key_setting="OPENROUTER_API_KEY",
        chat_models=(
            "nvidia/nemotron-3.5-super-vl:free",
            "openai/gpt-4o-mini",
        ),
        embedding_models={
            "nvidia/nemotron-3.5-embed-1b:free": 2048,
            "openai/text-embedding-3-small": 1536,
        },
        # O padrao do Agno (1024) e curto para modelos que raciocinam
        chat_params=(("max_tokens", 4096),),
    ),
    "openai": Provider(
        id="openai",
        label="OpenAI",
        chat_class=OpenAIChat,
        base_url=None,
        app_key_setting="OPENAI_API_KEY",
        chat_models=("gpt-4o-mini", "gpt-5-nano"),
        embedding_models={
            "text-embedding-3-small": 1536,
            "text-embedding-3-large": 3072,
        },
    ),
}

DEFAULT_PROVIDER_ID = "openrouter"

# Documentos indexados antes do registro do modelo
LEGACY_EMBEDDING_REF = "openai:text-embedding-3-small"


def build_embedding_ref(provider_id: str, model: str) -> str:
    return f"{provider_id}:{model}"


def parse_embedding_ref(ref: str) -> Tuple[Provider, str, int]:
    provider_id, _, model = ref.partition(":")
    provider = PROVIDERS[provider_id]
    return provider, model, provider.embedding_models[model]
