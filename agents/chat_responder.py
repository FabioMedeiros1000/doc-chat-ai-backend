from agno.agent import Agent
from config.llm_settings import LLMSelection, get_chat_model
from prompts.chat_responder import instructions
from prompts.chat_router import instructions as router_instructions
from schemas.chat_router_decision import ChatRouterDecision
from db.session import get_db_for_agent

def get_chat_responder_agent(knowledge, selection: LLMSelection) -> Agent:
    agent = Agent(
        model=get_chat_model(selection),
        instructions=instructions,
        cache_session=True,
        knowledge=knowledge,
        search_knowledge=knowledge is not None,
        add_knowledge_to_context=knowledge is not None,
        # No maximo duas buscas por pergunta: a automatica e mais uma, se o modelo pedir.
        # A busca e a unica ferramenta do agente, entao o limite vale para ela
        tool_call_limit=1,
        db=get_db_for_agent(),
        add_memories_to_context=True,
        add_history_to_context=True,
        num_history_runs=5,
        markdown=False
    )

    return agent


def get_chat_router_agent(selection: LLMSelection) -> Agent:
    agent = Agent(
        # O cache do Agno nao serializa o output_schema e derrubaria o roteador
        model=get_chat_model(selection, cacheable=False),
        instructions=router_instructions,
        output_schema=ChatRouterDecision,
        markdown=False,
    )

    return agent
