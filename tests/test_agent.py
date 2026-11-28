"""Testes do loop do agente: parser, ferramentas, limites e persistência."""

from __future__ import annotations

import unittest

from app import agent as agent_module
from app.llm import LLMResponse, LocalLLM
from tests.helpers import TempRuntime, sample_knowledge


class ParserTests(unittest.TestCase):
    def test_json_puro(self) -> None:
        name, text = agent_module.parse_model_output('{"tool": "agora", "args": {}}')
        self.assertEqual(name, "agora")
        self.assertEqual(text, "")

    def test_json_em_cerca(self) -> None:
        raw = 'Vou consultar.\n```json\n{"tool": "calcular", "args": {"expressao": "2+2"}}\n```'
        name, _ = agent_module.parse_model_output(raw)
        self.assertEqual(name, "calcular")

    def test_json_com_texto_em_volta(self) -> None:
        raw = 'Preciso disso: {"tool": "agora", "args": {}} pronto'
        name, _ = agent_module.parse_model_output(raw)
        self.assertEqual(name, "agora")

    def test_chave_resposta(self) -> None:
        name, text = agent_module.parse_model_output('{"resposta": "São 10 horas."}')
        self.assertIsNone(name)
        self.assertEqual(text, "São 10 horas.")

    def test_texto_livre(self) -> None:
        name, text = agent_module.parse_model_output("Resposta: o prazo é de 7 dias.")
        self.assertIsNone(name)
        self.assertEqual(text, "o prazo é de 7 dias.")

    def test_json_invalido_vira_texto(self) -> None:
        name, text = agent_module.parse_model_output('{"tool": quebrado')
        self.assertIsNone(name)
        self.assertIn("quebrado", text)


class FakeAlwaysTool:
    backend_name = "fake"
    model = "fake-tool"

    def __init__(self) -> None:
        self.calls = 0

    def chat(self, messages, tools=None):
        self.calls += 1
        return LLMResponse(
            text="",
            tool_calls=[{"id": f"c{self.calls}", "name": "calcular", "args": {"expressao": "1+1"}}],
            model=self.model,
            elapsed_ms=1,
            backend=self.backend_name,
        )


class AgentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = TempRuntime()
        self.rt = self.tmp.runtime
        self.client = self.rt.client()

    def tearDown(self) -> None:
        self.tmp.close()

    def _run(self, question: str, skill: str = "geral", client=None) -> dict:
        conv = self.rt.store.create_conversation("teste")
        self.rt.store.add_message(conv["id"], "user", question)
        return agent_module.run(
            self.rt.store, self.rt.cfg, self.rt.toolbox, client or self.client,
            conv["id"], question, skill, self.rt.paths["skills"],
        )

    def test_pergunta_com_base_local(self) -> None:
        self.tmp.ingest("Política de Devolução", sample_knowledge())
        result = self._run("Qual o prazo de reclamação para produto com defeito?")

        self.assertEqual(result["status"], "ok")
        self.assertIn("modo demonstração", result["answer"])
        self.assertIn("30 dias", result["answer"])

        kinds = [step["kind"] for step in result["steps"]]
        self.assertIn("contexto", kinds)
        self.assertIn("ferramenta", kinds)
        self.assertIn("resposta", kinds)

    def test_calculo(self) -> None:
        result = self._run("quanto é 12*35?")
        self.assertEqual(result["status"], "ok")
        self.assertIn("420", result["answer"])
        tools_used = [s.get("tool") for s in result["steps"] if s["kind"] == "ferramenta"]
        self.assertIn("calcular", tools_used)

    def test_escrita_confirmada(self) -> None:
        result = self._run("anote: comprar café para a reunião de sexta")
        self.assertEqual(result["status"], "ok")
        self.assertIn("Anotação gravada", result["answer"])
        notes = self.rt.store.list_notes()
        self.assertEqual(len(notes), 1)
        self.assertIn("café", notes[0]["body"])

    def test_sem_base_responde_sem_inventar(self) -> None:
        result = self._run("Qual é a senha do wifi?")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["steps"][0]["kind"], "contexto")

    def test_limite_de_passos(self) -> None:
        self.rt.cfg["agent"]["max_steps"] = 2
        result = self._run("some dois números", client=FakeAlwaysTool())
        self.assertEqual(result["status"], "limite")
        self.assertIn("limite de passos", result["answer"].lower())

    def test_modelo_indisponivel(self) -> None:
        broken = LocalLLM(
            {**self.rt.cfg, "llm": {**self.rt.cfg["llm"], "base_url": "http://127.0.0.1:9", "timeout_s": 3}},
            "teste",
        )
        result = self._run("qualquer coisa", client=broken)
        self.assertEqual(result["status"], "erro")
        self.assertIn("modelo local", result["answer"].lower())

    def test_execucao_persistida(self) -> None:
        self.tmp.ingest("Manual", sample_knowledge())
        result = self._run("Qual o prazo de devolução?")
        stored = self.rt.store.get_run(result["run_id"])
        self.assertIsNotNone(stored)
        self.assertEqual(stored["status"], "ok")
        self.assertGreaterEqual(len(stored["steps"]), 2)
        self.assertTrue(stored["answer"])
        self.assertIsNotNone(stored["finished_at"])

    def test_skill_invalida_cai_para_geral(self) -> None:
        result = self._run("olá", skill="../../etc/passwd")
        self.assertEqual(result["skill"], "Geral")

    def test_skill_valida_e_usada(self) -> None:
        self.rt.cfg["agent"]["max_steps"] = 1
        result = self._run("relate o campo", skill="diario_campo")
        self.assertEqual(result["skill"], "Diario Campo")


if __name__ == "__main__":
    unittest.main()
