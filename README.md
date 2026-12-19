# Wake Center

Liga, reinicia e desliga os PCs da casa pelo navegador ou pela **Siri**. É uma página web pequena (Flask) que
mostra quem está ligado (ping), manda o pacote **Wake-on-LAN** e, para reiniciar/desligar, entra no Windows por
**SSH com chave**.

- "E aí Siri, ligar computador" → "Qual computador?" → "o do Lucas" / "os dois" / "PC gamer".
- Por voz ele **só liga**; desligar e reiniciar ficam nos botões da página (com token).
- PC que já está ligado é pulado, e a Siri responde "Ligando PC Lucas. PC Bruno já está ligado."
- Entende apelidos e erros comuns de transcrição ("lukas", "bruna"), sem acento nem maiúscula.
- Na página, **reiniciar e desligar exigem segurar o botão 1,5 s** (clique rápido não faz nada) e os botões mostram
  o andamento até o resultado real. As animações vêm do kit de interações em `static/` (desligadas com "reduzir movimento").

| Desktop | iPhone |
|---|---|
| ![Wake Center no desktop](docs/img/desktop.png) | <img src="docs/img/iphone.png" alt="Wake Center no iPhone" width="260"> |

## Como funciona

```
iPhone (Atalhos/Siri) ──POST + token──▶ Wake Center :8080 (network_mode: host)
navegador ─────────────────────────────▶   ├─ ping em cada PC (status)
                                            ├─ Wake-on-LAN (broadcast da rede)
                                            └─ ssh <usuário>@<pc> "shutdown.exe /r|/s ..."  (OpenSSH Server do Windows)
```

Roda com `network_mode: host` porque o pacote mágico do WoL precisa sair em broadcast na rede da casa.

| Rota | Para quê | Token |
|---|---|---|
| `GET /` | página com os PCs | não |
| `GET /api/status`, `/api/health`, `/api/actions` | status e ações disponíveis | não |
| `POST /wake/<pc>`, `/api/wake-all` | ligar pela página | sim |
| `POST /api/remote/<restart\|shutdown>/<pc>` | reiniciar/desligar pela página | sim |
| `POST /api/siri/ligar` (`texto=…`), `/api/siri/wake/<pc>`, `/api/siri/wake-all`, `GET /api/siri/status`, `/api/siri/computers` | Atalhos da Siri | sim |
| `/claudinho` | repassa o mascote do painel (opcional, específico deste homelab; ver o [guia do Claudinho](https://github.com/feartsOFC/painel-telemetria/blob/main/docs/CLAUDINHO.md)) | não |

O token vai no header `Authorization: Bearer <WAKE_API_TOKEN>` (ou `X-Wake-Token`); veja `SIRI.md`.

## Hospedar

[docs/INSTALAR.md](docs/INSTALAR.md): cadastrar os PCs, preparar o Windows (WoL + OpenSSH), subir com Docker e criar
os Atalhos. [SIRI.md](SIRI.md) tem o passo a passo dos Atalhos do iPhone.

## Neste homelab

- CT204 (10.0.77.34), `/opt/wake-center`, container `wake-center`, **https://wake.home** pelo Caddy.
- A chave SSH (`ssh/`, montada só leitura) também é usada pelo host para os workers de entrega (torrentbot e
  minerva-seerr). `ssh/known_hosts` é só leitura no container: PC novo ou chave trocada precisa de
  `ssh-keyscan -t ed25519 <ip> >> /opt/wake-center/ssh/known_hosts` no CT.
- Neste repositório os MACs, os nomes dos PCs e os usuários do Windows são **exemplos** (o `sincronizar.sh` troca ao copiar da produção).
- Documentação: `/opt/homelab-memory/services/ct204-wake-center.md`.

---
Projetado e operado por feartsOFC. O Claude Code ajudou na investigação e na manutenção.

Histórico de versões: [CHANGELOG.md](CHANGELOG.md).

## Testes

70 testes (`tests/`), rodam na imagem do container, sem rede: WoL, ping, SSH e o proxy do Claudinho são
substituídos por falsos. Cobrem todas as rotas (token, PC inexistente, ação não permitida, frases da Siri).

```bash
docker run --rm --network none -v "$PWD:/src" -w /src --entrypoint python wake-center-wake-center -m unittest discover -s tests -t .
```
