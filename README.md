# Doc Chat AI — chat com RAG sobre os seus documentos

Envie PDFs, DOCX ou TXT e converse com eles: o app divide os arquivos em trechos, guarda os vetores num banco
vetorial e, a cada pergunta, busca os trechos relevantes para o modelo responder citando o que está nos seus
documentos. A resposta chega aos poucos (streaming) e mostra as etapas: buscando, analisando, escrevendo.

Este repositório é o **backend** (FastAPI, Celery, Agno, MySQL, Qdrant, Redis) e também traz o `docker compose`
que sobe o projeto inteiro. O **frontend** (Vite, React, TypeScript, shadcn/ui) fica em
[doc-chat-ai](https://github.com/FabioMedeiros1000/doc-chat-ai).

![Demonstração: upload de um documento, indexação e pergunta com resposta em streaming](docs/img/demo.gif)

*Para repetir a demonstração, envie [docs/exemplos/politica-de-ferias.txt](docs/exemplos/politica-de-ferias.txt)
(documento fictício) e pergunte: "Posso dividir as férias? Com quanta antecedência preciso avisar?"*

> **English summary:** a RAG chat app. Upload PDF/DOCX/TXT files, ask questions, get streamed answers grounded in
> your documents. Run everything with `docker compose up --build` and open <http://localhost:8080>. You bring your
> own Gemini API key (free at <https://aistudio.google.com/apikey>), so the app costs nothing to host or try.

## Começo rápido

Requisito: [Docker Desktop](https://www.docker.com/products/docker-desktop/) (ou Docker Engine com o plugin
Compose recente; testado com o Compose 5.0.1). Não precisa instalar Python nem Node.

Clone os dois repositórios **lado a lado** (o compose constrói o frontend da pasta `../doc-chat-ai`):

```bash
git clone https://github.com/FabioMedeiros1000/doc-chat-ai-backend.git
git clone https://github.com/FabioMedeiros1000/doc-chat-ai.git
cd doc-chat-ai-backend
docker compose up --build
```

Quando os logs se acalmarem, abra **<http://localhost:8080>**.

1. No cartão **Chave de API** da tela, escolha o provedor (Gemini), cole a **sua chave** e clique em
   **Salvar na sessão**. Para criar uma chave gratuita, entre em <https://aistudio.google.com/apikey>. A chave fica só na aba do navegador (`sessionStorage`) e é enviada à API
   a cada requisição; o app não a grava em banco de dados.
2. Envie um documento (até 7 MB por usuário no total) e espere o status ficar **Pronto**.
3. Faça perguntas sobre o conteúdo.

A primeira subida demora alguns minutos, porque baixa as imagens e compila o frontend. As seguintes levam segundos.

Para parar: `docker compose down` (mantém os dados) ou `docker compose down -v` (apaga bancos e uploads).

> **Privacidade:** no plano gratuito do Gemini, o Google pode usar o conteúdo enviado para melhorar os produtos
> dele. Não envie documentos sensíveis. Veja os termos atuais em
> <https://ai.google.dev/gemini-api/docs/billing>.

### Sem arquivo `.env`

Tudo tem valor padrão, então o `.env` é opcional. Crie um (`cp .env.example .env`) só para:

- definir uma **chave do app** (`GEMINI_API_KEY`), que passa a ser usada por quem não trouxer a própria, com os
  limites `USER_MAX_CHAT_TOKENS` e `USER_MAX_EMBEDDING_TOKENS`;
- rodar a API direto na máquina, no fluxo de desenvolvimento ([docs/desenvolvimento.md](docs/desenvolvimento.md)).

Outra porta para o site, ou o frontend em outra pasta (variáveis só do compose, passadas pelo shell, nunca
no `.env`):

```bash
WEB_PORT=9000 docker compose up --build                       # site em http://localhost:9000
FRONTEND_CONTEXT=/caminho/do/doc-chat-ai docker compose up --build   # frontend em outra pasta
```

No PowerShell: `$env:WEB_PORT = "9000"; docker compose up --build`.

## Como funciona

```mermaid
flowchart LR
    B[Navegador] -->|"site e /api"| N[nginx<br/>porta 8080]
    N -->|/api| A[API FastAPI]
    A -->|enfileira o upload| R[(Redis)]
    R --> W[Worker Celery]
    A <-->|jobs, histórico, consumo| M[(MySQL)]
    W -->|status do job| M
    W -->|vetores| Q[(Qdrant)]
    A -->|busca| Q
    A -->|chat| P[Gemini / OpenRouter / OpenAI]
    W -->|embeddings| P
    A -. uploads temporários .- V[(volume uploads)]
    W -. lê e apaga .- V
```

**Upload.** A API grava o arquivo numa pasta temporária, registra um job no MySQL e enfileira a tarefa no Redis;
a resposta ao navegador é imediata. O worker do Celery extrai o texto, divide em trechos, gera os embeddings com a
chave da pessoa e grava os vetores no Qdrant. O navegador consulta o status até virar **Pronto**. O arquivo
temporário é apagado ao fim, com sucesso ou erro.

**Pergunta.** Um agente roteador decide se a pergunta precisa de busca. A busca traz até 5 trechos dos documentos
escolhidos (no máximo duas buscas por pergunta) e um segundo agente responde com base neles. A resposta sai em
*Server-Sent Events*, com as etapas do processamento e o texto aos poucos.

Detalhes de projeto, limites e contornos de bibliotecas: [docs/arquitetura.md](docs/arquitetura.md).

### Destaques técnicos

- **RAG com Agno**, com divisão de texto própria (a original perdia trechos) e conferência de que os vetores
  realmente chegaram ao Qdrant.
- **Streaming com etapas** (`/chat/stream`): a tela mostra "Buscando em…", "Analisando…", "Escrevendo…". A
  resposta continua e é gravada mesmo se o navegador fechar.
- **Vários provedores** (Gemini, OpenRouter, OpenAI) num cadastro único, com **fallback automático no chat**
  quando o provedor padrão falha por limite ou indisponibilidade.
- **Chave própria sem custo para quem hospeda:** quem traz a chave paga o próprio uso e não conta nos limites.
- **Limites por usuário** para o que é pago com a chave do app, e limite de armazenamento por usuário.
- **Embeddings versionados:** cada documento guarda o modelo usado. Ao trocar de modelo, os documentos antigos
  ficam marcados como incompatíveis e podem ser **reindexados** sem reenviar o arquivo.
- **Fila assíncrona** (Celery + Redis) para a indexação não travar a API.
- **Um comando sobe tudo**, com migrações automáticas, healthchecks e ordem de inicialização.

## Serviços

| Serviço | O que é | Porta no seu computador |
|---|---|---|
| `web` | nginx com o frontend; repassa `/api` para a API | **8080** (`WEB_PORT`) |
| `api` | FastAPI (documentação interativa em <http://localhost:8080/api/docs>) | — (só via nginx) |
| `worker` | Celery: extrai texto e gera embeddings | — |
| `migrate` | roda `alembic upgrade head` e termina | — |
| `mysql` | jobs de upload, histórico do chat, consumo, sessões do Agno | — |
| `qdrant` | banco vetorial (uma coleção por usuário e modelo de embedding) | — |
| `redis` | fila do Celery | — |

Só o `web` publica porta. Banco, fila e API ficam na rede interna do Compose.

### Endpoints principais

Acessíveis em `http://localhost:8080/api/...`.

| Método e rota | Para que serve |
|---|---|
| `GET /providers` | provedores e modelos disponíveis |
| `POST /upload` | envia um arquivo (multipart: `file`, `userHash`) |
| `GET /files?userHash=` | lista os documentos, com status e compatibilidade |
| `DELETE /files/{id}?userHash=` | exclui um documento |
| `POST /files/{id}/reindex?userHash=` | reindexa com o modelo de embedding atual |
| `POST /chat/stream` | pergunta com resposta em streaming (SSE) |
| `POST /chat` | a mesma pergunta, sem streaming |
| `GET` / `DELETE /chat/history?userHash=` | lê ou apaga o histórico |

Chave própria por requisição (opcional), nos headers: `X-LLM-Provider` (`gemini`, `openrouter` ou `openai`),
`X-LLM-API-Key`, `X-LLM-Chat-Model` e `X-LLM-Embedding-Model`.

Eventos do `/chat/stream`:

| Evento | Dados |
|---|---|
| `status` | `{"stage": ..., "documents": [...]}`. Etapas: `routing`, `searching`, `analyzing`, `searching_again`, `writing` |
| `token` | `{"text": ...}` |
| `done` | `{"answer": ...}` |
| `error` | `{"status": ..., "detail": ...}` (inclui "Informe sua chave de API…" quando não há chave) |

## Configuração

Variáveis lidas de `config/env_settings.py`. Dentro do `docker compose` os valores de rede são definidos
pelo próprio compose.

| Variável | Padrão | Descrição |
|---|---|---|
| `GEMINI_API_KEY` | vazio | Chave do app para o Gemini (provedor padrão). Vazia: cada pessoa traz a sua |
| `OPENROUTER_API_KEY` | vazio | Chave do app para o OpenRouter, usado como reserva do chat |
| `OPENAI_API_KEY` | vazio | Chave do app para a OpenAI |
| `USER_MAX_CHAT_TOKENS` | `4000` | Tokens de chat por usuário pagos com a chave do app |
| `USER_MAX_EMBEDDING_TOKENS` | `100000` | Tokens de embedding por usuário pagos com a chave do app |
| `LLM_TTL_HOURS` | `24` (compose) | Validade do cache de respostas do modelo |
| `API_PORT` | `8000` | Porta da API |
| `QDRANT_URL` | `http://qdrant:6333` (compose) | Endereço do Qdrant |
| `CELERY_BROKER_URL` / `CELERY_RESULT_BACKEND` | Redis (compose) | Fila e resultados do Celery |
| `MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_DATABASE`, `MYSQL_USER`, `MYSQL_PASSWORD`, `MYSQL_ROOT_PASSWORD` | `docchat` (compose) | Conexão e credenciais do MySQL |

O app **não aceita variáveis desconhecidas no `.env`**: ele não sobe. Se criar uma nova, declare-a antes em
`config/env_settings.py`.

## Desenvolvimento

Rodar API, worker e frontend direto na máquina, com a infraestrutura em containers:
[docs/desenvolvimento.md](docs/desenvolvimento.md).

Mostrar o projeto funcionando para alguém sem pagar hospedagem:
[docs/demonstracao-publica.md](docs/demonstracao-publica.md).

## Solução de problemas

| Sintoma | O que fazer |
|---|---|
| `port is already allocated` na 8080 | Use outra porta: `WEB_PORT=8081 docker compose up` |
| A tela diz "Informe sua chave de API…" | Falta salvar a chave do Gemini no cartão **Chave de API** (ela vale só para a aba atual) |
| Documento parado em "Processando" | `docker compose logs -f worker`. Chave inválida ou sem cota aparece como "Falhou" com o motivo. Se o worker foi reiniciado no meio do job, a tela não oferece como remover um job preso (só documentos prontos têm o botão de excluir): use `docker compose down -v` para recomeçar |
| `Falhou: chave de API inválida` | Confira a chave e o provedor escolhido |
| `path ".../doc-chat-ai" not found` ao construir o site | Falta clonar o frontend ao lado do backend (`git clone https://github.com/FabioMedeiros1000/doc-chat-ai.git`) ou apontar a pasta com `FRONTEND_CONTEXT` |
| Quer começar do zero | `docker compose down -v` apaga bancos e uploads |
| Containers sendo encerrados ou lentos | Pode ser falta de memória: aumente o limite do Docker Desktop (sugestão: 4 GB ou mais; não medi o consumo real) |

## Limitações conhecidas

- **Sem testes automatizados.** A verificação é manual (veja [docs/desenvolvimento.md](docs/desenvolvimento.md)).
- Formatos aceitos: PDF (com texto, sem OCR), DOCX e TXT. Limite de 7 MB de documentos por usuário.
- Não há login: cada navegador recebe um identificador anônimo (`userHash`, no `localStorage`). Quem tem o
  identificador acessa os documentos daquele usuário. Serve para demonstração, não para dados sensíveis.
- Pelo desenho atual, se o worker morrer no meio de um job (não observei isso na prática), a tarefa não volta
  para a fila: o job fica em "Processando", sem botão para removê-lo, e o arquivo temporário permanece no volume
  `uploads`. Não há rotina que destrave jobs parados.
- A chave da pessoa passa pelo Redis (como argumento da tarefa) até o worker consumir a mensagem. Por isso o
  Redis não publica porta nenhuma.
- A busca não tem nota de corte: sempre traz os trechos mais próximos, úteis ou não.
- Testado em Docker Desktop no Windows (amd64). Imagens ARM não foram testadas.

## Estrutura

```text
api/            rotas, serviços, ingestão (extração, divisão em trechos, indexação) e streaming
agents/         agentes do Agno (roteador e respondedor)
config/         variáveis de ambiente, cadastro de provedores, embeddings
vectordb/       acesso ao Qdrant (coleções por usuário e modelo, busca em várias coleções)
db/, alembic/   modelos SQLAlchemy e migrações
prompts/        instruções dos agentes
schemas/        modelos de entrada e saída da API
celery_app.py   configuração do Celery
Dockerfile, docker-compose.yml, docker-compose.dev.yml
```
