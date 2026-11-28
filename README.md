## Guia de Uso do Projeto

Este README descreve os principais comandos para executar as etapas do projeto, desde a coleta de conteúdo até a execução dos agentes e da API.

---

### Gerar arquivos Markdown a partir do Firecrawl

Utilize o comando abaixo para realizar o scraping de um site e gerar um arquivo Markdown com o conteúdo extraído:

```powershell
python -m scripts.scraping "<URL_SITE>" "<NOME_ARQUIVO>.md"
```

### Vetorizar arquivos no banco vetorial

Após gerar os arquivos Markdown, execute o comando abaixo para indexar o conteúdo no banco vetorial:

```powershell
python -m scripts.index_laws
```

### Executar os agentes

Para rodar um agente específico, utilize o comando abaixo, informando o nome do arquivo do agente sem a extensão `.py`:

```powershell
python -m agents.<nome_do_arquivo_do_agente_sem_.py>
```

### Subir o Qdrant

Inicie o banco vetorial Qdrant utilizando Docker:

```powershell
docker-compose up -d
```

### Visualizar o Qdrant

Acesse o dashboard do Qdrant pelo navegador:

```powershell
http://localhost:6333/dashboard
```

### Criar ambiente virtual

```powershell
uv venv
```

**Observação**: Caso não tenha `uv`, você pode instalá-lo com `pip install uv`.

### Ativar o ambiente virtual

Windows:

```powershell
.venv/Scripts/activate
```

### Como baixar as dependências

```powershell
uv sync
```

### Subir a API

Com o ambiente virtual ativado, execute:

```powershell
uvicorn api.main:app
```

### Persistência de sessão do Agno

O histórico/sessão do Agno é persistido no mesmo banco definido em `MYSQL_DATABASE`.
Ao subir a API pela primeira vez, a biblioteca cria automaticamente as tabelas auxiliares dela nesse schema, como `agno_sessions`.

### Provedores e modelos

O cadastro fica em `config/providers.py` e é exposto em `GET /providers`. O padrão do app é o Google Gemini
(chat e embedding).

```env
GEMINI_API_KEY=<chave do app>
# Assume o chat quando o Gemini falha por limite, indisponibilidade ou modelo desativado
OPENROUTER_API_KEY=<chave do app>
# Opcional: usada apenas se o modelo atual for da OpenAI sem chave do usuario
OPENAI_API_KEY=<chave do app>
```

O fallback vale só para o chat e só com a chave do app. O embedding não tem fallback.

A busca usa apenas documentos indexados com o modelo de embedding atual. Os demais aparecem como incompatíveis
em `GET /files` (`compatible: false`) e podem ser reindexados a partir dos trechos já guardados:

```http
POST /files/<CONTENT_HASH>/reindex?userHash=<USER_HASH>
```

Após atualizar o projeto, aplique as migrações:

```powershell
alembic upgrade head
```

### Histórico do chat e limite de tokens

O histórico do chat da aplicação é salvo na tabela `chat_messages`.
O endpoint abaixo retorna as mensagens de um usuário em ordem cronológica:

```http
GET /chat/history?userHash=<USER_HASH>
```

O endpoint abaixo apaga todo o histórico do usuário:

```http
DELETE /chat/history?userHash=<USER_HASH>
```

Os limites acumulados por usuário para o que é pago com a chave do app são:

```env
USER_MAX_CHAT_TOKENS=50000
USER_MAX_EMBEDDING_TOKENS=100000
```

O consumo fica na tabela `usage_events` e não é zerado ao apagar histórico ou arquivos.

No `POST /chat` e no `POST /upload`, é possível enviar uma chave própria:

```http
X-LLM-Provider: gemini | openrouter | openai
X-LLM-API-Key: <chave do usuario>
X-LLM-Chat-Model: <modelo do cadastro>
X-LLM-Embedding-Model: <modelo do cadastro>
```

O que usa a chave do usuário não conta nos limites. `GET /files` aceita os mesmos headers, para informar a compatibilidade com o modelo escolhido.

No body do `POST /chat`, você pode filtrar quais documentos serão considerados na resposta:

```json
{
  "question": "Qual o prazo de recurso?",
  "userHash": "ab638b12-029c-445f-85ed-6ccd642d8ae9",
  "documentIds": ["<CONTENT_HASH_1>", "<CONTENT_HASH_2>"]
}
```

Os valores de `documentIds` devem ser IDs retornados em `GET /files` (`id = content_hash`) e pertencentes ao mesmo usuário.
Quando `documentIds` não é enviado (ou vem vazio), o comportamento continua igual ao atual: o chat considera todos os documentos do usuário.

O limite de armazenamento do usuário se aplica com ou sem chave própria.

### Resposta em streaming

`POST /chat/stream` aceita o mesmo body e headers do `POST /chat` e responde com Server-Sent Events:

| Evento | Dados |
|---|---|
| `status` | `{"stage": ..., "documents": [...]}`. Etapas: `routing`, `searching`, `analyzing`, `searching_again`, `writing`. Descarta o texto parcial já recebido |
| `token` | `{"text": ...}` |
| `done` | `{"answer": ...}` |
| `error` | `{"status": ..., "detail": ...}` |

Limite de tokens atingido e documentos inválidos são recusados antes do stream, com o erro HTTP normal.
Se a conexão cair, a resposta é concluída e gravada no histórico mesmo assim.

### Subir o celery

```powershell
python -m celery -A celery_app worker --loglevel=info --pool=solo
```
