"""Suíte de avaliação automatizada (evals) do Nexo Local.

Executa casos representativos contra o runtime configurado (modelo local ou demo)
e produz um relatório objetivo de acurácia, uso de ferramentas e latência.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from . import agent as agent_module
from .runtime import Runtime

DEFAULT_CASES: list[dict[str, Any]] = [
    {
        "id": "calc_basico",
        "question": "Quanto é (1850 * 12) / 100?",
        "expected_tool": "calcular",
        "expected_substr": "222",
    },
    {
        "id": "rag_politica_defeito",
        "question": "Qual o prazo para reclamar produto com defeito?",
        "expected_tool": "conhecimento_buscar",
        "expected_substr": "30",
        "doc_title": "Política de Atendimento",
        "doc_text": "Produtos com defeito de fabricação têm prazo de 30 dias para troca ou reparo.",
    },
    {
        "id": "escrita_anotacao",
        "question": "Anote: conferir relatório de campo amanhã.",
        "expected_tool": "anotacao_salvar",
        "expected_substr": "",
    },
    {
        "id": "sem_contexto_nao_inventa",
        "question": "Qual é a senha secreta do servidor remoto?",
        "expected_tool": None,
        "expected_substr": "",
    },
]


def run_eval(use_demo: bool = False) -> dict[str, Any]:
    """Roda a suíte de avaliação em um diretório temporário isolado."""
    with tempfile.TemporaryDirectory(prefix="nexo_eval_") as tmp:
        overrides: dict[str, Any] = {"app": {"data_dir": str(Path(tmp) / "data")}}
        if use_demo:
            overrides["llm"] = {"backend": "demo"}
        rt = Runtime(overrides)
        try:
            client = rt.client()
            results: list[dict[str, Any]] = []
            for case in DEFAULT_CASES:
                if case.get("doc_text"):
                    rt.retriever.ingest_text(
                        case.get("doc_title", "Doc"),
                        case["doc_text"],
                        source="eval",
                    )
                conv = rt.store.create_conversation(f"eval-{case['id']}")
                rt.store.add_message(conv["id"], "user", case["question"])
                res = agent_module.run(
                    rt.store,
                    rt.cfg,
                    rt.toolbox,
                    client,
                    conv["id"],
                    case["question"],
                    skill="geral",
                    skill_dir=rt.paths["skills"],
                )
                tools_used = [s.get("tool") for s in res["steps"] if s.get("kind") == "ferramenta"]
                ok = res["status"] == "ok"
                if case.get("expected_tool"):
                    ok = ok and (case["expected_tool"] in tools_used)
                if case.get("expected_substr"):
                    ok = ok and (case["expected_substr"].lower() in res["answer"].lower())
                results.append(
                    {
                        "id": case["id"],
                        "ok": ok,
                        "status": res["status"],
                        "tools_used": tools_used,
                        "elapsed_ms": res["elapsed_ms"],
                    }
                )
            passed = sum(1 for r in results if r["ok"])
            avg_ms = int(sum(r["elapsed_ms"] for r in results) / len(results)) if results else 0
            return {
                "ok": passed == len(results),
                "passed": passed,
                "total": len(results),
                "avg_ms": avg_ms,
                "model": getattr(client, "model", ""),
                "demo": getattr(client, "backend_name", "") == "demo",
                "cases": results,
            }
        finally:
            rt.store.close()
