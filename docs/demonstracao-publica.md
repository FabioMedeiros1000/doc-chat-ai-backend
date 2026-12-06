# Mostrar o projeto funcionando sem pagar hospedagem

O projeto precisa de processos que ficam rodando (API, worker, MySQL, Qdrant, Redis), o que não cabe na maioria
dos planos gratuitos de hospedagem. Para um portfólio, as opções que não custam nada são estas, da mais segura
para a mais arriscada.

> **Estado desta página:** a primeira opção foi testada neste projeto. As demais são pesquisa na documentação
> dos fornecedores, **não testadas aqui**; confirme na hora antes de depender delas.

## 1. Repositório + comando único (testado)

Quem avalia clona o repositório e roda `docker compose up --build` (veja o [README](../README.md)). Funciona em
qualquer máquina com Docker, não depende de você estar online e cada pessoa usa a própria chave do Gemini. É a
forma mais confiável de mostrar o projeto.

Complementos que ajudam bastante: um GIF curto no README e um vídeo de 1 a 2 minutos mostrando upload,
indexação e uma pergunta com streaming.

## 2. Demonstração ao vivo pela sua máquina, com túnel (não testado)

Para mostrar em uma entrevista, você sobe o projeto na sua máquina e cria um endereço público temporário que
aponta para ela.

Pelo que a [documentação da Cloudflare](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)
diz sobre os *Quick Tunnels*:

- são gratuitos e **não exigem conta nem domínio**: `cloudflared tunnel --url http://localhost:8080` gera um
  endereço `trycloudflare.com` aleatório;
- servem para **teste e desenvolvimento**, sem garantia de disponibilidade; o endereço muda a cada execução e
  deixa de funcionar quando o processo para;
- há limite de requisições (a resposta passa a ser `429`);
- **não suportam Server-Sent Events (SSE)**. O chat deste projeto usa SSE (`/chat/stream`). Não sei, sem testar,
  se o chat falharia ou apenas mostraria a resposta de uma vez, no fim. **Teste antes de apresentar.**

O endereço do túnel é público: qualquer pessoa com o link acessa o seu computador na porta indicada. Por isso:

- dê o link só a quem você escolher e feche o túnel ao terminar;
- cada visitante precisa da **própria chave do Gemini**; **nunca** use a sua chave na frente de outras pessoas
  nem em gravações de tela;
- não deixe a chave do app (`GEMINI_API_KEY`) no `.env` durante a demonstração, senão visitantes sem chave
  gastam a sua cota;
- segundo o registro de mudanças da Cloudflare, os Quick Tunnels podem ser restritos por e-mail
  (`--allowed-mail`). Não verifiquei como isso funciona na prática.

Se o SSE for um problema, outras ferramentas de túnel existem, mas não pesquisei nenhuma.

## 3. Hospedagem gratuita permanente (não recomendada para este projeto)

Pesquisadas e **não adotadas**:

- **Cloudflare Workers (plano gratuito):** exigiria reescrever o projeto (Python em WebAssembly sem `threading`,
  banco D1, busca vetorial Vectorize, filas próprias) e o plano gratuito limita a 10 ms de CPU por requisição. O
  Cloudflare Containers, que rodaria o projeto quase como está, exige plano pago.
- **Oracle Cloud Always Free:** uma VM gratuita rodaria o `docker compose` inteiro, mas há relatos de falta de
  capacidade na criação, exigência de cartão de crédito, redução recente do limite gratuito e recuperação de
  instâncias "ociosas" (o que seria o caso de um app com pouco uso).
- **Qdrant Cloud (plano gratuito):** resolve só o banco vetorial, e o cluster é suspenso após uma semana sem uso
  e apagado semanas depois, sem recuperação.

Os limites desses serviços mudam com frequência; consulte as páginas oficiais antes de decidir.
