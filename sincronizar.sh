#!/bin/bash
# Traz para este repositório a versão EM PRODUÇÃO do Wake Center (CT204 /opt/wake-center), SEM a pasta ssh/ (chaves)
# e sem o .env, e troca os dados pessoais (MACs e usuários do Windows) por exemplos. Só lê: nunca envia nada ao CT.
# Uso (no host Proxmox): bash sincronizar.sh
set -eu
cd "$(dirname "$0")"
pct exec 204 -- tar -C /opt/wake-center -cf - --exclude=./ssh --exclude=./.env --exclude='*.bak' --exclude=__pycache__ . | tar -xf -
# MACs e nomes → exemplos (o 1º PC vira ...:01, o 2º ...:02); usuários do Windows → SEU_USUARIO_WINDOWS
python3 - <<'PY'
import re
n = {"i": 0}
def mac(m):
    n["i"] += 1
    return f'"mac": "00:11:22:33:44:{n["i"]:02d}"'
s = open("app.py").read()
open("app.py", "w").write(re.sub(r'"mac": "([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}"', mac, s))
# nomes das pessoas → exemplos (o repositório é público). A lista "real=exemplo" fica em .nomes-locais (fora do git).
import os
NOMES = [l.strip().split("=", 1) for l in open(".nomes-locais")] if os.path.exists(".nomes-locais") else []
for arq in ("app.py", "SIRI.md", "README.md", "docker-compose.yml", "templates/index.html"):
    t = open(arq).read()
    for de, para in NOMES:
        t = t.replace(de, para)
    open(arq, "w").write(t)
c = open("docker-compose.yml").read()
open("docker-compose.yml", "w").write(re.sub(r'(WAKE_SSH_USER_[A-Z0-9_]+: )"[^"]*"', r'\1"SEU_USUARIO_WINDOWS"', c))
PY
bash /opt/homelab-memory/scripts/checar-segredos.sh . || echo "ATENÇÃO: revise os achados acima antes de commitar (templates/index.html:312 é falso positivo: lê o token do navegador)"
git status --short 2>/dev/null || true
