# Pendências

Anotadas em 27/11/2026.

## Converter documentos em Markdown antes de indexar (a fazer)

Hoje `api/ingestion/text_extractors.py` extrai só o texto puro, e esse texto é salvo num arquivo `.md` sem
títulos nem estrutura. Falta converter PDF e DOCX em Markdown de verdade antes de indexar.

A biblioteca ainda não foi escolhida:

- `pymupdf4llm`: melhor conversão pronta, mas a licença é AGPL-3.0, o que pesa num app publicado.
- `pdfplumber`: licença MIT, exige escrever as regras de títulos e listas.
- `pypdf` (já instalado): nada a baixar, é a opção mais frágil.

Documentos já indexados precisarão ser excluídos e reenviados para aproveitar a conversão.

## Reenviar documentos indexados antes de 27/11/2026

A perda de texto na divisão em trechos (bug do `RecursiveChunking` do Agno 2.3.8) foi corrigida em
`api/ingestion/chunking.py`. Documentos indexados antes disso podem ter lacunas: excluir e reenviar.

## Reduzir o consumo de tokens por pergunta

Medido em 27/11/2026, antes do ajuste: de 5 a 16 mil tokens por pergunta.

Feito: 5 trechos por busca (`vectordb/knowledge.py`), no máximo duas buscas por pergunta
(`agents/chat_responder.py`) e instrução sobre a busca extra (`prompts/chat_responder.py`). Com uma busca, cada
pergunta gasta de 3,8 a 4,4 mil tokens. Numa pergunta com segunda busca, 9,7 mil, sem terceira chamada.

## Limite diário da OpenRouter (afeta o deploy)

Sem créditos comprados, são 50 requisições gratuitas por dia para a conta toda, somando todos os usuários do
app. Cada pergunta gasta cerca de 3 (roteador, embedding e resposta). Com 10 créditos, o limite sobe para 1000.

Possível depois: os metadados de cada trecho vão no contexto (quase 45% do tamanho; decidimos manter por
enquanto) e o raciocínio do modelo pesa na saída.

## Histórico da conversa não chega ao modelo

Cada pergunta abre uma sessão nova do Agno, então `add_history_to_context` não tem efeito. Corrigir melhora a
conversa e aumenta o consumo.

## Definir os limites gratuitos

`USER_MAX_CHAT_TOKENS` (padrão 4000) e `USER_MAX_EMBEDDING_TOKENS` (padrão 100000, provisório). Medir o consumo
real antes de escolher.

## Documentos incompatíveis

Documentos indexados com outro modelo de embedding ficam fora da busca até serem reindexados. Os três antigos
(OpenAI, de março e abril) podem ter trechos faltando: o ideal é excluir e reenviar.

## Gemini

- Conferir no Google AI Studio os limites reais de `gemini-3.5-flash-lite` e `gemini-embedding-2`.
- Medido em 28/11/2026: de 3,1 a 3,4 mil tokens por pergunta com uma busca.
- Os modelos têm versão fixa em `config/providers.py`. Se forem desativados, o chat cai na OpenRouter, mas o
  embedding para.

## Observar

- Num teste, uma indexação falhou com `timed out` na criação da coleção no Qdrant e passou na repetição.
- O cliente do Qdrant (1.16) está atrás do servidor (1.20) e avisa sobre a incompatibilidade.
- Se o worker do Celery morrer durante uma reindexação, o documento fica preso em "processando".

## Antes do deploy

- Autenticação (hoje o usuário é identificado só pelo `userHash`).
- CORS configurável (hoje só `http://localhost:8080`).
- Dockerfiles da API e do frontend.
- Não expor MySQL, Redis e Qdrant.
- HTTPS na API.
- Modelos gratuitos são retirados sem aviso na lista pública: prever como trocar de modelo de embedding sem
  perder o acesso aos documentos já indexados.
