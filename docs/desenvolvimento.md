# Desenvolvimento local

Para só **usar** o projeto, basta `docker compose up --build` (veja o [README](../README.md)). Este guia é para
quem vai **mexer no código**: a infraestrutura (MySQL, Qdrant, Redis) roda em containers e a API, o worker e o
frontend rodam direto na máquina, com recarga rápida.

## Requisitos

- Docker Desktop
- [uv](https://docs.astral.sh/uv/) e Python 3.11 (`.python-version`)
- Node.js e npm, para o frontend (repositório [doc-chat-ai](https://github.com/FabioMedeiros1000/doc-chat-ai))

## Passo a passo

```powershell
# 1. Configuração
Copy-Item .env.example .env          # Linux/macOS: cp .env.example .env

# 2. Infraestrutura (só MySQL, Qdrant e Redis, com portas em 127.0.0.1)
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d mysql qdrant redis

# 3. Dependências e migrações
uv sync
.venv/Scripts/python.exe -m alembic upgrade head      # Linux/macOS: .venv/bin/python -m alembic upgrade head

# 4. API (terminal 1)
.venv/Scripts/python.exe -m uvicorn api.main:app --port 8000

# 5. Worker (terminal 2). No Windows use --pool=solo; no Linux/macOS pode omitir
.venv/Scripts/python.exe -m celery -A celery_app worker --loglevel=info --pool=solo

# 6. Frontend (terminal 3, na pasta do doc-chat-ai)
Copy-Item .env.example .env
npm install
npm run dev
```

Endereços:

| O quê | Onde |
|---|---|
| Frontend | <http://localhost:8080> (use `localhost`: o CORS da API não aceita `127.0.0.1`) |
| API e documentação | <http://127.0.0.1:8000/docs> |
| Painel do Qdrant | <http://localhost:6333/dashboard> |
| MySQL | `127.0.0.1:3307` |

Uvicorn e Celery **não recarregam sozinhos**: reinicie depois de mudar código ou `.env`.

### Conflito na porta 6379

O override de desenvolvimento publica o Redis em `127.0.0.1:6379`. Se outro Redis já usa essa porta (por exemplo
o de outro projeto em Docker), pare-o antes ou o container não sobe. O `docker compose` principal não tem esse
problema, porque não publica o Redis.

### Parar

Encerre os três processos e rode `docker compose -f docker-compose.yml -f docker-compose.dev.yml down`. No fluxo de
desenvolvimento os dados ficam nas pastas `db/mysql` e `qdrant_data` (ignoradas pelo Git); apague-as para zerar.

## Variáveis de ambiente

Toda variável nova precisa ser declarada antes em `config/env_settings.py`: a API **não sobe** se o `.env` tiver
uma chave que a classe `Settings` não conhece. Variáveis que só o compose usa (`WEB_PORT`, `FRONTEND_CONTEXT`)
são passadas pelo shell, nunca pelo `.env`.

## Migrações

```powershell
.venv/Scripts/python.exe -m alembic upgrade head                          # aplica
.venv/Scripts/python.exe -m alembic revision -m "descricao curta"        # cria uma nova
```

## Como verificar uma mudança

Não há testes automatizados. O que se usa hoje:

- **Backend:** importar `api.main` e exercitar o serviço com um `userHash` de teste e um servidor local falso no
  lugar dos provedores, removendo os dados no final. Testes com provedores reais gastam cota: prefira o falso.
- **Frontend:** `npx tsc --noEmit -p tsconfig.app.json`, `npx eslint <arquivos>` e `npx vite build`.
- **Docker:** valide o compose com `docker compose config -q` e teste num projeto separado, sem tocar nos seus
  dados:

  ```powershell
  $env:FRONTEND_CONTEXT = "../doc-chat-ai"; $env:WEB_PORT = "8081"
  docker compose -p docchat-test up -d --build
  # ... testar em http://localhost:8081 ...
  docker compose -p docchat-test down -v     # remove só o projeto de teste
  ```

## Convenções

- Commits no padrão `Add => ...`, `Fix => ...`, `Refactor => ...`.
- O clone do Agno em `agno/` (ignorado pelo Git) é só para consulta. O app usa a versão **2.3.8** instalada no
  `.venv`: confira as APIs lá.
- Mensagens e interface em português.
