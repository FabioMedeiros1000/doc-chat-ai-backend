import logging

from fastapi import APIRouter, Depends, status, HTTPException, UploadFile, File, Form, Query
from fastapi.responses import StreamingResponse
from functools import lru_cache

from schemas.providers_response import ProviderItem, ProvidersResponse
from schemas.chat_request import ChatRequest
from schemas.chat_history_delete_response import ChatHistoryDeleteResponse
from schemas.chat_message_item import ChatMessageItem
from schemas.chat_response import ChatResponse
from schemas.upload_response import UploadResponse
from schemas.delete_response import DeleteResponse
from schemas.file_item import FileItem
from api.chat_stream import stream_chat
from api.services import LeiService
from api.exceptions import (
    AgentError,
    IncompatibleDocumentsError,
    InvalidApiKeyError,
    ProviderRateLimitError,
    ProviderUnavailableError,
    UserStorageLimitError,
    UserTokenLimitError,
)
from api.llm_headers import get_llm_selection
from config.llm_settings import LLMSelection
from config.providers import DEFAULT_PROVIDER_ID, PROVIDERS

router = APIRouter()
logger = logging.getLogger(__name__)

@router.get("/providers", response_model=ProvidersResponse)
def list_providers():
    return ProvidersResponse(
        default_provider=DEFAULT_PROVIDER_ID,
        providers=[
            ProviderItem(
                id=provider.id,
                label=provider.label,
                chat_models=list(provider.chat_models),
                embedding_models=list(provider.embedding_models),
            )
            for provider in PROVIDERS.values()
        ],
    )

@lru_cache
def get_law_service() -> LeiService:
    return LeiService()

@router.post(
    "/upload",
    response_model=UploadResponse,
    status_code=status.HTTP_200_OK,
)
async def upload_file(
    file: UploadFile = File(...),
    userHash: str | None = Form(None),
    selection: LLMSelection = Depends(get_llm_selection),
    service: LeiService = Depends(get_law_service),
):
    if not userHash or not userHash.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="userHash is required.",
        )
    try:
        return await service.enqueue_upload(
            file,
            selection,
            userHash=userHash,
        )
    except UserTokenLimitError as e:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(e),
        )
    except UserStorageLimitError as e:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=str(e),
        )
    except InvalidApiKeyError as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(e),
        )
    except AgentError as e:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(e)
        )

CHAT_ERROR_STATUS = {
    IncompatibleDocumentsError: status.HTTP_409_CONFLICT,
    ProviderUnavailableError: status.HTTP_503_SERVICE_UNAVAILABLE,
    UserTokenLimitError: status.HTTP_429_TOO_MANY_REQUESTS,
    ProviderRateLimitError: status.HTTP_429_TOO_MANY_REQUESTS,
    UserStorageLimitError: status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
    InvalidApiKeyError: status.HTTP_401_UNAUTHORIZED,
    AgentError: status.HTTP_502_BAD_GATEWAY,
}
CHAT_ERRORS = tuple(CHAT_ERROR_STATUS)


def describe_chat_error(error: Exception) -> tuple[int, str]:
    code = CHAT_ERROR_STATUS.get(type(error))
    if code is None:
        logger.error("Falha inesperada no chat", exc_info=error)
        return status.HTTP_500_INTERNAL_SERVER_ERROR, "Erro inesperado ao responder."
    return code, str(error)


@router.post(
    "/chat",
    response_model=ChatResponse,
    status_code=status.HTTP_200_OK,
)
def chat(
    payload: ChatRequest,
    selection: LLMSelection = Depends(get_llm_selection),
    service: LeiService = Depends(get_law_service),
):
    try:
        return service.chat(payload, selection)
    except CHAT_ERRORS as e:
        code, detail = describe_chat_error(e)
        raise HTTPException(status_code=code, detail=detail)

@router.post(
    "/chat/stream",
    status_code=status.HTTP_200_OK,
    response_class=StreamingResponse,
)
def chat_stream(
    payload: ChatRequest,
    selection: LLMSelection = Depends(get_llm_selection),
    service: LeiService = Depends(get_law_service),
):
    """Mesmo chat de /chat, com os eventos status, token, done e error."""
    try:
        user_hash = service.check_chat_request(payload, selection)
    except CHAT_ERRORS as e:
        code, detail = describe_chat_error(e)
        raise HTTPException(status_code=code, detail=detail)

    events = stream_chat(
        lambda emit: service.answer_chat(user_hash, payload, selection, emit),
        describe_chat_error,
    )
    return StreamingResponse(
        events,
        media_type="text/event-stream",
        # Impede que um proxy segure os eventos ate o fim
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )

@router.get(
    "/chat/history",
    response_model=list[ChatMessageItem],
    status_code=status.HTTP_200_OK,
)
def list_chat_history(
    userHash: str = Query(...),
    service: LeiService = Depends(get_law_service),
):
    if not userHash or not userHash.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="userHash is required.",
        )
    try:
        return service.list_chat_history(userHash)
    except AgentError as e:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(e)
        )

@router.delete(
    "/chat/history",
    response_model=ChatHistoryDeleteResponse,
    status_code=status.HTTP_200_OK,
)
def delete_chat_history(
    userHash: str = Query(...),
    service: LeiService = Depends(get_law_service),
):
    if not userHash or not userHash.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="userHash is required.",
        )
    try:
        return service.delete_chat_history(userHash)
    except AgentError as e:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(e)
        )

@router.get(
    "/files",
    response_model=list[FileItem],
    status_code=status.HTTP_200_OK,
)
def list_files(
    userHash: str = Query(...),
    selection: LLMSelection = Depends(get_llm_selection),
    service: LeiService = Depends(get_law_service),
):
    if not userHash or not userHash.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="userHash is required.",
        )
    try:
        files = service.list_files(userHash, selection)
    except UserStorageLimitError as e:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=str(e),
        )
    except AgentError as e:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(e)
        )
    return files

@router.post(
    "/files/{file_id}/reindex",
    response_model=UploadResponse,
    status_code=status.HTTP_200_OK,
)
def reindex_file(
    file_id: str,
    userHash: str = Query(...),
    selection: LLMSelection = Depends(get_llm_selection),
    service: LeiService = Depends(get_law_service),
):
    if not userHash or not userHash.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="userHash is required.",
        )
    try:
        return service.enqueue_reindex(file_id, userHash, selection)
    except UserTokenLimitError as e:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(e),
        )
    except InvalidApiKeyError as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(e),
        )
    except AgentError as e:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(e)
        )

@router.delete(
    "/files/{file_id}",
    response_model=DeleteResponse,
    status_code=status.HTTP_200_OK,
)
def delete_file(
    file_id: str,
    userHash: str = Query(...),
    service: LeiService = Depends(get_law_service),
):
    if not userHash or not userHash.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="userHash is required.",
        )
    try:
        return service.delete_file(file_id, userHash)
    except AgentError as e:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(e)
        )
