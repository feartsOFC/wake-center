# Wake Center + Siri

Fala "E aí Siri, ligar computador", a Siri pergunta **"Qual computador?"** e você responde do jeito que quiser:

| Você fala                            | Resultado                                  |
|--------------------------------------|--------------------------------------------|
| "o do Lucas"                       | liga o PC Lucas                          |
| "PC do Bruno e o do Lucas"        | liga os dois                               |
| "todos" / "os dois" / "ambos"        | liga todos os PCs cadastrados              |
| "PC gamer"                           | liga o PC Bruno (apelido)                 |
| "desliga o do Bruno"                | recusado: por voz o Wake Center só **liga** |

PCs que já estão ligados são pulados, e a Siri responde algo como
*"Ligando PC Lucas. PC Bruno já está ligado."*

---

## 1. Servidor

1. Gere um token e coloque em `WAKE_API_TOKEN` no `docker-compose.yml`:
   ```bash
   openssl rand -hex 32
   ```
2. Suba de novo:
   ```bash
   docker compose up -d --build
   ```
3. Teste pelo terminal (troque IP e token):
   ```bash
   curl -X POST http://192.168.0.X:8080/api/siri/ligar \
     -H "X-Wake-Token: SEU_TOKEN" \
     -H "Content-Type: application/json" \
     -d '{"text": "liga o pc do lucas"}'
   ```
   A resposta tem o campo `speech`, que é o que a Siri vai falar.

## 2. Atalho no iPhone (app Atalhos)

Crie um atalho novo chamado **Ligar computador** (o nome é a frase que você fala para a Siri) com estas ações, nesta ordem:

1. **Pedir Entrada**
   - Tipo: Texto
   - Pergunta: `Qual computador?`
   *(Quando roda pela Siri, ela fala a pergunta e escuta sua resposta.)*

2. **Obter Conteúdo do URL**
   - URL: `http://IP-DO-WAKE-CENTER:8080/api/siri/ligar`
   - Método: `POST`
   - Cabeçalhos: `X-Wake-Token` = `SEU_TOKEN`
   - Corpo da Solicitação: `JSON`
     - chave `text` (Texto) = variável **Entrada Fornecida**

3. **Obter Valor do Dicionário**
   - Obter **Valor** para a chave `speech` em **Conteúdo do URL**

4. **Mostrar Resultado** → **Valor do Dicionário**
   *(Pela Siri, o resultado é falado em voz alta.)*

### Atalhos diretos (sem pergunta)

Para uma frase única tipo "E aí Siri, ligar os PCs", duplique o atalho, apague o **Pedir Entrada** e coloque um texto fixo no `text`, por exemplo `todos` ou `lucas`.

## 3. Fora de casa

O Magic Packet sai do servidor, dentro da sua rede, então funciona de qualquer lugar desde que o iPhone alcance o Wake Center:

- Com o **Tailscale** ligado no iPhone, use no atalho o IP do Tailscale (100.x.x.x) do host onde o container roda.
- Não abra a porta 8080 no roteador para a internet.

## 4. Apelidos

Os nomes que a Siri reconhece ficam em `PCS` no `app.py`, no campo `aliases`:

```python
"pc-lucas": {
    "name": "PC Lucas",
    "mac": "...",
    "ip": "...",
    "aliases": ["lucas", "lukas"],
},
```

- Não precisa de acento nem maiúscula.
- O id, o `name` e o primeiro nome (`lucas` em "PC Lucas") já entram automaticamente.
- Se a Siri escrever um nome de um jeito estranho, coloque esse jeito como apelido. Erros pequenos ("Lukaz", "Bruna") já são tolerados.
- Para ver o que está cadastrado: `GET /api/siri/computers` (com o token).

## Endpoints da Siri

Todos exigem o token em `X-Wake-Token` ou `Authorization: Bearer ...` quando `WAKE_API_TOKEN` está definido.

| Método   | Rota                          | Uso                                              |
|----------|-------------------------------|--------------------------------------------------|
| POST/GET | `/api/siri/ligar`             | Frase livre: `{"text": "..."}` ou `{"pcs": [...]}` |
| GET      | `/api/siri/computers`         | Nomes e apelidos                                 |
| GET      | `/api/siri/status`            | Quem está online                                 |
| POST     | `/api/siri/wake/<pc_id>`      | Liga um PC pelo id                               |
| POST     | `/api/siri/wake-all`          | Liga todos                                       |
| POST     | `/api/siri/restart/<pc_id>`   | Reinicia via SSH                                 |
| POST     | `/api/siri/shutdown/<pc_id>`  | Desliga via SSH                                  |

`/api/siri/command` é um alias de `/api/siri/ligar`.
