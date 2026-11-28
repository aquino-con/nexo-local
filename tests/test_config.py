"""Testes de configuração e validação de entrada (garantias de offline)."""

from __future__ import annotations

import os
import unittest

from app import config as config_module
from app.api import ApiError, sanitize_patch


class LoopbackTests(unittest.TestCase):
    def test_aceita_hosts_locais(self) -> None:
        for url in [
            "http://127.0.0.1:11434",
            "http://localhost:8080/v1",
            "http://[::1]:1234",
            "https://127.0.0.1:8443",
        ]:
            with self.subTest(url=url):
                self.assertEqual(config_module.assert_loopback(url), url)

    def test_rejeita_hosts_remotos(self) -> None:
        for url in [
            "https://api.openai.com/v1",
            "http://192.168.0.10:11434",
            "http://10.0.0.5:8000",
            "http://meu-servidor.local:11434",
            "http://0.0.0.0:11434",
            "ftp://127.0.0.1",
        ]:
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    config_module.assert_loopback(url)


class MergeTests(unittest.TestCase):
    def test_merge_profundo(self) -> None:
        base = {"a": {"b": 1, "c": 2}, "d": 3}
        result = config_module.deep_merge(base, {"a": {"c": 9}})
        self.assertEqual(result, {"a": {"b": 1, "c": 9}, "d": 3})
        self.assertEqual(base["a"]["c"], 2)  # não muta a origem


class EnvTests(unittest.TestCase):
    def test_variaveis_de_ambiente(self) -> None:
        os.environ["NEXO_PORT"] = "9999"
        os.environ["NEXO_MODEL"] = "modelo-teste"
        try:
            cfg = config_module.load()
            self.assertEqual(cfg["app"]["port"], 9999)
            self.assertEqual(cfg["llm"]["model"], "modelo-teste")
        finally:
            os.environ.pop("NEXO_PORT", None)
            os.environ.pop("NEXO_MODEL", None)

    def test_demo_por_ambiente(self) -> None:
        os.environ["NEXO_DEMO"] = "1"
        try:
            cfg = config_module.load()
            self.assertEqual(cfg["llm"]["backend"], "demo")
        finally:
            os.environ.pop("NEXO_DEMO", None)


class SanitizeTests(unittest.TestCase):
    def test_secao_desconhecida(self) -> None:
        with self.assertRaises(ApiError):
            sanitize_patch({"hack": {"x": 1}})

    def test_url_remota(self) -> None:
        with self.assertRaises(ApiError):
            sanitize_patch({"llm": {"base_url": "https://example.com"}})

    def test_backend_invalido(self) -> None:
        with self.assertRaises(ApiError):
            sanitize_patch({"llm": {"backend": "gpt-4-cloud"}})

    def test_limites_numericos(self) -> None:
        for patch in [
            {"llm": {"temperature": 5}},
            {"llm": {"max_tokens": 10}},
            {"agent": {"max_steps": 0}},
            {"agent": {"max_seconds": 5}},
            {"rag": {"top_k": 99}},
            {"app": {"port": 80}},
        ]:
            with self.subTest(patch=patch):
                with self.assertRaises(ApiError):
                    sanitize_patch(patch)

    def test_valores_validos(self) -> None:
        clean = sanitize_patch(
            {"llm": {"temperature": 0.7, "model": "qwen2.5:7b"}, "app": {"port": 9000}}
        )
        self.assertEqual(clean["llm"]["temperature"], 0.7)
        self.assertEqual(clean["llm"]["model"], "qwen2.5:7b")
        self.assertEqual(clean["app"]["port"], 9000)

    def test_host_publico(self) -> None:
        with self.assertRaises(ApiError):
            sanitize_patch({"app": {"host": "0.0.0.0"}})


if __name__ == "__main__":
    unittest.main()
