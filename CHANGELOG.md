# Changelog

Formato: [SemVer](https://semver.org/lang/pt-BR/). Mais nova em cima.

## [1.3.0] — 18/12/2026

### Novo
- Kit de interações do homelab **v1.1.2** (cópia em `static/interacoes.css` e `static/interacoes.js`, servida pelo
  próprio Flask em `/static/` — a página funciona fora do homelab). Aplicado só onde o elemento já existia:
  - **Segurar para confirmar** em REINICIAR e DESLIGAR: segure 1,5 s (a barra vermelha enche); clique rápido não envia
    nada e mostra "segure para confirmar". Substitui a caixa "Tem certeza?" do navegador.
  - **Botão vira progresso** em LIGAR (barra contínua "Enviando sinal…" → "Aguardando PC…" até o PC responder;
    termina em "✓ Ligado" ou "✗ Sem resposta"/"✗ Falhou" pelo resultado real), em REINICIAR/DESLIGAR depois de
    confirmado, em LIGAR TODOS e em ATUALIZAR STATUS. Sem porcentagem inventada: o andamento é indeterminado.
  - **Botão ímã** (só com mouse) em LIGAR e LIGAR TODOS.

### Mudou
- O resultado de reiniciar/desligar aparece na linha de mensagens da página e no próprio botão, em vez do `alert()`.
- `docker-compose.yml` monta `./static` (só leitura) e o `Dockerfile` copia `static/`. **Atualizar uma instalação
  existente:** `docker compose up -d` (recria o container com a pasta nova).
- Rotas e API da Siri sem mudança.

## [1.2.2] — 08/12/2026

### Novo
- `tests/test_rotas.py`: 55 testes novos (13 → 68 no total; `app.py` de 48% → 99% das linhas cobertas — só o bloco
  de partida do servidor fica de fora). Passaram a ser testados, sempre com falsos no lugar do WoL, do ping, do SSH e do
  painel: `/`, `/api/actions`, `/api/wake-all`, `/api/siri/status`, `/api/siri/computers`, `/api/siri/wake/<pc>`,
  `/api/siri/ligar` e `/api/siri/command` (frases variadas → PC certo, todos, lista sem repetir, JSON/formulário/query/
  texto puro, "desliga" recusado por voz, nada reconhecido → 404, PC já ligado), `/api/remote/<ação>/<pc>` e
  `/api/siri/<ação>/<pc>` (sem token → 401, ação fora da lista → 400, PC inexistente → 404, PC offline → 409, erro e
  tempo esgotado do SSH → 500), o proxy `/claudinho` (GET com query, POST com corpo, erro HTTP repassado, painel fora do
  ar → 502), além de `env_key`, `ssh_settings` (ordem de prioridade), `is_online`, `status_recente` (validade de 15 s)
  e `ssh_command` (usuário/chave ausentes, erro do SSH).

### Bugs achados (marcados como falha esperada, ainda não corrigidos)
- Por voz, uma letra trocada pela Siri (ex.: "Lukaz", citado no próprio comentário do `FUZZY_CUTOFF`) não é aceita:
  com corte 0,84, apelidos de 5–6 letras com uma letra trocada ficam abaixo do corte. Só letra a mais/a menos passa.
- `/api/siri/ligar` com corpo JSON que não é objeto (ex.: `["lucas"]`) dá erro 500 em vez de ligar ou responder 400.

## [1.2.1] — 02/12/2026

### Novo
- `tests/`: 13 testes de unidade (rodam na imagem do container, sem rede): token obrigatório e falha fechada sem token
  configurado, broadcast por `WAKE_BROADCAST`, `/api/status` sem MAC, SSH com `StrictHostKeyChecking=yes`, frases
  da Siri (todos, ordem, nada parecido).

### Mudou
- `docker-compose.yml` da produção com o mesmo comentário de exemplo do `WAKE_BROADCAST` do repositório.

## [1.2.0] — 02/12/2026

### Novo
- `WAKE_BROADCAST`: broadcast da rede dos PCs para o Wake-on-LAN (antes fixo no código; numa troca de rede o WoL
  parava em silêncio).

### Mudou
- `/api/status` (rota sem token) não devolve mais o MAC dos PCs — a página não usava.
- SSH para os PCs com `StrictHostKeyChecking=yes`: a chave de cada PC precisa estar no `known_hosts` (a pasta `ssh/`
  é montada só leitura); uma chave diferente é recusada em vez de aceita na primeira vez.

## [1.1.1] — 02/12/2026

### Mudou
- O app roda no servidor de produção `waitress` (8 threads) em vez do servidor de desenvolvimento do Flask. Nada
  muda para quem usa; quem atualizar precisa refazer a imagem (`docker compose build && docker compose up -d`).

## [1.1.0] — 30/11/2026

### Mudou
- A página abre na hora: usa o último status visto (até 15 s) em vez de esperar o ping dos PCs. Antes, cada PC desligado deixava a tela ~1 s em branco. Sem status recente, os cards aparecem como "verificando" e atualizam em ~1 s.
- O contador de PCs online já vem com o número certo (antes mostrava 0 até a primeira consulta) e dá um "tique" quando muda.
- A mensagem de status abre com a altura suave em vez de empurrar os cards de uma vez; trocar o texto não reabre a caixa.
- A bolinha de cada PC muda de estado com transição.

## [1.0.1] — 29/11/2026

### Mudou
- Documentação aponta para o guia do Claudinho e para o `claudinho.js` no repositório do painel-telemetria.

## [1.0.0] — 29/11/2026
Primeira versão marcada; é o que roda em produção hoje.

### Novo
- Liga/desliga os PCs pelo navegador e pela Siri (Wake-on-LAN + OpenSSH do Windows), com dados pessoais trocados por exemplos (26/11).
- README com prints do desktop e do iPhone.
