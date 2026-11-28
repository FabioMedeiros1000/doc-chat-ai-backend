"""Traduz falhas dos provedores em mensagens que dizem quem falhou e o que fazer."""

from api.exceptions import AgentError, InvalidApiKeyError, ProviderRateLimitError, ProviderUnavailableError

# Falhas do provedor ou do modelo, em que outro provedor pode atender
FALLBACK_STATUS = {404, 408, 410, 429, 500, 502, 503, 504}


def status_of(error: Exception) -> int | None:
    # openai usa status_code; google-genai usa code
    for name in ("status_code", "code"):
        value = getattr(error, name, None)
        if isinstance(value, int):
            return value
    return None


def provider_error(label: str, error_or_message, context: str = "") -> Exception:
    status = status_of(error_or_message) if isinstance(error_or_message, Exception) else None
    lowered = str(error_or_message).lower()
    prefix = f"{context}: " if context else ""

    # A OpenAI responde 429 e a OpenRouter 402 quando falta saldo
    if status == 402 or "insufficient_quota" in lowered or "no credits" in lowered:
        return ProviderRateLimitError(f"{prefix}a conta no provedor {label} está sem créditos.")
    if status in (401, 403) or "api key not valid" in lowered or "incorrect api key" in lowered or "invalid_api_key" in lowered:
        return InvalidApiKeyError(f"{prefix}chave de API inválida ou sem permissão no provedor {label}.")
    if status == 429 or "rate limit" in lowered or "resource_exhausted" in lowered:
        return ProviderRateLimitError(f"{prefix}limite de uso atingido no provedor {label}. Tente novamente mais tarde.")
    if status in (404, 410):
        return ProviderUnavailableError(f"{prefix}o modelo não está mais disponível no provedor {label}.")
    if status and status >= 500:
        return ProviderUnavailableError(f"{prefix}o provedor {label} está indisponível no momento.")
    return AgentError(f"{prefix}erro no provedor {label}: {str(error_or_message)[:300]}")
