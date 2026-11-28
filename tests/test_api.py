"""Testes de integração HTTP: sobem o servidor real em porta efêmera e usam loopback."""

from __future__ import annotations

import json
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from app import config as config_module
from app.server import NexoServer
from tests.helpers import TempRuntime


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.original_config_path = config_module.CONFIG_PATH
        cls.tmp = TempRuntime()
        config_module.CONFIG_PATH = cls.tmp.dir / "config.json"

        cls.server = NexoServer(("127.0.0.1", 0), cls.tmp.runtime)
        cls.port = cls.server.server_address[1]
        cls.base = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmp.close()
        config_module.CONFIG_PATH = cls.original_config_path

    # ---------------------------------------------------------------- helpers
    def request(self, method: str, path: str, payload=None):
        data = None
        headers = {}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                body = response.read()
                return response.status, dict(response.headers), body
        except urllib.error.HTTPError as exc:
            return exc.code, dict(exc.headers), exc.read()

    def json_of(self, method: str, path: str, payload=None):
        status, headers, body = self.request(method, path, payload)
        return status, json.loads(body.decode("utf-8") or "{}"), headers

    # ---------------------------------------------------------------- páginas
    def test_index_servido(self) -> None:
        status, headers, body = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers.get("Content-Type", ""))
        self.assertIn(b"Nexo Local", body)

    def test_assets_servidos(self) -> None:
        for path, content_type in [
            ("/css/app.css", "text/css"),
            ("/js/app.js", "javascript"),
            ("/img/favicon.svg", "image/svg+xml"),
        ]:
            with self.subTest(path=path):
                status, headers, _ = self.request("GET", path)
                self.assertEqual(status, 200)
                self.assertIn(content_type, headers.get("Content-Type", ""))

    def test_security_headers(self) -> None:
        status, headers, _ = self.request("GET", "/")
        self.assertEqual(headers.get("X-Content-Type-Options"), "nosniff")
        self.assertIn("default-src 'self'", headers.get("Content-Security-Policy", ""))

    def test_traversal_nao_serve_arquivo_externo(self) -> None:
        status, headers, body = self.request("GET", "/%2e%2e/config.json")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers.get("Content-Type", ""))
        self.assertNotIn(b"max_steps", body)

    # ---------------------------------------------------------------- api
    def test_health(self) -> None:
        status, data, _ = self.json_of("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertTrue(data["offline"])
        self.assertTrue(data["demo"])

    def test_rota_desconhecida(self) -> None:
        status, data, _ = self.json_of("GET", "/api/nao-existe")
        self.assertEqual(status, 404)
        self.assertFalse(data["ok"])

    def test_config_rejeita_url_remota(self) -> None:
        status, data, _ = self.json_of(
            "PUT", "/api/config", {"config": {"llm": {"base_url": "https://api.openai.com"}}}
        )
        self.assertEqual(status, 400)
        self.assertIn("offline", data["erro"].lower())

    def test_config_rejeita_host_publico(self) -> None:
        status, data, _ = self.json_of("PUT", "/api/config", {"config": {"app": {"host": "0.0.0.0"}}})
        self.assertEqual(status, 400)

    def test_config_valida_persiste(self) -> None:
        status, data, _ = self.json_of(
            "PUT", "/api/config", {"config": {"llm": {"temperature": 0.2}, "agent": {"max_steps": 5}}}
        )
        self.assertEqual(status, 200)
        self.assertEqual(data["config"]["llm"]["temperature"], 0.2)
        saved = json.loads(Path(config_module.CONFIG_PATH).read_text(encoding="utf-8"))
        self.assertEqual(saved["agent"]["max_steps"], 5)

    def test_config_fora_da_faixa(self) -> None:
        status, data, _ = self.json_of("PUT", "/api/config", {"config": {"agent": {"max_steps": 999}}})
        self.assertEqual(status, 400)
        self.assertIn("entre", data["erro"])

    def test_conhecimento_ingest_e_busca(self) -> None:
        text = (
            "O suporte atende de segunda a sexta, das 8h às 18h. "
            "O prazo de resposta é de até 4 horas úteis."
        )
        status, data, _ = self.json_of(
            "POST", "/api/knowledge/docs", {"title": "Horário de suporte", "content": text}
        )
        self.assertEqual(status, 201)
        self.assertGreaterEqual(data["documento"]["chunks"], 1)

        status, data, _ = self.json_of(
            "POST", "/api/knowledge/search", {"query": "prazo de resposta do suporte"}
        )
        self.assertEqual(status, 200)
        self.assertGreaterEqual(data["total"], 1)
        self.assertEqual(data["resultados"][0]["doc_title"], "Horário de suporte")

    def test_ferramenta_via_api(self) -> None:
        status, data, _ = self.json_of(
            "POST", "/api/tools/calcular/run", {"args": {"expressao": "10*10"}}
        )
        self.assertEqual(status, 200)
        self.assertEqual(data["resultado"]["resultado"], 100)

    def test_ferramenta_com_erro(self) -> None:
        status, data, _ = self.json_of("POST", "/api/tools/calcular/run", {"args": {"expressao": "abc"}})
        self.assertEqual(status, 400)
        self.assertFalse(data["ok"])

    def test_fluxo_de_chat(self) -> None:
        status, data, _ = self.json_of("POST", "/api/chat", {"message": "Olá, quem é você?"})
        self.assertEqual(status, 202)
        run_id = data["run_id"]
        self.assertTrue(run_id)

        run = None
        for _ in range(80):
            status, payload, _ = self.json_of("GET", f"/api/runs/{run_id}")
            run = payload["execucao"]
            if run["status"] != "running":
                break
            time.sleep(0.1)

        self.assertIsNotNone(run)
        self.assertEqual(run["status"], "ok")
        self.assertTrue(run["answer"])
        self.assertGreaterEqual(len(run["steps"]), 2)

        status, payload, _ = self.json_of(
            "GET", f"/api/conversations/{data['conversation_id']}/messages"
        )
        roles = [m["role"] for m in payload["mensagens"]]
        self.assertEqual(roles[:2], ["user", "assistant"])

    def test_chat_mensagem_vazia(self) -> None:
        status, data, _ = self.json_of("POST", "/api/chat", {"message": "   "})
        self.assertEqual(status, 400)

    def test_backup(self) -> None:
        status, data, _ = self.json_of("GET", "/api/backup")
        self.assertEqual(status, 200)
        self.assertIn("config", data["backup"])
        self.assertIn("documents", data["backup"])

    def test_selftest(self) -> None:
        status, data, _ = self.json_of("POST", "/api/selftest")
        self.assertEqual(status, 200)
        report = data["relatorio"]
        self.assertEqual(report["total"], len(report["checks"]))
        names = [c["check"] for c in report["checks"]]
        self.assertTrue(any("loopback" in n.lower() for n in names))

    def test_skills_listadas(self) -> None:
        status, data, _ = self.json_of("GET", "/api/skills")
        self.assertEqual(status, 200)
        names = [s["name"] for s in data["skills"]]
        self.assertIn("geral", names)


if __name__ == "__main__":
    unittest.main()
