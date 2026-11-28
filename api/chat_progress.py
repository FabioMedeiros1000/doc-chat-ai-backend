"""Transforma a execucao do agente respondedor em avisos de progresso para a pessoa."""

from typing import Callable, Dict, Iterable, List, Optional

from agno.agent import RunEvent, RunOutput
from agno.exceptions import ModelProviderError

from api.exceptions import AgentError

# (nome do evento, dados)
Emit = Callable[[str, dict], None]

ROUTING = "routing"
SEARCHING = "searching"
ANALYZING = "analyzing"
SEARCHING_AGAIN = "searching_again"
WRITING = "writing"


def emit_status(emit: Emit, stage: str, documents: Optional[List[str]] = None) -> None:
    """Um status novo descarta o texto parcial na tela."""
    emit("status", {"stage": stage, "documents": documents or []})


def found_documents(knowledge, names: Dict[str, str]) -> List[str]:
    """Nomes dos documentos de onde vieram os trechos da ultima busca."""
    hashes = [(document.meta_data or {}).get("hash") for document in knowledge.vector_db.last_results]
    return list(dict.fromkeys(names[item] for item in hashes if item in names))


def consume_agent_stream(events: Iterable, emit: Emit, knowledge, names: Dict[str, str]) -> RunOutput:
    """Repassa o progresso e o texto, e devolve o mesmo RunOutput da execucao sem streaming."""
    result: Optional[RunOutput] = None
    parts: List[str] = []

    for event in events:
        if isinstance(event, RunOutput):
            result = event
            continue

        # O Agno engole falhas da busca: para antes de gastar tokens numa resposta sem os documentos
        if knowledge is not None and knowledge.vector_db.errors:
            raise AgentError("Falha na busca")

        kind = event.event
        if kind == RunEvent.run_error:
            raise ModelProviderError(message=str(event.content))
        # A primeira busca acontece antes do RunStarted
        if kind in (RunEvent.run_started, RunEvent.tool_call_completed) and knowledge is not None:
            parts.clear()
            emit_status(emit, ANALYZING, found_documents(knowledge, names))
        elif kind == RunEvent.tool_call_started:
            parts.clear()
            emit_status(emit, SEARCHING_AGAIN, list(names.values()))
        elif kind == RunEvent.run_content and event.content:
            if not parts:
                emit_status(emit, WRITING)
            parts.append(str(event.content))
            emit("token", {"text": str(event.content)})

    if result is None:
        raise ModelProviderError(message="O provedor encerrou a resposta antes do fim.")
    if parts:
        # Salva no historico exatamente o texto que ficou na tela
        result.content = "".join(parts)
    return result
