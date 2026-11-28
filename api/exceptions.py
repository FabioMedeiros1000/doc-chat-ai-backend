class AgentError(Exception):
    """Erro ao utilizar o agente"""
    pass


class UserStorageLimitError(Exception):
    """Limite de armazenamento do usuario excedido"""
    pass


class UserTokenLimitError(Exception):
    """Limite de tokens do usuario excedido"""
    pass


class InvalidApiKeyError(Exception):
    """Chave de API invalida para o provider"""
    pass


class InvalidSelectionError(Exception):
    """Provedor ou modelo escolhido nao existe no cadastro"""
    pass


class ProviderRateLimitError(Exception):
    """O provedor recusou a requisicao por limite de uso"""
    pass
