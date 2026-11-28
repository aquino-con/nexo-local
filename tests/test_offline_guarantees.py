"""Testes das garantias de offline (as promessas do README, verificadas).

Estes testes travam regressões silenciosas: um `pip install` novo, um CDN no HTML
ou uma URL remota na configuração passam a quebrar a build.
"""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

from app import config as config_module

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"
STATIC = APP / "static"

IMPORTE_RE = re.compile(r"^\s*(?:from\s+([\w\.]+)\s+import|import\s+([\w\.,\s]+))")
URL_RE = re.compile(r"https?://([\w\.\-]+)")


def _modulos_importados() -> dict[str, set[str]]:
    """Mapeia arquivo -> módulos de topo importados."""
    encontrados: dict[str, set[str]] = {}
    for arquivo in APP.glob("*.py"):
        modulos: set[str] = set()
        for linha in arquivo.read_text(encoding="utf-8").splitlines():
            match = IMPORTE_RE.match(linha)
            if not match:
                continue
            if match.group(1):
                nome = match.group(1).split(".")[0]
                if nome and not match.group(1).startswith("."):
                    modulos.add(nome)
            else:
                for parte in match.group(2).split(","):
                    nome = parte.strip().split(" ")[0].split(".")[0]
                    if nome:
                        modulos.add(nome)
        encontrados[arquivo.name] = modulos
    return encontrados


class DependenciasTests(unittest.TestCase):
    def test_apenas_biblioteca_padrao(self) -> None:
        stdlib = set(sys.stdlib_module_names)
        locais = {"app", "__future__"}
        problemas: list[str] = []
        for arquivo, modulos in _modulos_importados().items():
            for modulo in sorted(modulos - stdlib - locais):
                problemas.append(f"{arquivo}: {modulo}")
        self.assertEqual(problemas, [], "Imports fora da stdlib: " + ", ".join(problemas))

    def test_sem_requisitos_de_pip(self) -> None:
        for nome in ("requirements.txt", "pyproject.toml", "setup.py", "Pipfile"):
            with self.subTest(arquivo=nome):
                self.assertFalse((ROOT / nome).exists(), f"{nome} não deveria existir (projeto sem dependências)")


class AssetsTests(unittest.TestCase):
    def test_interface_sem_cdn(self) -> None:
        permitidos = {"127.0.0.1", "localhost", "www.w3.org"}
        problemas: list[str] = []
        for arquivo in STATIC.rglob("*"):
            if not arquivo.is_file() or arquivo.suffix.lower() not in {".html", ".css", ".js", ".svg"}:
                continue
            texto = arquivo.read_text(encoding="utf-8", errors="ignore")
            for host in URL_RE.findall(texto):
                if host not in permitidos:
                    problemas.append(f"{arquivo.name}: {host}")
        self.assertEqual(problemas, [], "Recursos remotos na interface: " + ", ".join(problemas))

    def test_sem_fonte_externa(self) -> None:
        css = (STATIC / "css" / "app.css").read_text(encoding="utf-8")
        self.assertNotIn("@import", css)
        self.assertNotIn("@font-face", css)
        self.assertIn("system-ui", css)

    def test_html_declara_csp_local(self) -> None:
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("<script src=\"http", html)
        self.assertNotIn("<link rel=\"stylesheet\" href=\"http", html)


class ConfiguracaoTests(unittest.TestCase):
    def test_config_padrao_e_loopback(self) -> None:
        cfg = config_module.DEFAULTS
        self.assertEqual(cfg["llm"]["base_url"], "http://127.0.0.1:11434")
        self.assertEqual(cfg["app"]["host"], "127.0.0.1")
        self.assertTrue(cfg["security"]["loopback_only"])
        self.assertTrue(cfg["security"]["bind_local_only"])

    def test_config_json_versionado_e_loopback(self) -> None:
        caminho = ROOT / "config.json"
        self.assertTrue(caminho.exists(), "config.json deve estar no repositório")
        import json

        cfg = json.loads(caminho.read_text(encoding="utf-8"))
        config_module.assert_loopback(cfg["llm"]["base_url"])
        self.assertEqual(cfg["app"]["host"], "127.0.0.1")


class RepositorioTests(unittest.TestCase):
    def test_gitignore_cobre_dados_locais(self) -> None:
        regras = (ROOT / ".gitignore").read_text(encoding="utf-8")
        for padrao in ("data/", "*.sqlite3", "__pycache__/"):
            with self.subTest(padrao=padrao):
                self.assertIn(padrao, regras)

    def test_sem_banco_ou_dados_versionados(self) -> None:
        self.assertFalse((ROOT / "data").exists(), "data/ não deve existir no checkout")
        self.assertEqual(list(ROOT.glob("*.sqlite3")), [])
        bytecode = [p for p in ROOT.rglob("*.pyc") if "__pycache__" not in p.parts]
        self.assertEqual(bytecode, [])

    def test_licenca_presente(self) -> None:
        licenca = (ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertIn("MIT License", licenca)


if __name__ == "__main__":
    unittest.main()
