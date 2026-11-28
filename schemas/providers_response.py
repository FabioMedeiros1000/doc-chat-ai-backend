from pydantic import BaseModel


class ProviderItem(BaseModel):
    id: str
    label: str
    # O primeiro item de cada lista e o padrao
    chat_models: list[str]
    embedding_models: list[str]


class ProvidersResponse(BaseModel):
    default_provider: str
    providers: list[ProviderItem]
