# Hospedar o Wake Center

Uns 20 minutos, a maior parte no Windows. Você precisa de um Linux sempre ligado na mesma rede dos PCs, com Docker.

## 1. Cadastrar os PCs (`app.py`)

```python
PCS = {
    "pc-sala": {                       # id: vira PC_SALA nas variáveis de ambiente
        "name": "PC Sala",
        "mac": "AA:BB:CC:DD:EE:FF",    # MAC da placa de rede cabeada (ipconfig /all)
        "ip": "192.168.1.20",          # IP fixo (reserve no roteador)
        "aliases": ["sala", "pc da sala"],
    },
}
```

Troque também o **broadcast da sua rede** em `send_wol` (`ip_address="10.0.77.255"` → por exemplo
`192.168.1.255`). A rota `/claudinho` e o link "voltar" do `templates/index.html` são deste homelab; pode apagar. O mascote é o `claudinho.js` do [painel-telemetria](https://github.com/feartsOFC/painel-telemetria/tree/main/claudinho) (modo `wake`).

## 2. Preparar cada PC Windows

1. **Wake-on-LAN**: na BIOS/UEFI, ligue "Wake on LAN"/"Power On By PCI-E". No Windows: Gerenciador de
   Dispositivos → placa de rede → Gerenciamento de Energia → "Permitir que este dispositivo ative o computador" e,
   em Avançado, "Wake on Magic Packet" = Ativado. Desligue a **Inicialização Rápida** (Opções de Energia), senão
   o WoL costuma falhar depois de desligar.
2. **OpenSSH Server** (para reiniciar/desligar): Configurações → Sistema → Recursos opcionais → OpenSSH Server;
   depois, no PowerShell como admin:
   ```powershell
   Start-Service sshd; Set-Service sshd -StartupType Automatic
   ```
3. **Chave**: no servidor, `mkdir -p ssh && ssh-keygen -t ed25519 -N "" -f ssh/id_ed25519`. Copie o conteúdo de
   `ssh/id_ed25519.pub` para o PC:
   - usuário administrador: `C:\ProgramData\ssh\administrators_authorized_keys` (com permissão só para
     Administradores e SYSTEM);
   - usuário comum: `C:\Users\<usuário>\.ssh\authorized_keys`.
4. **known_hosts**: `ssh-keyscan -t ed25519 <ip-do-pc> >> ssh/known_hosts` (o container monta `ssh/` só leitura).
5. Descubra o usuário do Windows: `$env:USERNAME` no PowerShell.

## 3. Configurar e subir

```bash
cp .env.example .env && chmod 600 .env
sed -i "s/^WAKE_API_TOKEN=.*/WAKE_API_TOKEN=$(openssl rand -hex 32)/" .env
nano docker-compose.yml      # WAKE_SSH_USER_<ID_DO_PC>: "usuário do Windows" de cada PC
docker compose up -d --build
curl -s http://localhost:8080/api/status
```

Com `WAKE_API_TOKEN` vazio as rotas protegidas ficam **abertas**. Sempre defina o token.

## 4. Siri

Siga o [SIRI.md](../SIRI.md): um Atalho "Ligar computador" que pergunta qual e manda o texto para
`POST /api/siri/ligar` com o header `Authorization: Bearer <token>`.

## 5. Acesso

Só na rede de casa (ou pela VPN). Atrás de um proxy reverso com HTTPS: `wake.casa { reverse_proxy <ip>:8080 }`.
**Não exponha na internet**: ele liga e desliga computadores.

## Problemas comuns

| Sintoma | Causa provável |
|---|---|
| Liga só quando o PC foi "suspenso", não desligado | Inicialização Rápida ligada ou WoL desligado na BIOS |
| WoL não chega | broadcast errado em `send_wol`, ou o container fora de `network_mode: host` |
| Reiniciar/desligar dá "Permission denied" | chave no arquivo errado (admin usa `administrators_authorized_keys`) ou usuário errado |
| "Host key verification failed" | falta a linha do PC em `ssh/known_hosts` (`ssh-keyscan`) |
| 401 nos Atalhos | token diferente do `.env` ou header faltando |
