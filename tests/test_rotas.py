"""Testes das rotas e funções que faltavam (v1.2.2).

Nada sai pela rede: o envio do WoL (send_magic_packet), o ping (subprocess.run), o SSH (subprocess.run) e o proxy
do Claudinho (urllib.request.urlopen) são trocados por falsos. Nomes e IPs são de exemplo.
"""
import io
import subprocess
import unittest
import urllib.error
import urllib.request
from unittest import mock

from tests.test_app import TOKEN, carregar

A = carregar()
IDS = list(A.PCS)
P1, P2 = IDS[0], IDS[1]
NOME1, NOME2 = A.PCS[P1]["name"], A.PCS[P2]["name"]
AUT = {"X-Wake-Token": TOKEN}


class Base(unittest.TestCase):
    def setUp(self):
        A.ULTIMO_STATUS.clear()
        self.c = A.app.test_client()
        self.wol = mock.patch.object(A, "send_magic_packet").start()
        self.addCleanup(mock.patch.stopall)

    def online(self, *ligados):
        """Troca o ping: só os PCs em `ligados` respondem."""
        ips = {A.PCS[i]["ip"] for i in ligados}
        return mock.patch.object(A, "is_online", side_effect=lambda ip: ip in ips)

    def macs_enviados(self):
        return [c.args[0] for c in self.wol.call_args_list]


# ------------------------------------------------------------------ funções auxiliares
class TestEnvESSHSettings(unittest.TestCase):
    def test_env_key(self):
        self.assertEqual(A.env_key("pc-lucas"), "PC_LUCAS")
        self.assertEqual(A.env_key("pc gamer.2"), "PC_GAMER_2")
        self.assertEqual(A.env_key("-pc-"), "PC")

    def test_ssh_settings_prioridade(self):
        key = A.env_key(P1)
        with mock.patch.object(A, "SSH_USER", "padrao"), mock.patch.object(A, "SSH_PORT", "22"):
            # 3) padrão para todos
            with mock.patch.dict(A.os.environ, {f"WAKE_SSH_USER_{key}": "", f"WAKE_SSH_PORT_{key}": ""}):
                self.assertEqual(A.ssh_settings(P1), ("padrao", "22"))
            # 2) dentro de PCS
            with mock.patch.dict(A.PCS[P1], {"ssh_user": "bruno", "ssh_port": 2222}):
                self.assertEqual(A.ssh_settings(P1), ("bruno", "2222"))
                # 1) variável específica do PC ganha de tudo
                with mock.patch.dict(A.os.environ, {f"WAKE_SSH_USER_{key}": " lucas ", f"WAKE_SSH_PORT_{key}": "2200"}):
                    self.assertEqual(A.ssh_settings(P1), ("lucas", "2200"))

    def test_ssh_settings_sem_usuario(self):
        with mock.patch.object(A, "SSH_USER", ""), \
                mock.patch.dict(A.os.environ, {f"WAKE_SSH_USER_{A.env_key(P2)}": ""}):
            self.assertEqual(A.ssh_settings(P2)[0], "")


class TestIsOnline(unittest.TestCase):
    def test_ping_responde(self):
        with mock.patch.object(A.subprocess, "run", return_value=mock.Mock(returncode=0)) as run:
            self.assertTrue(A.is_online("192.168.1.10"))
        args = run.call_args.args[0]
        self.assertEqual(args[0], "ping")
        self.assertEqual(args[-1], "192.168.1.10")
        self.assertEqual(run.call_args.kwargs["timeout"], 3)

    def test_ping_sem_resposta(self):
        with mock.patch.object(A.subprocess, "run", return_value=mock.Mock(returncode=1)):
            self.assertFalse(A.is_online("192.168.1.10"))

    def test_ping_timeout_ou_sem_binario(self):
        for erro in (subprocess.TimeoutExpired("ping", 3), FileNotFoundError("ping")):
            with self.subTest(erro=type(erro).__name__), mock.patch.object(A.subprocess, "run", side_effect=erro):
                self.assertFalse(A.is_online("192.168.1.10"))


class TestStatus(Base):
    def test_online_map_e_ultimo_status(self):
        with self.online(P1):
            self.assertEqual(A.online_map(), {P1: True, P2: False})
        self.assertTrue(A.ULTIMO_STATUS[P1][1])
        self.assertFalse(A.ULTIMO_STATUS[P2][1])

    def test_online_map_lista_vazia(self):
        with mock.patch.object(A, "is_online") as ping:
            self.assertEqual(A.online_map([]), {})
        ping.assert_not_called()

    def test_status_recente(self):
        self.assertEqual(A.status_recente(), {P1: None, P2: None})  # nada visto ainda: "verificando"
        with mock.patch.object(A.time, "monotonic", return_value=1000.0):
            with self.online(P2):
                A.online_map([P1, P2])
        with mock.patch.object(A.time, "monotonic", return_value=1000.0 + A.STATUS_VALIDO_POR - 1):
            self.assertEqual(A.status_recente(), {P1: False, P2: True})
        with mock.patch.object(A.time, "monotonic", return_value=1000.0 + A.STATUS_VALIDO_POR):
            self.assertEqual(A.status_recente(), {P1: None, P2: None})  # velho demais

    def test_siri_status(self):
        self.assertEqual(self.c.get("/api/siri/status").status_code, 401)
        with self.online(P1):
            r = self.c.get("/api/siri/status", headers=AUT)
        d = r.get_json()
        self.assertTrue(d["success"])
        self.assertTrue(d["computers"][P1]["online"])
        self.assertFalse(d["computers"][P2]["online"])
        self.assertNotIn("mac", d["computers"][P1])


class TestPagina(Base):
    def test_index_sem_status_mostra_verificando(self):
        with mock.patch.object(A, "is_online") as ping:
            r = self.c.get("/")
        ping.assert_not_called()  # a página não espera o ping
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn(NOME1, html)
        self.assertIn("verificando", html)
        self.assertNotIn(TOKEN, html)

    def test_index_com_status_recente(self):
        with self.online(P1):
            A.online_map()
        html = self.c.get("/").get_data(as_text=True)
        self.assertIn("is-online", html)
        self.assertIn("is-offline", html)

    def test_index_usa_kit_de_interacoes(self):
        html = self.c.get("/").get_data(as_text=True)
        self.assertIn("/static/interacoes.css", html)
        self.assertIn("/static/interacoes.js", html)
        # reiniciar/desligar: segurar para confirmar, sem confirm() nem onclick que dispare direto
        self.assertNotIn("confirm(", html)
        self.assertNotIn("remoteAction('", html)
        self.assertEqual(html.count('data-ix-segurar="1500"'), 2 * len(A.PCS))
        self.assertIn('data-acao="shutdown"', html)
        self.assertIn('data-acao="restart"', html)

    def test_kit_servido_pelo_flask(self):
        r = self.c.get("/static/interacoes.js")
        self.assertEqual(r.status_code, 200)
        self.assertIn("versao: '1.1.2'", r.get_data(as_text=True))
        r.close()
        r = self.c.get("/static/interacoes.css")
        self.assertEqual(r.status_code, 200)
        self.assertIn("v1.1.2", r.get_data(as_text=True))
        r.close()

    def test_api_actions(self):
        d = self.c.get("/api/actions").get_json()
        self.assertTrue(d["success"])
        self.assertEqual(d["remote"], list(A.REMOTE_ACTIONS))
        self.assertIn("wake-all", d["wake"])


# ------------------------------------------------------------------ Wake-on-LAN
class TestWake(Base):
    def test_wake_falha_no_envio(self):
        self.wol.side_effect = OSError("rede caiu")
        r = self.c.post(f"/wake/{P1}", headers=AUT)
        self.assertEqual(r.status_code, 500)
        self.assertIn("rede caiu", r.get_json()["error"])

    def test_siri_wake(self):
        self.assertEqual(self.c.post(f"/api/siri/wake/{P1}").status_code, 401)
        r = self.c.post(f"/api/siri/wake/{P1}", headers=AUT)
        d = r.get_json()
        self.assertEqual(r.status_code, 200)
        self.assertEqual((d["action"], d["pc_id"], d["speech"]), ("wake", P1, f"Ligando {NOME1}."))
        self.assertEqual(self.macs_enviados(), [A.PCS[P1]["mac"]])

    def test_siri_wake_pc_inexistente(self):
        r = self.c.post("/api/siri/wake/nao-existe", headers=AUT)
        self.assertEqual(r.status_code, 404)
        self.wol.assert_not_called()

    def test_siri_wake_falha_no_envio(self):
        self.wol.side_effect = OSError("sem rota")
        r = self.c.post(f"/api/siri/wake/{P1}", headers=AUT)
        self.assertEqual(r.status_code, 500)
        self.assertFalse(r.get_json()["success"])

    def test_wake_many_pula_online_e_junta_erros(self):
        def envio(mac, **kw):
            if mac == A.PCS[P2]["mac"]:
                raise OSError("falhou")
        self.wol.side_effect = envio
        with self.online():
            sent, ja, erros = A.wake_many([P1, P2])
        self.assertEqual((sent, ja), ([P1], []))
        self.assertEqual(erros, [{"pc_id": P2, "name": NOME2, "error": "falhou"}])
        with self.online(P1, P2):
            self.assertEqual(A.wake_many([P1, P2]), ([], [P1, P2], []))

    def test_wake_all(self):
        self.assertEqual(self.c.post("/api/wake-all").status_code, 401)
        with self.online(P2):
            d = self.c.post("/api/wake-all", headers=AUT).get_json()
        self.assertTrue(d["success"])
        self.assertEqual((d["sent"], d["already_online"], d["errors"]), ([P1], [P2], []))
        self.assertEqual(d["speech"], f"Ligando {NOME1}. {NOME2} já está ligado.")
        self.assertEqual(self.macs_enviados(), [A.PCS[P1]["mac"]])

    def test_wake_all_com_erro(self):
        self.wol.side_effect = OSError("x")
        with self.online():
            d = self.c.post("/api/siri/wake-all", headers=AUT).get_json()
        self.assertFalse(d["success"])
        self.assertEqual(len(d["errors"]), 2)
        self.assertEqual(d["speech"], f"Não consegui ligar {NOME1} e {NOME2}.")

    def test_wake_speech_varios(self):
        self.assertEqual(A.wake_speech([], [P1, P2], []), f"{NOME1} e {NOME2} já estão ligados.")
        self.assertEqual(A.wake_speech([], [], []), "")
        self.assertEqual(A.join_names([]), "")
        self.assertEqual(A.join_names(["A"]), "A")


class TestSiriComputers(Base):
    def test_lista(self):
        self.assertEqual(self.c.get("/api/siri/computers").status_code, 401)
        d = self.c.get("/api/siri/computers", headers=AUT).get_json()
        self.assertEqual(d["names"], [NOME1, NOME2])
        por_id = {c["pc_id"]: c for c in d["computers"]}
        self.assertIn("bruno", por_id["pc-gamer"]["aliases"])
        self.assertIn("pc gamer", por_id["pc-gamer"]["aliases"])
        self.assertIn("lukas", por_id["pc-lucas"]["aliases"])
        self.assertNotIn("mac", por_id["pc-lucas"])
        for c in d["computers"]:
            self.assertEqual(c["aliases"], sorted(c["aliases"]))


# ------------------------------------------------------------------ voz (Siri / Atalhos)
class TestVoz(Base):
    ROTAS = ("/api/siri/ligar", "/api/siri/command")

    def ligar(self, rota="/api/siri/ligar", ligados=(), **kw):
        kw.setdefault("headers", AUT)
        with self.online(*ligados):
            return self.c.post(rota, **kw)

    def test_sem_token(self):
        for rota in self.ROTAS:
            with self.subTest(rota=rota):
                self.assertEqual(self.c.post(rota, json={"text": "lucas"}).status_code, 401)
                self.assertEqual(self.c.get(rota + "?text=lucas", headers={"Authorization": "Bearer x"}).status_code, 401)
        self.wol.assert_not_called()

    def test_nomes_variados_ligam_o_pc_certo(self):
        casos = {
            "liga o PC do Lucas": [P2],
            "LIGA O LUKAS": [P2],
            "Ligar o pc-lucas": [P2],
            "liga o computador do Lúcas": [P2],
            "liga o pc gamer": [P1],
            "liga o PC Bruno": [P1],
            "liga a bruna": [P1],          # erro comum da Siri, listado nos apelidos
            "liga o Brunno": [P1],         # letra a mais: aceita pela semelhança
            "liga o lucass": [P2],
            "liga o do Lucas e o do Bruno": [P2, P1],
            "liga o gamer, o lucas e o bruno de novo": [P1, P2],
        }
        for frase, esperado in casos.items():
            with self.subTest(frase=frase):
                self.wol.reset_mock()
                r = self.ligar(json={"text": frase})
                d = r.get_json()
                self.assertEqual(r.status_code, 200, d)
                self.assertEqual(d["matched"], esperado)
                self.assertEqual(d["sent"], esperado)
                self.assertEqual(self.macs_enviados(), [A.PCS[i]["mac"] for i in esperado])

    def test_todos(self):
        for frase in ("liga todos", "liga as duas máquinas", "ligar tudo"):
            with self.subTest(frase=frase):
                d = self.ligar("/api/siri/command", json={"text": frase}).get_json()
                self.assertTrue(d["all"])
                self.assertEqual(set(d["matched"]), set(A.PCS))

    def test_jeitos_de_mandar_a_frase(self):
        envios = {
            "json texto": dict(json={"texto": "lucas"}),
            "json frase": dict(json={"frase": "lucas"}),
            "json pcs lista": dict(json={"pcs": ["PC Lucas"]}),
            "json pcs texto": dict(json={"pcs": "lucas"}),
            "json computadores": dict(json={"computadores": ["lukas"]}),
            "formulário": dict(data={"text": "lucas"}),
            "query": dict(query_string={"text": "lucas"}),
            "texto puro": dict(data="liga o lucas", content_type="text/plain"),
        }
        for nome, kw in envios.items():
            with self.subTest(envio=nome):
                d = self.ligar(**kw).get_json()
                self.assertEqual(d["matched"], [P2])

    def test_get_com_query(self):
        with self.online():
            r = self.c.get("/api/siri/command?text=liga%20o%20bruno", headers=AUT)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["matched"], [P1])

    def test_lista_sem_repetir_e_na_ordem(self):
        d = self.ligar(json={"pcs": ["lucas", "bruno", "PC Lucas"]}).get_json()
        self.assertEqual(d["matched"], [P2, P1])

    def test_sem_frase(self):
        for kw in ({"json": {}}, {}, {"json": {"text": ""}}):
            with self.subTest(kw=kw):
                r = self.ligar(**kw)
                self.assertEqual(r.status_code, 400)
                self.assertIn("Qual computador", r.get_json()["speech"])
        self.wol.assert_not_called()

    def test_voz_nao_desliga(self):
        for frase in ("desliga o lucas", "reinicia o PC do Bruno", "apaga todos"):
            with self.subTest(frase=frase):
                r = self.ligar(json={"text": frase})
                self.assertEqual(r.status_code, 400)
                self.assertIn("só ligo", r.get_json()["speech"])
        self.wol.assert_not_called()

    def test_nenhum_pc_reconhecido(self):
        r = self.ligar(json={"text": "liga a cafeteira"})
        self.assertEqual(r.status_code, 404)
        self.assertEqual(r.get_json()["heard"], "liga a cafeteira")
        self.wol.assert_not_called()

    def test_ja_ligado(self):
        d = self.ligar(json={"text": "lucas"}, ligados=(P2,)).get_json()
        self.assertEqual((d["sent"], d["already_online"]), ([], [P2]))
        self.wol.assert_not_called()

    def test_falha_no_envio_da_500(self):
        self.wol.side_effect = OSError("x")
        r = self.ligar(json={"text": "lucas"})
        self.assertEqual(r.status_code, 500)
        self.assertIn("Não consegui ligar", r.get_json()["speech"])

    def test_resolve_curto_nao_casa_por_semelhanca(self):
        # palavras com menos de 4 letras não entram na tolerância (evita "pc" casar com tudo)
        self.assertEqual(A.resolve_pcs("liga o pc"), ([], False))

    @unittest.expectedFailure
    def test_lukaz_casa_com_lucas(self):
        # BUG (achado em 08/12/2026): o comentário do FUZZY_CUTOFF dá "Lukaz" como exemplo de erro da Siri aceito,
        # mas com corte 0,84 uma letra TROCADA num apelido de 5 letras dá semelhança 0,8 (6 letras: 0,83) e é
        # recusada. Só letra a mais/a menos ou apelidos de 7+ letras passam.
        self.assertEqual(A.resolve_pcs("liga o lukaz")[0], [P2])

    @unittest.expectedFailure
    def test_json_que_nao_e_objeto(self):
        # BUG (achado em 08/12/2026): corpo JSON que é lista ou texto (ex.: ["lucas"] vindo do Atalhos) faz
        # voice_input() chamar .get() numa lista -> AttributeError -> 500 do Flask, em vez de ligar ou dar 400.
        r = self.ligar(json=["lucas"])
        self.assertIn(r.status_code, (200, 400))


# ------------------------------------------------------------------ ações remotas (SSH)
class TestAcoesRemotas(Base):
    ROTAS = ("/api/remote/{a}/{p}", "/api/siri/{a}/{p}")

    def setUp(self):
        super().setUp()
        self.ssh = mock.patch.object(A, "ssh_command", return_value="ok").start()

    def test_sem_token(self):
        for rota in self.ROTAS:
            with self.subTest(rota=rota):
                r = self.c.post(rota.format(a="shutdown", p=P1), headers={"X-Wake-Token": "errado"})
                self.assertEqual(r.status_code, 401)
        self.ssh.assert_not_called()

    def test_acoes_permitidas(self):
        for rota in self.ROTAS:
            for acao, verbo in (("restart", "reiniciar"), ("shutdown", "desligar")):
                with self.subTest(rota=rota, acao=acao):
                    self.ssh.reset_mock()
                    with self.online(P2):
                        r = self.c.post(rota.format(a=acao, p=P2), headers=AUT)
                    d = r.get_json()
                    self.assertEqual(r.status_code, 200)
                    self.assertEqual(d["message"], f"Comando para {verbo} {NOME2} enviado.")
                    self.assertEqual(d["output"], "ok")
                    pc, cmd = self.ssh.call_args.args
                    self.assertEqual(pc["id"], P2)
                    self.assertEqual(cmd, A.REMOTE_ACTIONS[acao])

    def test_acao_nao_permitida(self):
        for acao in ("format", "cmd", "shutdown.exe"):
            with self.subTest(acao=acao), self.online(P1):
                r = self.c.post(f"/api/remote/{acao}/{P1}", headers=AUT)
                self.assertEqual(r.status_code, 400)
                self.assertEqual(r.get_json()["allowed"], list(A.REMOTE_ACTIONS))
        self.ssh.assert_not_called()

    def test_pc_inexistente(self):
        for rota in self.ROTAS:
            with self.subTest(rota=rota):
                self.assertEqual(self.c.post(rota.format(a="restart", p="nao-existe"), headers=AUT).status_code, 404)
        self.ssh.assert_not_called()

    def test_pc_offline(self):
        with self.online():
            r = self.c.post(f"/api/remote/shutdown/{P1}", headers=AUT)
        self.assertEqual(r.status_code, 409)
        self.assertIn("offline", r.get_json()["error"])
        self.ssh.assert_not_called()

    def test_erro_no_ssh(self):
        for erro in (RuntimeError("Permission denied"), subprocess.TimeoutExpired("ssh", 10)):
            with self.subTest(erro=type(erro).__name__), self.online(P1):
                self.ssh.side_effect = erro
                r = self.c.post(f"/api/siri/restart/{P1}", headers=AUT)
                self.assertEqual(r.status_code, 500)
                self.assertFalse(r.get_json()["success"])

    def test_wake_na_rota_siri_nao_vira_acao_remota(self):
        r = self.c.post(f"/api/siri/wake/{P1}", headers=AUT)
        self.assertEqual(r.get_json()["action"], "wake")
        self.ssh.assert_not_called()


class TestSSHCommand(unittest.TestCase):
    def setUp(self):
        self.pc = A.get_pc(P1)

    def rodar(self, resultado=None, usuario="bruno", porta="2222", chave_existe=True, **kw):
        run = mock.Mock(return_value=resultado or mock.Mock(returncode=0, stdout=" feito \n", stderr=""), **kw)
        with mock.patch.object(A.subprocess, "run", run), \
                mock.patch.object(A, "ssh_settings", return_value=(usuario, porta)), \
                mock.patch.object(A.os.path, "isfile", return_value=chave_existe):
            return A.ssh_command(self.pc, "whoami"), run

    def test_sucesso(self):
        saida, run = self.rodar()
        self.assertEqual(saida, "feito")
        args = run.call_args.args[0]
        self.assertEqual(args[-2:], [f"bruno@{self.pc['ip']}", "whoami"])
        self.assertEqual(args[args.index("-p") + 1], "2222")
        self.assertEqual(args[args.index("-i") + 1], A.SSH_KEY)
        self.assertEqual(run.call_args.kwargs["timeout"], 10)

    def test_sem_usuario(self):
        with self.assertRaisesRegex(RuntimeError, "WAKE_SSH_USER_" + A.env_key(P1)):
            self.rodar(usuario="")

    def test_sem_chave_configurada(self):
        with mock.patch.object(A, "SSH_KEY", ""), self.assertRaisesRegex(RuntimeError, "WAKE_SSH_KEY"):
            self.rodar()

    def test_chave_nao_encontrada(self):
        with self.assertRaisesRegex(RuntimeError, "não encontrada"):
            self.rodar(chave_existe=False)

    def test_erro_do_ssh(self):
        with self.assertRaisesRegex(RuntimeError, "Host key verification failed"):
            self.rodar(mock.Mock(returncode=255, stdout="", stderr="Host key verification failed.\n"))
        with self.assertRaisesRegex(RuntimeError, "SSH retornou erro"):
            self.rodar(mock.Mock(returncode=1, stdout="", stderr="  "))

    def test_timeout_sobe(self):
        with self.assertRaises(subprocess.TimeoutExpired):
            self.rodar(side_effect=subprocess.TimeoutExpired("ssh", 10))


# ------------------------------------------------------------------ proxy do Claudinho
class Resp(io.BytesIO):
    def __init__(self, corpo, status=200, tipo="application/json"):
        super().__init__(corpo)
        self.status = status
        self.headers = {"Content-Type": tipo}


class TestClaudinho(unittest.TestCase):
    def setUp(self):
        self.c = A.app.test_client()

    def pedir(self, metodo, url, resposta=None, erro=None, **kw):
        urlopen = mock.Mock(return_value=resposta, side_effect=erro)
        with mock.patch.object(urllib.request, "urlopen", urlopen):
            r = getattr(self.c, metodo)(url, **kw)
        return r, (urlopen.call_args.args[0] if urlopen.called else None), urlopen

    def test_get_repassa_query(self):
        r, req, urlopen = self.pedir("get", "/claudinho?humor=feliz&x=1", Resp(b'{"humor":"feliz"}'))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json(), {"humor": "feliz"})
        self.assertTrue(req.full_url.endswith("/claudinho?humor=feliz&x=1"))
        self.assertEqual(req.get_method(), "GET")
        self.assertIsNone(req.data)
        self.assertEqual(urlopen.call_args.kwargs["timeout"], 4)

    def test_get_sem_query(self):
        _, req, _ = self.pedir("get", "/claudinho", Resp(b"{}"))
        self.assertTrue(req.full_url.endswith("/claudinho"))

    def test_post_repassa_corpo(self):
        r, req, _ = self.pedir("post", "/claudinho", Resp(b'{"ok":true}', status=201, tipo="application/json; charset=utf-8"),
                               data=b'{"fala":"oi"}', content_type="application/json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(req.get_method(), "POST")
        self.assertEqual(req.data, b'{"fala":"oi"}')
        self.assertEqual(req.get_header("Content-type"), "application/json")
        self.assertTrue(r.content_type.startswith("application/json"))

    def test_post_vazio_vira_objeto_vazio(self):
        _, req, _ = self.pedir("post", "/claudinho", Resp(b"{}"))
        self.assertEqual(req.data, b"{}")

    def test_erro_http_do_painel_passa_adiante(self):
        for codigo in (404, 500):
            with self.subTest(codigo=codigo):
                erro = urllib.error.HTTPError("http://painel/claudinho", codigo, "erro", {}, io.BytesIO(b'{"erro":1}'))
                r, _, _ = self.pedir("get", "/claudinho", erro=erro)
                self.assertEqual(r.status_code, codigo)
                self.assertEqual(r.get_json(), {"erro": 1})

    def test_painel_fora_do_ar_da_502(self):
        for erro in (urllib.error.URLError("recusada"), TimeoutError("timed out"), OSError("sem rota")):
            with self.subTest(erro=type(erro).__name__):
                r, _, _ = self.pedir("get", "/claudinho", erro=erro)
                self.assertEqual(r.status_code, 502)
                self.assertEqual(r.get_data(), b"{}")


if __name__ == "__main__":
    unittest.main()
