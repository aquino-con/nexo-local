"""Testes das ferramentas: cálculo seguro, validação de argumentos e confinamento de caminho."""

from __future__ import annotations

import unittest

from app.tools import safe_calc
from tests.helpers import TempRuntime


class SafeCalcTests(unittest.TestCase):
    def test_operacoes_basicas(self) -> None:
        self.assertEqual(safe_calc("2+2"), 4)
        self.assertEqual(safe_calc("10/4"), 2.5)
        self.assertEqual(safe_calc("2**10"), 1024)
        self.assertEqual(safe_calc("(1850*12)/100"), 222)
        self.assertEqual(safe_calc("round(3.14159, 2)"), 3.14)

    def test_virgula_decimal(self) -> None:
        self.assertAlmostEqual(safe_calc("12,5 * 2"), 25.0)

    def test_bloqueia_codigo(self) -> None:
        for expr in [
            "__import__('os').system('dir')",
            "open('x')",
            "a + 1",
            "[1,2,3]",
            "{'a':1}",
            "lambda: 1",
            "2**999999",
            "1; import os",
        ]:
            with self.subTest(expr=expr):
                with self.assertRaises(ValueError):
                    safe_calc(expr)

    def test_expressao_vazia(self) -> None:
        with self.assertRaises(ValueError):
            safe_calc("")


class ToolboxTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = TempRuntime()
        self.toolbox = self.tmp.runtime.toolbox

    def tearDown(self) -> None:
        self.tmp.close()

    def test_ferramenta_desconhecida(self) -> None:
        result = self.toolbox.run("faz_tudo", {})
        self.assertFalse(result["ok"])
        self.assertIn("desconhecida", result["erro"])

    def test_argumento_extra_rejeitado(self) -> None:
        result = self.toolbox.run("agora", {"quando": "amanhã"})
        self.assertFalse(result["ok"])
        self.assertIn("não reconhecidos", result["erro"])

    def test_calcular(self) -> None:
        result = self.toolbox.run("calcular", {"expressao": "7*6"})
        self.assertTrue(result["ok"])
        self.assertEqual(result["resultado"], 42)

    def test_escrita_exige_confirmacao(self) -> None:
        result = self.toolbox.run("anotacao_salvar", {"titulo": "x", "texto": "y"})
        self.assertTrue(result["ok"])
        self.assertFalse(result["salvo"])
        self.assertEqual(self.tmp.runtime.store.list_notes(), [])

    def test_escrita_confirmada(self) -> None:
        result = self.toolbox.run(
            "anotacao_salvar", {"titulo": "Reunião", "texto": "pauta", "confirmado": True}
        )
        self.assertTrue(result["salvo"])
        notes = self.tmp.runtime.store.list_notes()
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0]["title"], "Reunião")

    def test_escrita_desativada_na_config(self) -> None:
        self.tmp.runtime.cfg["agent"]["allow_write_tools"] = False
        result = self.toolbox.run(
            "anotacao_salvar", {"titulo": "x", "texto": "y", "confirmado": True}
        )
        self.assertFalse(result["ok"])
        self.assertIn("desativadas", result["erro"])

    def test_leitura_fora_do_inbox_bloqueada(self) -> None:
        for caminho in ["../config.json", "..\\..\\windows\\win.ini", "/etc/passwd", "C:/Windows/win.ini"]:
            with self.subTest(caminho=caminho):
                result = self.toolbox.run("arquivo_ler", {"caminho": caminho})
                self.assertFalse(result["ok"])

    def test_leitura_dentro_do_inbox(self) -> None:
        target = self.tmp.runtime.paths["inbox"] / "nota.txt"
        target.write_text("linha de teste", encoding="utf-8")
        result = self.toolbox.run("arquivo_ler", {"caminho": "nota.txt"})
        self.assertTrue(result["ok"])
        self.assertIn("linha de teste", result["conteudo"])

    def test_todas_as_ferramentas_tem_schema_valido(self) -> None:
        for spec in self.toolbox.specs():
            with self.subTest(tool=spec["name"]):
                self.assertTrue(spec["name"])
                self.assertTrue(spec["description"])
                self.assertEqual(spec["schema"]["type"], "object")
                self.assertIsInstance(spec["schema"]["properties"], dict)


if __name__ == "__main__":
    unittest.main()
