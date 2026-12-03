"""Testes do Wake Center (precisam de Flask e wakeonlan: rode na imagem do container).

    docker run --rm --network none -v "$PWD:/src" -w /src --entrypoint python <imagem> -m unittest discover -s tests -t .

Nada sai pela rede: WoL, ping e SSH são substituídos.
"""
import importlib.util
import os
import sys
import unittest
from unittest import mock

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOKEN = "t" * 32


def carregar(**env):
    base = {"WAKE_API_TOKEN": TOKEN, "WAKE_BROADCAST": "10.0.77.255"}
    base.update(env)
    with mock.patch.dict(os.environ, base, clear=False):
        spec = importlib.util.spec_from_file_location("wake_teste", os.path.join(RAIZ, "app.py"))
        m = importlib.util.module_from_spec(spec)
        sys.modules["wake_teste"] = m
        spec.loader.exec_module(m)
    m.app.testing = True
    return m


A = carregar()
UM_PC = next(iter(A.PCS))


class TestToken(unittest.TestCase):
    def setUp(self):
        self.c = A.app.test_client()

    def test_sem_token_recusa(self):
        with mock.patch.object(A, "send_magic_packet") as wol:
            self.assertEqual(self.c.post(f"/wake/{UM_PC}").status_code, 401)
            self.assertEqual(self.c.post(f"/wake/{UM_PC}", headers={"X-Wake-Token": "errado"}).status_code, 401)
            self.assertEqual(self.c.post("/api/siri/wake-all").status_code, 401)
        wol.assert_not_called()

    def test_token_certo_liga_no_broadcast_configurado(self):
        with mock.patch.object(A, "send_magic_packet") as wol:
            r = self.c.post(f"/wake/{UM_PC}", headers={"Authorization": f"Bearer {TOKEN}"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(wol.call_args.kwargs["ip_address"], "10.0.77.255")

    def test_pc_inexistente(self):
        r = self.c.post("/wake/nao-existe", headers={"X-Wake-Token": TOKEN})
        self.assertEqual(r.status_code, 404)

    def test_sem_token_configurado_ninguem_passa(self):
        """Falha fechado: WAKE_API_TOKEN vazio não pode liberar tudo."""
        m = carregar(WAKE_API_TOKEN="")
        with mock.patch.object(m, "send_magic_packet") as wol:
            r = m.app.test_client().post(f"/wake/{UM_PC}", headers={"X-Wake-Token": ""})
        self.assertEqual(r.status_code, 401)
        wol.assert_not_called()


class TestConfig(unittest.TestCase):
    def test_broadcast_por_variavel(self):
        """Na troca de rede (ex.: migração) o broadcast muda sem editar o código (W1)."""
        m = carregar(WAKE_BROADCAST="192.168.50.255")
        self.assertEqual(m.WAKE_BROADCAST, "192.168.50.255")

    def test_status_sem_mac(self):
        """/api/status não pede token: não pode expor MAC (W2)."""
        with mock.patch.object(A, "is_online", return_value=True):
            d = A.app.test_client().get("/api/status").get_json()
        self.assertEqual(set(d), set(A.PCS))
        for pc in d.values():
            self.assertNotIn("mac", pc)
            self.assertTrue(pc["online"])

    def test_ssh_nunca_aceita_chave_nova(self):
        """StrictHostKeyChecking=yes (W3): chave diferente no PC = recusa, não aceita em silêncio."""
        visto = {}

        def run(args, **kw):
            visto["args"] = args
            return mock.Mock(returncode=0, stdout="ok", stderr="")
        pc = A.get_pc(UM_PC)
        with mock.patch.object(A.subprocess, "run", run), mock.patch.object(A, "ssh_settings", return_value=("u", "22")), \
                mock.patch.object(A.os.path, "isfile", return_value=True):
            A.ssh_command(pc, "whoami")
        args = " ".join(visto["args"])
        self.assertIn("StrictHostKeyChecking=yes", args)
        self.assertNotIn("accept-new", args)
        self.assertIn("BatchMode=yes", args)

    def test_acoes_remotas_so_as_previstas(self):
        self.assertEqual(set(A.REMOTE_ACTIONS), {"restart", "shutdown"})

    def test_saude(self):
        d = A.app.test_client().get("/api/health").get_json()
        self.assertEqual(d["status"], "ok")
        self.assertEqual(d["pcs"], len(A.PCS))


class TestFrases(unittest.TestCase):
    """O que a Siri manda (às vezes com erro de transcrição)."""

    def test_todos(self):
        for frase in ("liga todos", "liga os dois", "ligar ambos os computadores"):
            with self.subTest(frase=frase):
                ids, todos = A.resolve_pcs(frase)
                self.assertTrue(todos)
                self.assertEqual(set(ids), set(A.PCS))

    def test_apelido_e_ordem(self):
        apelidos = {pid: pc["aliases"][0] for pid, pc in A.PCS.items()}
        ids = list(apelidos)
        frase = f"liga o {apelidos[ids[-1]]} e o {apelidos[ids[0]]}"
        self.assertEqual(A.resolve_pcs(frase), ([ids[-1], ids[0]], False))

    def test_nada_parecido(self):
        self.assertEqual(A.resolve_pcs("liga a luz da sala"), ([], False))

    def test_fala_de_volta(self):
        self.assertEqual(A.join_names(["A", "B", "C"]), "A, B e C")
        self.assertIn("já está ligado", A.wake_speech([], [UM_PC], []))


if __name__ == "__main__":
    unittest.main()
