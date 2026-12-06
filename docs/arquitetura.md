# Arquitetura

Visão geral e fluxos estão no [README](../README.md#como-funciona). Este documento explica as decisões de
projeto, os limites e os pontos em que a biblioteca (Agno 2.3.8) exigiu contorno.

## Provedores de IA — `config/providers.py`

- Cadastro único, exposto em `GET /providers`. Incluir um provedor é acrescentar uma entrada.
- Padrão: **Gemini** (chat e embedding `gemini-embedding-2`, com 1536 dimensões). Também há OpenRouter e OpenAI.
- Sem chave própria, a escolha de provedor e de modelo enviada pela tela é ignorada e vale o padrão do app.
- Chave própria por requisição, nos headers `X-LLM-Provider`, `X-LLM-API-Key`, `X-LLM-Chat-Model` e
  `X-LLM-Embedding-Model` (`api/llm_headers.py`).
- Se não existe chave própria nem chave do app, a API responde "Informe sua chave de API…" (401).

### Fallback — `api/services.py`

- Só no **chat** (roteador e resposta), só com a **chave do app**, e só em 404, 408, 410, 429 e 5xx do provedor.
- Embedding não tem fallback: vetores de modelos diferentes não se misturam.

## Documentos e busca

- Cada registro de `ingestion_jobs` guarda `embedding_model` no formato `provedor:modelo`.
- Há **uma coleção no Qdrant por usuário e por modelo de embedding** (`vectordb/collections.py`). Isso isola os
  usuários e impede misturar vetores de dimensões ou modelos diferentes.
- A busca usa **só** documentos do modelo de embedding atual. Os outros aparecem em `GET /files` com
  `compatible: false` e a tela oferece **Reindexar**.
- Reindexar (`api/ingestion/reindexer.py`) usa os trechos já guardados, sem reenviar o arquivo, e só apaga os
  vetores antigos depois de conferir os novos.
- 5 trechos por busca e no máximo duas buscas por pergunta.
- A busca **não tem nota de corte**: sempre devolve os mais próximos. Não dá para afirmar que são úteis, só de
  quais documentos vieram.

## Ingestão (upload → vetores)

1. `POST /upload` valida a extensão (`.pdf`, `.docx`, `.txt`) e grava o arquivo numa pasta temporária
   (`api/ingestion/storage.py`), respeitando o limite de armazenamento do usuário.
2. Cria um job em `ingestion_jobs` (com o caminho do arquivo) e enfileira a tarefa `process_upload` no Celery.
   Uploads repetidos (mesmo nome, tipo e tamanho) reaproveitam o job existente.
3. O worker (`api/tasks.py` → `api/ingestion/orchestrator.py`) extrai o texto (`pypdf`, `python-docx`), calcula o
   hash do conteúdo, divide em trechos (`api/ingestion/chunking.py`), gera os embeddings e grava no Qdrant
   (`api/ingestion/indexer.py`), conferindo depois que os pontos existem.
4. O job vira `ready` ou `failed` (com a mensagem do erro) e o arquivo temporário é apagado em qualquer caso.

**Por que o arquivo temporário vai para um volume compartilhado.** API e worker são processos (e containers)
diferentes, e o job guarda o *caminho* do arquivo. Os dois precisam enxergar o mesmo disco. No Compose, a variável
`TMPDIR=/data/uploads` faz o Python gravar os temporários no volume `uploads`, montado nos dois serviços. Para
separar API e worker em máquinas diferentes seria preciso guardar o conteúdo fora do disco (por exemplo, no
MySQL ou num armazenamento de objetos).

## Limites e consumo

- Só o que é pago com a **chave do app** conta: `USER_MAX_CHAT_TOKENS` e `USER_MAX_EMBEDDING_TOKENS`.
- O consumo fica na tabela `usage_events`, que não é apagada junto com o histórico ou os arquivos.
- O armazenamento por usuário (7 MB) vale com ou sem chave própria.
- A API de embedding do Gemini não informa tokens: o consumo é estimado (caracteres ÷ 4).

## Chat em streaming — `POST /chat/stream`

- Usa o mesmo fluxo de `/chat` (`LeiService.answer_chat`); com um `emit`, só o agente respondedor roda em
  streaming.
- `api/chat_progress.py` converte eventos do Agno em etapas e `api/chat_stream.py` gera o SSE.
- Um `status` novo descarta o texto parcial na tela (busca extra ou troca para o provedor reserva).
- O trabalho roda em thread própria: fechar a página não interrompe a resposta nem a contagem de consumo.
- No `docker compose`, o nginx repassa `/api` sem buffer (`proxy_buffering off`) para os eventos chegarem aos poucos.

## Particularidades do Agno 2.3.8 já contornadas

| Comportamento | Contorno |
|---|---|
| `RecursiveChunking` perde texto | `api/ingestion/chunking.py` |
| Embedders devolvem vetor vazio no erro | `config/embedder.py` |
| `Knowledge.search` engole exceções | `vectordb/multi_collection_qdrant.py` guarda os erros |
| `Knowledge` cria a coleção ao ser instanciado | `exists()` sobrescrito na busca |
| A indexação falha em silêncio | `indexer.py` confere os pontos no Qdrant |
| O cache não serializa `output_schema` | o roteador roda sem cache |

## Particularidades do Gemini

- O `google-genai` usa a API `v1`: não aceita os apelidos `-latest`.
- No `gemini-embedding-2`, enviar uma lista de strings gera um único vetor; é preciso um `Content` por texto.
- A finalidade (pergunta ou documento) vai como prefixo no texto.

## Banco de dados

MySQL com migrações do Alembic (`alembic/versions`). Tabelas do app: `ingestion_jobs`, `chat_messages` e
`usage_events`. O Agno cria as próprias tabelas de sessão (`agno_sessions`) na primeira execução. No
`docker compose`, o serviço `migrate` aplica as migrações antes da API e do worker subirem.

## Segurança — o que existe e o que não existe

- Não há autenticação: o `userHash` é um identificador anônimo gerado no navegador. Quem o conhece acessa os
  documentos daquele usuário. Adequado para demonstração.
- No `docker compose`, só o nginx publica porta. MySQL, Qdrant e Redis ficam na rede interna.
- A chave da pessoa viaja como argumento da tarefa do Celery e, portanto, passa pelo Redis até ser consumida.
  Mantenha o Redis sem porta publicada e sem acesso externo.
- O CORS da API só aceita `http://localhost:8080` (`api/main.py`). No `docker compose` isso não importa, porque
  o navegador acessa a API pela mesma origem do site (`/api`).
