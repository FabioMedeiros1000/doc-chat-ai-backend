"""Entrega a resposta do chat como Server-Sent Events."""

import json
import logging
from queue import Queue
from threading import Thread
from typing import Callable, Iterator

from api.chat_progress import Emit
from schemas.chat_response import ChatResponse

logger = logging.getLogger(__name__)


def _format(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def stream_chat(
    answer: Callable[[Emit], ChatResponse],
    describe_error: Callable[[Exception], tuple[int, str]],
) -> Iterator[str]:
    """
    Executa o chat numa thread propria: se a pessoa fechar a pagina, a resposta termina assim mesmo
    e o consumo e o historico sao gravados.
    """
    queue: Queue = Queue()

    def emit(event: str, data: dict) -> None:
        queue.put(_format(event, data))

    def work() -> None:
        try:
            emit("done", {"answer": answer(emit).answer})
        except Exception as exc:
            status, detail = describe_error(exc)
            emit("error", {"status": status, "detail": detail})
        finally:
            queue.put(None)

    Thread(target=work).start()
    return iter(queue.get, None)
