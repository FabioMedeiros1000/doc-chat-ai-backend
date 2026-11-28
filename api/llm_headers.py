from fastapi import Header, HTTPException, status

from api.exceptions import InvalidSelectionError
from config.llm_settings import LLMSelection, resolve_selection


def get_llm_selection(
    provider: str | None = Header(None, alias="X-LLM-Provider"),
    api_key: str | None = Header(None, alias="X-LLM-API-Key"),
    chat_model: str | None = Header(None, alias="X-LLM-Chat-Model"),
    embedding_model: str | None = Header(None, alias="X-LLM-Embedding-Model"),
) -> LLMSelection:
    try:
        return resolve_selection(provider, api_key, chat_model, embedding_model)
    except InvalidSelectionError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
