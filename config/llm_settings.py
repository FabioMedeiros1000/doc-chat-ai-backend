from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from agno.models.base import Model

from api.exceptions import InvalidApiKeyError, InvalidSelectionError
from config.embedder import StrictEmbedding, UsageCallback
from config.env_settings import get_settings
from config.providers import (
    DEFAULT_PROVIDER_ID,
    PROVIDERS,
    Provider,
    build_embedding_ref,
    parse_embedding_ref,
)


@dataclass(frozen=True)
class LLMSelection:
    """Provedor, chave e modelos de uma requisicao. api_key None significa uso da chave do app."""

    provider_id: str
    chat_model: str
    embedding_model: str
    api_key: Optional[str] = None

    @property
    def embedding_ref(self) -> str:
        return build_embedding_ref(self.provider_id, self.embedding_model)


@dataclass(frozen=True)
class ResolvedKey:
    value: str
    owned_by_user: bool


def resolve_selection(
    provider_id: Optional[str] = None,
    api_key: Optional[str] = None,
    chat_model: Optional[str] = None,
    embedding_model: Optional[str] = None,
) -> LLMSelection:
    key = (api_key or "").strip()
    if not key:
        # Sem chave propria, a escolha de provedor e modelo e ignorada
        provider = PROVIDERS[DEFAULT_PROVIDER_ID]
        return LLMSelection(provider.id, provider.default_chat_model, provider.default_embedding_model)

    provider = PROVIDERS.get((provider_id or "").strip() or DEFAULT_PROVIDER_ID)
    if provider is None:
        raise InvalidSelectionError("Provedor de LLM desconhecido.")

    selected_chat = (chat_model or "").strip() or provider.default_chat_model
    selected_embedding = (embedding_model or "").strip() or provider.default_embedding_model
    if selected_chat not in provider.chat_models:
        raise InvalidSelectionError("Modelo de chat indisponivel para o provedor escolhido.")
    if selected_embedding not in provider.embedding_models:
        raise InvalidSelectionError("Modelo de embedding indisponivel para o provedor escolhido.")

    return LLMSelection(provider.id, selected_chat, selected_embedding, api_key=key)


def resolve_key(provider: Provider, user_provider_id: str, user_api_key: Optional[str]) -> ResolvedKey:
    """Usa a chave da pessoa quando e do mesmo provedor; caso contrario, a chave do app."""
    if user_api_key and user_provider_id == provider.id:
        return ResolvedKey(user_api_key, owned_by_user=True)

    app_key = getattr(get_settings(), provider.app_key_setting)
    if not app_key:
        raise InvalidApiKeyError(f"Informe sua chave de API da {provider.label} para continuar.")
    return ResolvedKey(app_key, owned_by_user=False)


def _endpoint(provider: Provider) -> dict:
    # Nem toda classe do Agno aceita base_url
    return {"base_url": provider.base_url} if provider.base_url else {}


def get_chat_model(selection: LLMSelection, cacheable: bool = True) -> Model:
    provider = PROVIDERS[selection.provider_id]
    key = resolve_key(provider, selection.provider_id, selection.api_key)
    return provider.chat_class(
        id=selection.chat_model,
        api_key=key.value,
        cache_response=cacheable and not key.owned_by_user,
        cache_ttl=get_settings().LLM_TTL_HOURS * 60 * 60,
        **_endpoint(provider),
        **dict(provider.chat_params),
    )


def get_embedder(embedding_ref: str, api_key: str, on_usage: Optional[UsageCallback] = None) -> StrictEmbedding:
    provider, model, dimensions = parse_embedding_ref(embedding_ref)
    return provider.embedder_class(
        id=model,
        dimensions=dimensions,
        api_key=api_key,
        enable_batch=True,
        on_usage=on_usage,
        **_endpoint(provider),
    )
