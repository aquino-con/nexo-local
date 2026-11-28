"""Testes das melhorias implementadas: loop detector, HITL, novas ferramentas, RAG, backup e eval."""

from __future__ import annotations

import threading
import time
import unittest

from app import agent as agent_module
from app import api as api_module
from app import eval as eval_module
from app import rag as rag_module
from app.llm import LLMResponse
from tests.helpers import TempRuntime, sample_knowledge


class _LoopingLLM:
    backend_name = "fake"
    model = "fake-loop"

    def __init__(self) -> None:
        self.calls = 0
        self.seen_repeated_error = False

    def chat(self, messages, tools=None):
        self.calls += 1
        for m in messages:
            if m.get("role") == "tool" and "Chamada repetida bloqueada" in str(m.get("content", "")):
                self.seen_repeated_error = True
                return LLMResponse(text="Concluído após bloqueio.", model=self.model)
        return LLMResponse(
            text="",
            tool_calls=[{"id": f"c{self.calls}", "name": "calcular", "args": {"expressao": "2+2"}}],
            model=self.model,
        )


class _MultiReadLLM:
    backend_name = "fake"
    model = "fake-multi"

    def __init__(self) -> None:
        self.step = 0

    def chat(self, messages, tools=None):
        self.step += 1
        if self.step == 1:
            return LLMResponse(
                text="",
                tool_calls=[
                    {"id": "c1", "name": "agora", "args": {}},
                    {"id": "c2", "name": "calcular", "args": {"expressao": "3*7"}},
                ],
                model=self.model,
            )
        return LLMResponse(text="Tudo lido: 21.", model=self.model)


class ImprovementsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = TempRuntime()
        self.rt = self.tmp.runtime

    def tearDown(self) -> None:
        self.tmp.close()

    def test_loop_detector_bloqueia_chamada_repetida(self) -> None:
        conv = self.rt.store.create_conversation("loop")
        llm = _LoopingLLM()
        res = agent_module.run(
            self.rt.store, self.rt.cfg, self.rt.toolbox, llm,
            conv["id"], "calcule 2+2", skill_dir=self.rt.paths["skills"],
        )
        self.assertTrue(llm.seen_repeated_error)
        self.assertEqual(res["status"], "ok")
        self.assertIn("Concluído", res["answer"])

    def test_multiplas_ferramentas_leitura_no_mesmo_passo(self) -> None:
        conv = self.rt.store.create_conversation("multi")
        res = agent_module.run(
            self.rt.store, self.rt.cfg, self.rt.toolbox, _MultiReadLLM(),
            conv["id"], "que horas são e quanto é 3*7?", skill_dir=self.rt.paths["skills"],
        )
        self.assertEqual(res["status"], "ok")
        tools = [s.get("tool") for s in res["steps"] if s.get("kind") == "ferramenta"]
        self.assertEqual(tools, ["agora", "calcular"])

    def test_hitl_aprovacao_e_recusa_via_api(self) -> None:
        # Caso 1: recusa
        status, data = api_module.dispatch(
            self.rt, "POST", "/api/chat", {}, {"message": "anote: testar recusa HITL"}
        )
        self.assertEqual(status, 202)
        run_id = data["run_id"]

        for _ in range(40):
            _, r = api_module.dispatch(self.rt, "GET", f"/api/runs/{run_id}", {}, {})
            if r["execucao"]["status"] == "aguardando_aprovacao":
                break
            time.sleep(0.05)
        self.assertEqual(r["execucao"]["status"], "aguardando_aprovacao")
        self.assertEqual(r["execucao"]["pending_action"]["tool"], "anotacao_salvar")

        s_rej, _ = api_module.dispatch(self.rt, "POST", f"/api/runs/{run_id}/reject", {}, {})
        self.assertEqual(s_rej, 200)
        for _ in range(40):
            _, r = api_module.dispatch(self.rt, "GET", f"/api/runs/{run_id}", {}, {})
            if r["execucao"]["status"] not in ("running", "aguardando_aprovacao"):
                break
            time.sleep(0.05)
        self.assertEqual(len(self.rt.store.list_notes()), 0)

        # Caso 2: aprova
        _, data2 = api_module.dispatch(
            self.rt, "POST", "/api/chat", {}, {"message": "anote: testar aprovacao HITL"}
        )
        run_id2 = data2["run_id"]
        for _ in range(40):
            _, r2 = api_module.dispatch(self.rt, "GET", f"/api/runs/{run_id2}", {}, {})
            if r2["execucao"]["status"] == "aguardando_aprovacao":
                break
            time.sleep(0.05)
        s_app, _ = api_module.dispatch(self.rt, "POST", f"/api/runs/{run_id2}/approve", {}, {})
        self.assertEqual(s_app, 200)
        for _ in range(40):
            _, r2 = api_module.dispatch(self.rt, "GET", f"/api/runs/{run_id2}", {}, {})
            if r2["execucao"]["status"] not in ("running", "aguardando_aprovacao"):
                break
            time.sleep(0.05)
        self.assertEqual(len(self.rt.store.list_notes()), 1)

    def test_novas_ferramentas_e_validacao_schema(self) -> None:
        # Validação de obrigatório
        bad = self.rt.toolbox.run("calcular", {})
        self.assertFalse(bad["ok"])
        self.assertIn("obrigatório", bad["erro"])

        # Notas: salvar, buscar, apagar
        saved = self.rt.toolbox.run(
            "anotacao_salvar",
            {"titulo": "Projeto Atlas", "texto": "Entregar orçamento sexta", "confirmado": True},
        )
        self.assertTrue(saved["ok"])
        found = self.rt.toolbox.run("anotacao_buscar", {"consulta": "Atlas"})
        self.assertTrue(found["ok"])
        self.assertEqual(found["total"], 1)

        deleted = self.rt.toolbox.run("anotacao_apagar", {"id": saved["id"], "confirmado": True})
        self.assertTrue(deleted["ok"])
        self.assertTrue(deleted["apagado"])

        # Arquivo buscar
        (self.rt.paths["inbox"] / "notas_campo.txt").write_text("Linha 1\nPrazo final: 15 dias\n", encoding="utf-8")
        hits = self.rt.toolbox.run("arquivo_buscar", {"termo": "Prazo"})
        self.assertTrue(hits["ok"])
        self.assertEqual(hits["total"], 1)
        self.assertEqual(hits["ocorrencias"][0]["linha"], 2)

        # Conhecimento listar docs
        self.tmp.ingest("Política", sample_knowledge())
        docs = self.rt.toolbox.run("conhecimento_listar_docs", {})
        self.assertTrue(docs["ok"])
        self.assertEqual(docs["total"], 1)

    def test_deduplicacao_e_backup_restore_completo(self) -> None:
        d1 = self.rt.retriever.ingest_text("Doc A", sample_knowledge(), "teste")
        d2 = self.rt.retriever.ingest_text("Doc A cópia", sample_knowledge(), "teste2")
        self.assertFalse(d1.get("deduplicado"))
        self.assertTrue(d2.get("deduplicado"))
        self.assertEqual(self.rt.store.knowledge_stats()["docs"], 1)

        conv = self.rt.store.create_conversation("Backup conv")
        self.rt.store.add_message(conv["id"], "user", "Mensagem preservada")
        status, bkp = api_module.dispatch(self.rt, "GET", "/api/backup", {}, {})
        self.assertEqual(status, 200)
        self.assertEqual(len(bkp["backup"]["messages"]), 1)
        self.assertGreaterEqual(len(bkp["backup"]["chunks"]), 1)

        # Restaura em runtime limpo
        tmp2 = TempRuntime()
        try:
            s_res, res = api_module.dispatch(tmp2.runtime, "POST", "/api/restore", {}, {"backup": bkp["backup"]})
            self.assertEqual(s_res, 200)
            self.assertEqual(res["restaurado"]["messages"], 1)
            self.assertEqual(tmp2.runtime.store.knowledge_stats()["docs"], 1)
        finally:
            tmp2.close()

    def test_chunking_tabela_markdown_preserva_cabecalho(self) -> None:
        table = (
            "## Preços\n\n"
            "| Serviço | Valor |\n"
            "|---|---|\n"
            + "\n".join(f"| Item {i} | R$ {i * 100} |" for i in range(1, 30))
        )
        chunks = rag_module.split_chunks(table, chunk_chars=240, overlap=40)
        table_chunks = [ch for ch in chunks if "| Item " in ch]
        self.assertGreater(len(table_chunks), 1)
        for ch in table_chunks:
            self.assertIn("| Serviço | Valor |", ch)

    def test_skills_api_e_tema_claro(self) -> None:
        skill_path = self.rt.paths["skills"] / "custom_test.md"
        try:
            s_put, _ = api_module.dispatch(
                self.rt, "PUT", "/api/skills/custom_test", {}, {"content": "# Custom\n> Teste\nInstruções."}
            )
            self.assertEqual(s_put, 200)
            s_get, get_res = api_module.dispatch(self.rt, "GET", "/api/skills/custom_test", {}, {})
            self.assertEqual(s_get, 200)
            self.assertIn("Instruções", get_res["content"])
        finally:
            if skill_path.exists():
                skill_path.unlink()

        html = (self.rt.paths["static"] / "index.html").read_text(encoding="utf-8")
        self.assertIn('name="color-scheme" content="light"', html)

    def test_eval_demo(self) -> None:
        report = eval_module.run_eval(use_demo=True)
        self.assertTrue(report["ok"])
        self.assertEqual(report["passed"], report["total"])

    def test_migracao_banco_legado_sem_content_hash(self) -> None:
        import sqlite3
        import tempfile
        from pathlib import Path
        from app.store import Store

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "legacy.sqlite3"
            conn = sqlite3.connect(str(db_path))
            conn.execute(
                "CREATE TABLE docs (id TEXT PRIMARY KEY, title TEXT NOT NULL, source TEXT, "
                "created_at TEXT NOT NULL, chars INTEGER NOT NULL DEFAULT 0, chunks INTEGER NOT NULL DEFAULT 0)"
            )
            conn.commit()
            conn.close()

            store = Store(db_path)
            try:
                cols = {r[1] for r in store._db.execute("PRAGMA table_info(docs)").fetchall()}
                self.assertIn("content_hash", cols)
            finally:
                store.close()


if __name__ == "__main__":
    unittest.main()
