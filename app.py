import difflib
import hmac
import os
import re
import subprocess
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from functools import wraps

from flask import Flask, jsonify, render_template, request
from wakeonlan import send_magic_packet

app = Flask(__name__)
app.secret_key = os.getenv("WAKE_SECRET_KEY", "change-this-secret-key")

# ============================================================
# COMPUTADORES
# ============================================================
# Para adicionar outro computador futuramente, basta criar
# uma nova entrada neste dicionário.
#
# "aliases" são as formas como você pode chamar o PC por voz.
# Não precisa de acento nem maiúscula: tudo é normalizado.
# O id, o "name" e o primeiro nome do "name" já entram
# automaticamente, então só liste apelidos extras e erros comuns
# de transcrição da Siri (ex.: "lukas", "bruna").
PCS = {
    "pc-gamer": {
        "name": "PC Bruno",
        "mac": "00:11:22:33:44:01",
        "ip": "10.0.77.20",
        "aliases": ["bruno", "bruna", "pc gamer", "gamer"],
    },
    "pc-lucas": {
        "name": "PC Lucas",
        "mac": "00:11:22:33:44:02",
        "ip": "10.0.77.23",
        "aliases": ["lucas", "lukas"],
    },
}

# ============================================================
# AÇÕES REMOTAS
# ============================================================
# Por enquanto implementamos somente reiniciar e desligar.
#
# Para adicionar uma ação depois, basta colocar:
#
# "nome-da-acao": r"comando.exe ..."
#
# no dicionário abaixo.
REMOTE_ACTIONS = {
    "restart": r"shutdown.exe /r /t 0 /f",
    "shutdown": r"shutdown.exe /s /t 0 /f",
}

# Token opcional para os endpoints /api/siri/*
# Se WAKE_API_TOKEN estiver vazio, os endpoints funcionam sem token.
WAKE_API_TOKEN = os.getenv("WAKE_API_TOKEN", "").strip()

SSH_USER = os.getenv("WAKE_SSH_USER", "").strip()
SSH_PORT = os.getenv("WAKE_SSH_PORT", "22").strip()


def env_key(pc_id):
    """pc-lucas -> PC_LUCAS (para montar nomes de variáveis)."""
    return re.sub(r"[^A-Z0-9]+", "_", pc_id.upper()).strip("_")


def ssh_settings(pc_id):
    """
    Usuário e porta SSH de cada PC.

    Ordem de prioridade:
      1) variável específica do PC no docker-compose:
           WAKE_SSH_USER_PC_LUCAS / WAKE_SSH_PORT_PC_LUCAS
      2) "ssh_user" / "ssh_port" dentro de PCS
      3) WAKE_SSH_USER / WAKE_SSH_PORT (valor padrão para todos)
    """
    pc = PCS[pc_id]
    key = env_key(pc_id)

    user = (
        os.getenv(f"WAKE_SSH_USER_{key}", "").strip()
        or str(pc.get("ssh_user", "")).strip()
        or SSH_USER
    )
    port = (
        os.getenv(f"WAKE_SSH_PORT_{key}", "").strip()
        or str(pc.get("ssh_port", "")).strip()
        or SSH_PORT
    )
    return user, port
SSH_KEY = os.getenv("WAKE_SSH_KEY", "/root/.ssh/id_ed25519").strip()


def get_pc(pc_id):
    pc = PCS.get(pc_id)
    if pc is None:
        return None
    return {**pc, "id": pc_id}


def is_online(ip):
    try:
        result = subprocess.run(
            ["ping", "-c", "1", "-W", "1", ip],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=3,
        )
        return result.returncode == 0
    except (subprocess.TimeoutExpired, OSError):
        return False


def online_map(pc_ids=None):
    """
    Faz ping em vários PCs ao mesmo tempo.

    Antes os pings eram sequenciais: cada PC desligado custava ~1 s.
    """
    pc_ids = list(pc_ids if pc_ids is not None else PCS.keys())

    if not pc_ids:
        return {}

    with ThreadPoolExecutor(max_workers=len(pc_ids)) as pool:
        results = pool.map(lambda pc_id: is_online(PCS[pc_id]["ip"]), pc_ids)

    resultado = dict(zip(pc_ids, results))
    ULTIMO_STATUS.update({pc_id: (time.monotonic(), online) for pc_id, online in resultado.items()})
    return resultado


# Último status visto de cada PC (o /api/status roda a cada 2 s com a página aberta).
# A página principal usa este valor em vez de esperar o ping: PC desligado = ~1 s de tela em branco.
ULTIMO_STATUS = {}
STATUS_VALIDO_POR = 15  # segundos


def status_recente():
    """True/False se o status é recente; None quando ainda não se sabe (a página mostra "verificando")."""
    agora = time.monotonic()
    return {
        pc_id: (ULTIMO_STATUS[pc_id][1] if pc_id in ULTIMO_STATUS and agora - ULTIMO_STATUS[pc_id][0] < STATUS_VALIDO_POR else None)
        for pc_id in PCS
    }


# Broadcast da rede dos PCs (02/12/2026: era fixo no código; numa troca de rede o WoL parava em silêncio, porque o
# envio UDP "dá certo" mesmo para a rede errada).
WAKE_BROADCAST = os.getenv("WAKE_BROADCAST", "10.0.77.255").strip()


def send_wol(pc):
    send_magic_packet(
        pc["mac"],
        ip_address=WAKE_BROADCAST,
        port=9,
    )


def status_payload():
    online = online_map()
    result = {}

    for pc_id, pc in PCS.items():
        result[pc_id] = {
            "name": pc["name"],
            "ip": pc["ip"],
            "online": online[pc_id],  # sem o MAC (02/12/2026): a página não usa e esta rota não pede token
        }

    return result


def wake_many(pc_ids):
    """
    Liga uma lista de PCs, pulando os que já estão online.

    Usado pelo "ligar todos" e pelo comando de voz.
    """
    online = online_map(pc_ids)
    sent = []
    already_online = []
    errors = []

    for pc_id in pc_ids:
        pc = PCS[pc_id]

        if online[pc_id]:
            already_online.append(pc_id)
            continue

        try:
            send_wol(pc)
            sent.append(pc_id)
        except Exception as exc:
            errors.append({
                "pc_id": pc_id,
                "name": pc["name"],
                "error": str(exc),
            })

    return sent, already_online, errors


# ============================================================
# INTERPRETAÇÃO DE VOZ (SIRI)
# ============================================================
# Transforma uma frase ditada, como
#   "liga o PC do Lucas e o do Bruno"
# na lista de computadores mencionados.

# Palavras que significam "todos os computadores".
ALL_WORDS = {"todos", "todas", "tudo", "ambos", "ambas"}
ALL_PHRASES = {"os dois", "as duas", "os 2", "as 2"}

# Pedidos que NÃO são para ligar. Por segurança, o comando de voz
# só liga máquinas; desligar/reiniciar continua no painel e nos
# endpoints /api/siri/<acao>/<pc_id>.
NOT_WAKE_WORDS = {
    "desliga", "desligar", "desligue", "desliguem",
    "reinicia", "reiniciar", "reinicie", "reiniciem",
    "apaga", "apagar", "apague",
}

# Similaridade mínima para aceitar uma palavra "parecida"
# com um apelido (ex.: Siri escreveu "Lukaz").
FUZZY_CUTOFF = 0.84


def normalize(text):
    """Minúsculas, sem acentos, só letras/números separados por espaço."""
    text = unicodedata.normalize("NFKD", str(text).lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def pc_aliases(pc_id):
    pc = PCS[pc_id]
    aliases = {normalize(pc_id), normalize(pc["name"])}

    # "PC Bruno" -> "bruno"
    name_words = [w for w in normalize(pc["name"]).split() if w != "pc"]
    if name_words:
        aliases.add(" ".join(name_words))

    aliases.update(normalize(a) for a in pc.get("aliases", []))
    aliases.discard("")
    return aliases


def resolve_pcs(text):
    """
    Retorna (lista_de_pc_ids, pediu_todos) para uma frase livre.

    1) "todos", "os dois", "ambos"... -> todos os PCs
    2) apelido exato em qualquer ponto da frase
    3) palavra parecida com um apelido de uma palavra (erro da Siri)
    """
    words_text = normalize(text)
    padded = f" {words_text} "
    words = words_text.split()

    if ALL_WORDS.intersection(words) or any(
        f" {phrase} " in padded for phrase in ALL_PHRASES
    ):
        return list(PCS.keys()), True

    # Guarda a posição em que cada PC foi citado, para responder
    # na mesma ordem em que você falou.
    positions = {}

    for pc_id in PCS:
        hits = [
            padded.find(f" {alias} ")
            for alias in pc_aliases(pc_id)
            if f" {alias} " in padded
        ]
        if hits:
            positions[pc_id] = min(hits)

    if positions:
        return sorted(positions, key=positions.get), False

    found = []

    # Tolerância a erros de transcrição, só para apelidos de uma
    # palavra com 4+ letras (evita "pc" casar com qualquer coisa).
    for pc_id in PCS:
        single = [a for a in pc_aliases(pc_id) if " " not in a and len(a) >= 4]
        for word in words:
            if len(word) >= 4 and difflib.get_close_matches(
                word, single, n=1, cutoff=FUZZY_CUTOFF
            ):
                found.append(pc_id)
                break

    return found, False


def join_names(names):
    names = list(names)
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " e " + names[-1]


def wake_speech(sent, already_online, errors):
    """Frase curta para a Siri falar de volta."""
    parts = []

    if sent:
        parts.append(f"Ligando {join_names(PCS[i]['name'] for i in sent)}.")

    if already_online:
        names = join_names(PCS[i]["name"] for i in already_online)
        verb = "já está ligado" if len(already_online) == 1 else "já estão ligados"
        parts.append(f"{names} {verb}.")

    if errors:
        names = join_names(e["name"] for e in errors)
        parts.append(f"Não consegui ligar {names}.")

    return " ".join(parts)


def require_token():
    """
    Protege tudo que liga, reinicia ou desliga um PC (Siri/Atalhos e painel).

    O painel web pede o token uma vez e guarda no navegador; o token não vai no HTML.
    Sem WAKE_API_TOKEN configurado, ninguém passa (falha fechado).
    """
    if not WAKE_API_TOKEN:
        return False

    supplied = request.headers.get("X-Wake-Token", "")

    # Também aceita Authorization: Bearer TOKEN
    if not supplied:
        authorization = request.headers.get("Authorization", "")
        if authorization.startswith("Bearer "):
            supplied = authorization[7:].strip()

    return hmac.compare_digest(supplied.encode(), WAKE_API_TOKEN.encode())


def protected_siri_route(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        if not require_token():
            return jsonify({
                "success": False,
                "error": "Token de API inválido ou ausente.",
                "speech": "O Wake Center recusou o token do atalho.",
            }), 401

        return func(*args, **kwargs)

    return wrapper


def ssh_command(pc, command):
    """
    Executa comando no Windows via OpenSSH.

    Requisitos no Windows:
      - OpenSSH Server instalado e ativo
      - usuário SSH definido (ver ssh_settings)
      - chave pública autorizada no Windows
    """
    ssh_user, ssh_port = ssh_settings(pc["id"])

    if not ssh_user:
        raise RuntimeError(
            f"Usuário SSH de {pc['name']} não configurado. Defina "
            f"WAKE_SSH_USER_{env_key(pc['id'])} no docker-compose.yml."
        )

    if not SSH_KEY:
        raise RuntimeError(
            "WAKE_SSH_KEY não está configurado no Wake Center."
        )

    if not os.path.isfile(SSH_KEY):
        raise RuntimeError(
            f"Chave SSH não encontrada: {SSH_KEY}"
        )

    target = f"{ssh_user}@{pc['ip']}"

    command_args = [
        "ssh",
        "-i", SSH_KEY,
        "-p", ssh_port,
        "-o", "BatchMode=yes",
        "-o", "ConnectTimeout=5",
        # known_hosts já tem os PCs e a pasta ssh/ é montada só leitura: chave diferente = recusa, nunca aceita nova
        "-o", "StrictHostKeyChecking=yes",
        target,
        command,
    ]

    result = subprocess.run(
        command_args,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=10,
    )

    if result.returncode != 0:
        error = result.stderr.strip() or "SSH retornou erro."
        raise RuntimeError(error)

    return result.stdout.strip()


# ============================================================
# PÁGINA WEB
# ============================================================
@app.route("/")
def index():
    status = status_recente()

    return render_template(
        "index.html",
        pcs=PCS,
        status=status,
    )


# ============================================================
# STATUS
# ============================================================
@app.route("/api/status")
def api_status():
    return jsonify(status_payload())


@app.route("/api/health")
def api_health():
    return jsonify({
        "status": "ok",
        "service": "wake-center",
        "pcs": len(PCS),
        "remote_actions": list(REMOTE_ACTIONS.keys()),
    })


@app.route("/api/actions")
def api_actions():
    return jsonify({
        "success": True,
        "wake": ["wake", "wake-all", "ligar"],
        "remote": list(REMOTE_ACTIONS.keys()),
    })


# ============================================================
# WAKE-ON-LAN
# ============================================================
@app.route("/wake/<pc_id>", methods=["POST"])
@protected_siri_route
def wake(pc_id):
    pc = get_pc(pc_id)

    if not pc:
        return jsonify({
            "success": False,
            "error": "Computador não encontrado.",
        }), 404

    try:
        send_wol(pc)

        return jsonify({
            "success": True,
            "message": f"Magic Packet enviado para {pc['name']}.",
            "pc_id": pc_id,
        })

    except Exception as exc:
        return jsonify({
            "success": False,
            "error": str(exc),
        }), 500


@app.route("/api/wake-all", methods=["POST"])
@protected_siri_route
def wake_all():
    sent, already_online, errors = wake_many(list(PCS.keys()))

    return jsonify({
        "success": len(errors) == 0,
        "sent": sent,
        "already_online": already_online,
        "errors": errors,
        "speech": wake_speech(sent, already_online, errors),
    })


# ============================================================
# SIRI / ATALHOS
# ============================================================
@app.route("/api/siri/status")
@protected_siri_route
def siri_status():
    return jsonify({
        "success": True,
        "computers": status_payload(),
    })


@app.route("/api/siri/wake/<pc_id>", methods=["POST"])
@protected_siri_route
def siri_wake(pc_id):
    pc = get_pc(pc_id)

    if not pc:
        return jsonify({
            "success": False,
            "error": "Computador não encontrado.",
        }), 404

    try:
        send_wol(pc)

        return jsonify({
            "success": True,
            "action": "wake",
            "pc_id": pc_id,
            "name": pc["name"],
            "message": f"Comando para ligar {pc['name']} enviado.",
            "speech": f"Ligando {pc['name']}.",
        })

    except Exception as exc:
        return jsonify({
            "success": False,
            "error": str(exc),
        }), 500


@app.route("/api/siri/wake-all", methods=["POST"])
@protected_siri_route
def siri_wake_all():
    return wake_all()


@app.route("/api/siri/computers")
@protected_siri_route
def siri_computers():
    """
    Lista nomes e apelidos. Útil para montar um menu
    "Escolher da Lista" no Atalhos.
    """
    return jsonify({
        "success": True,
        "names": [pc["name"] for pc in PCS.values()],
        "computers": [
            {
                "pc_id": pc_id,
                "name": pc["name"],
                "aliases": sorted(pc_aliases(pc_id)),
            }
            for pc_id, pc in PCS.items()
        ],
    })


def voice_input():
    """
    Aceita a frase ditada de vários jeitos, para facilitar o Atalhos:
      - JSON:  {"text": "liga o pc do lucas"}
      - JSON:  {"pcs": ["PC Lucas", "bruno"]}   (lista)
      - form:  text=...
      - query: ?text=...
    Retorna uma lista de trechos de texto.
    """
    data = request.get_json(silent=True) or {}
    chunks = []

    for key in ("text", "texto", "frase"):
        value = data.get(key) or request.values.get(key)
        if value:
            chunks.append(str(value))

    pcs = data.get("pcs") or data.get("computadores")
    if isinstance(pcs, str):
        chunks.append(pcs)
    elif isinstance(pcs, list):
        chunks.extend(str(item) for item in pcs)

    if not chunks and request.data and not request.is_json:
        # Corpo em texto puro.
        chunks.append(request.get_data(as_text=True))

    return chunks


@app.route("/api/siri/ligar", methods=["POST", "GET"])
@app.route("/api/siri/command", methods=["POST", "GET"])
@protected_siri_route
def siri_voice_wake():
    """
    Liga os computadores mencionados numa frase livre.

    Exemplos de "text":
      "PC do Lucas"
      "liga o do Bruno e o do Lucas"
      "todos" / "os dois"

    A resposta sempre traz "speech": a frase para a Siri falar.
    """
    chunks = voice_input()
    names_hint = join_names(pc["name"] for pc in PCS.values())

    if not chunks:
        return jsonify({
            "success": False,
            "error": "Envie o campo 'text' com a frase ditada.",
            "speech": f"Qual computador? Posso ligar {names_hint} ou todos.",
        }), 400

    full_text = " ".join(chunks)

    if NOT_WAKE_WORDS.intersection(normalize(full_text).split()):
        return jsonify({
            "success": False,
            "heard": full_text,
            "error": "O comando de voz só liga computadores.",
            "speech": "Por voz eu só ligo computadores. Para desligar ou reiniciar, use o painel.",
        }), 400

    pc_ids = []
    asked_all = False

    # Cada trecho é resolvido separadamente (lista do Atalhos),
    # mantendo a ordem e sem repetir.
    for chunk in chunks:
        ids, is_all = resolve_pcs(chunk)
        asked_all = asked_all or is_all
        for pc_id in ids:
            if pc_id not in pc_ids:
                pc_ids.append(pc_id)

    if not pc_ids:
        return jsonify({
            "success": False,
            "heard": full_text,
            "error": "Nenhum computador reconhecido na frase.",
            "speech": f"Não entendi qual computador. Posso ligar {names_hint} ou todos.",
        }), 404

    sent, already_online, errors = wake_many(pc_ids)

    return jsonify({
        "success": len(errors) == 0,
        "action": "wake",
        "heard": full_text,
        "all": asked_all,
        "matched": pc_ids,
        "sent": sent,
        "already_online": already_online,
        "errors": errors,
        "speech": wake_speech(sent, already_online, errors),
    }), (200 if not errors else 500)


@app.route("/api/siri/<action>/<pc_id>", methods=["POST"])
@protected_siri_route
def siri_remote_action(action, pc_id):
    return run_remote_action(action, pc_id)


# Rota usada pelos botões do painel web; exige o mesmo token da Siri
# (o painel pede uma vez e guarda no navegador).
@app.route("/api/remote/<action>/<pc_id>", methods=["POST"])
@protected_siri_route
def panel_remote_action(action, pc_id):
    return run_remote_action(action, pc_id)


def run_remote_action(action, pc_id):
    pc = get_pc(pc_id)

    if not pc:
        return jsonify({
            "success": False,
            "error": "Computador não encontrado.",
        }), 404

    if action not in REMOTE_ACTIONS:
        return jsonify({
            "success": False,
            "error": f"Ação não suportada: {action}.",
            "allowed": list(REMOTE_ACTIONS.keys()),
        }), 400

    # Não faz sentido tentar comando remoto em PC que está offline.
    if not is_online(pc["ip"]):
        return jsonify({
            "success": False,
            "error": f"{pc['name']} está offline.",
            "pc_id": pc_id,
            "action": action,
        }), 409

    try:
        output = ssh_command(pc, REMOTE_ACTIONS[action])

        messages = {
            "restart": f"Comando para reiniciar {pc['name']} enviado.",
            "shutdown": f"Comando para desligar {pc['name']} enviado.",
        }

        return jsonify({
            "success": True,
            "action": action,
            "pc_id": pc_id,
            "name": pc["name"],
            "message": messages.get(
                action,
                f"Comando {action} enviado para {pc['name']}.",
            ),
            "output": output,
        })

    except Exception as exc:
        return jsonify({
            "success": False,
            "action": action,
            "pc_id": pc_id,
            "name": pc["name"],
            "error": str(exc),
        }), 500


# ============================================================
# START
# ============================================================
@app.route("/claudinho", methods=["GET", "POST"])
def claudinho_proxy():
    # Espelha o estado do Claudinho do painel (CT207) para o mascote do Wake Center
    # ficar sincronizado, sem precisar de CORS. Apenas repassa /claudinho.
    import urllib.request
    import urllib.error

    url = "http://10.0.77.38/claudinho"
    if request.method == "GET":
        qs = request.query_string.decode()
        if qs:
            url += "?" + qs
        data = None
    else:
        data = request.get_data() or b"{}"
    req = urllib.request.Request(
        url, data=data, method=request.method,
        headers={"Content-Type": "application/json", "User-Agent": "wake-center-claudinho"})
    try:
        with urllib.request.urlopen(req, timeout=4) as resp:
            return app.response_class(
                resp.read(), status=resp.status,
                mimetype=resp.headers.get("Content-Type", "application/json"))
    except urllib.error.HTTPError as e:
        return app.response_class(e.read(), status=e.code, mimetype="application/json")
    except Exception:
        return app.response_class(b"{}", status=502, mimetype="application/json")


if __name__ == "__main__":
    # 02/12/2026: servidor de produção (waitress) no lugar do servidor de desenvolvimento do Flask
    try:
        from waitress import serve
    except ImportError:  # instalação antiga sem waitress: continua funcionando
        app.run(host="0.0.0.0", port=8080)
    else:
        serve(app, host="0.0.0.0", port=8080, threads=8, ident="wake-center")
