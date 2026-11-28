"""API HTTP local do Nexo Local.

Todas as rotas são servidas em 127.0.0.1 e não fazem chamadas externas.
A UI (HTML/JS) consome exatamente estas rotas.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from . import agent as agent_module
from . import config as config_module
from .llm import list_local_models

MAX_MESSAGE_CHARS = 8000
MAX_DOC_CHARS = 2_000_000


class ApiError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


# --------------------------------------------------------------------- utilidades
def _as_int(value: Any, field: str, low: int, high: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ApiError(400, f"Campo '{field}' deve ser inteiro.") from None
    if not low <= number <= high:
        raise ApiError(400, f"Campo '{field}' deve estar entre {low} e {high}.")
    return number


def _as_float(value: Any, field: str, low: float, high: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ApiError(400, f"Campo '{field}' deve ser numérico.") from None
    if not low <= number <= high:
        raise ApiError(400, f"Campo '{field}' deve estar entre {low} e {high}.")
    return number


def sanitize_patch(patch: Any) -> dict[str, Any]:
    """Valida o que a UI pode alterar. Nada de URL remota, nada de valor absurdo."""
    if not isinstance(patch, dict):
        raise ApiError(400, "Corpo deve ser um objeto JSON.")

    unknown = set(patch) - set(config_module.DEFAULTS)
    if unknown:
        raise ApiError(400, f"Seções desconhecidas: {', '.join(sorted(unknown))}")

    clean: dict[str, Any] = {}
    if "app" in patch:
        app = patch["app"] or {}
        if not isinstance(app, dict):
            raise ApiError(400, "app deve ser objeto.")
        clean_app: dict[str, Any] = {}
        if "port" in app:
            clean_app["port"] = _as_int(app["port"], "app.port", 1024, 65535)
        if "host" in app:
            if str(app["host"]) not in {"127.0.0.1", "localhost"}:
                raise ApiError(400, "Por segurança o host deve ser 127.0.0.1 ou localhost.")
            clean_app["host"] = str(app["host"])
        if "open_browser" in app:
            clean_app["open_browser"] = bool(app["open_browser"])
        if clean_app:
            clean["app"] = clean_app

    if "llm" in patch:
        llm = patch["llm"] or {}
        if not isinstance(llm, dict):
            raise ApiError(400, "llm deve ser objeto.")
        clean_llm: dict[str, Any] = {}
        if "backend" in llm:
            backend = str(llm["backend"]).lower()
            if backend not in {"auto", "ollama", "openai-compat", "demo"}:
                raise ApiError(400, "llm.backend deve ser auto|ollama|openai-compat|demo.")
            clean_llm["backend"] = backend
        if "base_url" in llm:
            url = str(llm["base_url"]).strip().rstrip("/")
            try:
                config_module.assert_loopback(url)
            except ValueError as exc:
                raise ApiError(400, str(exc)) from None
            clean_llm["base_url"] = url
        if "model" in llm:
            model = str(llm["model"]).strip()
            if not model or len(model) > 120:
                raise ApiError(400, "llm.model inválido.")
            clean_llm["model"] = model
        if "temperature" in llm:
            clean_llm["temperature"] = _as_float(llm["temperature"], "llm.temperature", 0.0, 2.0)
        if "max_tokens" in llm:
            clean_llm["max_tokens"] = _as_int(llm["max_tokens"], "llm.max_tokens", 64, 8192)
        if "timeout_s" in llm:
            clean_llm["timeout_s"] = _as_int(llm["timeout_s"], "llm.timeout_s", 5, 900)
        if "num_ctx" in llm:
            clean_llm["num_ctx"] = _as_int(llm["num_ctx"], "llm.num_ctx", 512, 32768)
        if "native_tools" in llm:
            clean_llm["native_tools"] = bool(llm["native_tools"])
        if clean_llm:
            clean["llm"] = clean_llm

    if "agent" in patch:
        ag = patch["agent"] or {}
        if not isinstance(ag, dict):
            raise ApiError(400, "agent deve ser objeto.")
        clean_ag: dict[str, Any] = {}
        if "max_steps" in ag:
            clean_ag["max_steps"] = _as_int(ag["max_steps"], "agent.max_steps", 1, 20)
        if "max_seconds" in ag:
            clean_ag["max_seconds"] = _as_int(ag["max_seconds"], "agent.max_seconds", 10, 1800)
        if "history_messages" in ag:
            clean_ag["history_messages"] = _as_int(ag["history_messages"], "agent.history_messages", 0, 40)
        if "context_chars" in ag:
            clean_ag["context_chars"] = _as_int(ag["context_chars"], "agent.context_chars", 0, 16000)
        if "allow_write_tools" in ag:
            clean_ag["allow_write_tools"] = bool(ag["allow_write_tools"])
        if clean_ag:
            clean["agent"] = clean_ag

    if "rag" in patch:
        rag = patch["rag"] or {}
        if not isinstance(rag, dict):
            raise ApiError(400, "rag deve ser objeto.")
        clean_rag: dict[str, Any] = {}
        if "top_k" in rag:
            clean_rag["top_k"] = _as_int(rag["top_k"], "rag.top_k", 1, 10)
        if "chunk_chars" in rag:
            clean_rag["chunk_chars"] = _as_int(rag["chunk_chars"], "rag.chunk_chars", 200, 4000)
        if "overlap" in rag:
            clean_rag["overlap"] = _as_int(rag["overlap"], "rag.overlap", 0, 1000)
        if "min_score" in rag:
            clean_rag["min_score"] = _as_float(rag["min_score"], "rag.min_score", 0.0, 100.0)
        if clean_rag:
            clean["rag"] = clean_rag

    return clean


# --------------------------------------------------------------------- despacho
def dispatch(rt, method: str, path: str, query: dict[str, list[str]], body: Any) -> tuple[int, dict[str, Any]]:
    try:
        return _dispatch(rt, method.upper(), path.rstrip("/") or "/", query, body)
    except ApiError as exc:
        return exc.status, {"ok": False, "erro": exc.message}
    except ValueError as exc:
        return 400, {"ok": False, "erro": str(exc)}
    except FileNotFoundError as exc:
        return 404, {"ok": False, "erro": f"Arquivo não encontrado: {exc}"}
    except Exception as exc:  # noqa: BLE001 - a API nunca deve derrubar o servidor
        rt.store.log("api.error", {"path": path, "method": method, "erro": f"{type(exc).__name__}: {exc}"})
        return 500, {"ok": False, "erro": f"{type(exc).__name__}: {exc}"}


def _dispatch(rt, method: str, path: str, query, body) -> tuple[int, dict[str, Any]]:
    body = body if isinstance(body, dict) else {}

    # ---------------------------------------------------------------- sistema
    if path == "/api/health" and method == "GET":
        return 200, {"ok": True, **rt.health()}

    if path == "/api/config":
        if method == "GET":
            return 200, {"ok": True, "config": config_module.public_config(rt.cfg)}
        if method == "PUT":
            patch = sanitize_patch(body.get("config", body))
            merged = rt.apply_config(patch)
            return 200, {"ok": True, "config": config_module.public_config(merged),
                         "mensagem": "Configuração salva em config.json."}

    if path == "/api/models" and method == "GET":
        return 200, {"ok": True, **list_local_models(rt.cfg)}

    if path == "/api/models/detect" and method == "POST":
        rt.reset_client()
        info = rt.model_info()
        data = list_local_models(rt.cfg)
        return 200, {"ok": True, "ativo": info, **data}

    if path == "/api/selftest":
        if method == "POST" or method == "GET":
            return 200, {"ok": True, "relatorio": rt.selftest()}

    if path == "/api/skills" and method == "GET":
        return 200, {"ok": True, "skills": agent_module.list_skills(rt.paths["skills"])}

    if path == "/api/audit" and method == "GET":
        limit = int(query.get("limit", ["80"])[0] or 80)
        return 200, {"ok": True, "eventos": rt.store.list_audit(max(1, min(500, limit)))}

    if path == "/api/backup" and method == "GET":
        return 200, {
            "ok": True,
            "backup": {
                "app": config_module.APP_NAME,
                "version": config_module.VERSION,
                "exported_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                "config": rt.cfg,
                "conversations": rt.store.list_conversations(500),
                "documents": rt.store.list_documents(),
                "notes": rt.store.list_notes(500),
            },
        }

    # ---------------------------------------------------------------- conversas
    if path == "/api/conversations":
        if method == "GET":
            return 200, {"ok": True, "conversas": rt.store.list_conversations(80)}
        if method == "POST":
            title = str(body.get("title", "")).strip() or "Nova conversa"
            return 201, {"ok": True, "conversa": rt.store.create_conversation(title)}

    if path.startswith("/api/conversations/"):
        rest = path[len("/api/conversations/"):]
        parts = rest.split("/")
        conv_id = parts[0]

        if len(parts) == 1 and method == "DELETE":
            rt.store.delete_conversation(conv_id)
            return 200, {"ok": True}

        if len(parts) == 2 and parts[1] == "messages" and method == "GET":
            conv = rt.store.get_conversation(conv_id)
            if not conv:
                raise ApiError(404, "Conversa não encontrada.")
            return 200, {"ok": True, "conversa": conv, "mensagens": rt.store.list_messages(conv_id)}

        if len(parts) == 2 and parts[1] == "runs" and method == "GET":
            runs = [r for r in rt.store.list_runs(80) if r["conv_id"] == conv_id]
            return 200, {"ok": True, "execucoes": runs}

    # ---------------------------------------------------------------- chat
    if path == "/api/chat" and method == "POST":
        message = str(body.get("message", "")).strip()
        if not message:
            raise ApiError(400, "Mensagem vazia.")
        if len(message) > MAX_MESSAGE_CHARS:
            raise ApiError(400, f"Mensagem muito longa (máx. {MAX_MESSAGE_CHARS} caracteres).")

        conv_id = str(body.get("conversation_id") or "").strip()
        if conv_id:
            if not rt.store.get_conversation(conv_id):
                raise ApiError(404, "Conversa não encontrada.")
        else:
            conv = rt.store.create_conversation(message.replace("\n", " ")[:60])
            conv_id = conv["id"]

        skill = str(body.get("skill") or "geral")
        rt.store.add_message(conv_id, "user", message)
        info = rt.model_info()
        run_id = rt.store.create_run(conv_id, message, info.get("model", "auto"), skill, bool(info.get("demo")))

        def worker() -> None:
            try:
                client = rt.client()
                result = agent_module.run(
                    rt.store, rt.cfg, rt.toolbox, client, conv_id, message, skill,
                    rt.paths["skills"], run_id=run_id,
                )
                rt.store.add_message(
                    conv_id,
                    "assistant",
                    result["answer"],
                    {
                        "run_id": run_id,
                        "status": result["status"],
                        "demo": result["demo"],
                        "elapsed_ms": result["elapsed_ms"],
                        "steps": len(result["steps"]),
                    },
                )
                conv = rt.store.get_conversation(conv_id)
                if conv and conv["title"].startswith("Nova conversa"):
                    rt.store.touch_conversation(conv_id, title=message.replace("\n", " ")[:60])
            except Exception as exc:  # noqa: BLE001
                rt.store.finish_run(run_id, "erro", f"Falha na execução: {exc}", str(exc))
                rt.store.add_message(conv_id, "assistant", f"Falha na execução: {exc}", {"run_id": run_id, "status": "erro"})

        thread = threading.Thread(target=worker, name=f"run-{run_id}", daemon=True)
        rt.track(thread)
        thread.start()
        return 202, {"ok": True, "run_id": run_id, "conversation_id": conv_id, "demo": bool(info.get("demo"))}

    # ---------------------------------------------------------------- execuções
    if path == "/api/runs" and method == "GET":
        limit = int(query.get("limit", ["40"])[0] or 40)
        return 200, {"ok": True, "execucoes": rt.store.list_runs(max(1, min(200, limit)))}

    if path.startswith("/api/runs/"):
        run_id = path[len("/api/runs/"):]
        if method == "GET":
            run = rt.store.get_run(run_id)
            if not run:
                raise ApiError(404, "Execução não encontrada.")
            return 200, {"ok": True, "execucao": run}
        if method == "DELETE":
            rt.store.delete_run(run_id)
            return 200, {"ok": True}

    # ---------------------------------------------------------------- ferramentas
    if path == "/api/tools" and method == "GET":
        return 200, {"ok": True, "ferramentas": rt.toolbox.specs()}

    if path.startswith("/api/tools/") and path.endswith("/run") and method == "POST":
        name = path[len("/api/tools/"):-len("/run")]
        args = body.get("args", body.get("argumentos", {}))
        if not isinstance(args, dict):
            raise ApiError(400, "args deve ser um objeto JSON.")
        result = rt.toolbox.run(name, args)
        status = 200 if result.get("ok") else 400
        return status, {"ok": bool(result.get("ok")), "resultado": result}

    # ---------------------------------------------------------------- conhecimento
    if path == "/api/knowledge/stats" and method == "GET":
        stats = rt.store.knowledge_stats()
        return 200, {"ok": True, **stats,
                     "behavior": "busca lexical BM25, local, sem embeddings"}

    if path == "/api/knowledge/docs":
        if method == "GET":
            return 200, {"ok": True, "documentos": rt.store.list_documents()}
        if method == "POST":
            return _ingest(rt, body)

    if path.startswith("/api/knowledge/docs/") and method == "DELETE":
        doc_id = path[len("/api/knowledge/docs/"):]
        rt.store.delete_document(doc_id)
        rt.retriever.invalidate()
        rt.store.log("knowledge.delete", {"doc_id": doc_id})
        return 200, {"ok": True}

    if path == "/api/knowledge/search" and method == "POST":
        q = str(body.get("query", "")).strip()
        if not q:
            raise ApiError(400, "Consulta vazia.")
        top_k = int(body.get("top_k", rt.cfg["rag"]["top_k"]))
        results = rt.retriever.search(q, top_k=max(1, min(10, top_k)))
        return 200, {"ok": True, "total": len(results), "resultados": results}

    if path == "/api/inbox" and method == "GET":
        result = rt.toolbox.run("arquivo_listar", {})
        return 200, {"ok": True, "inbox": result}

    if path == "/api/inbox/ingest" and method == "POST":
        relative = str(body.get("caminho", "")).strip()
        if not relative:
            raise ApiError(400, "Informe o caminho do arquivo em inbox/.")
        read = rt.toolbox.run("arquivo_ler", {"caminho": relative, "max_caracteres": 2_000_000})
        if not read.get("ok"):
            raise ApiError(400, read.get("erro", "Falha ao ler arquivo."))
        doc = rt.retriever.ingest_text(
            title=str(body.get("title") or Path(relative).stem),
            text=read["conteudo"],
            source=f"inbox/{relative}",
        )
        rt.store.log("knowledge.ingest", {"doc": doc["id"], "origem": relative})
        return 201, {"ok": True, "documento": doc}

    raise ApiError(404, f"Rota não encontrada: {method} {path}")


def _ingest(rt, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    content = body.get("content", body.get("conteudo"))
    if content is None:
        raise ApiError(400, "Envie 'content' (texto) ou use /api/inbox/ingest.")
    content = str(content)
    if len(content) > MAX_DOC_CHARS:
        raise ApiError(400, f"Documento muito grande (máx. {MAX_DOC_CHARS} caracteres).")
    if not content.strip():
        raise ApiError(400, "Documento vazio.")

    title = str(body.get("title") or body.get("titulo") or "Documento").strip()[:120]
    source = str(body.get("source") or body.get("origem") or "colado na interface")
    doc = rt.retriever.ingest_text(title=title, text=content, source=source)
    rt.store.log("knowledge.ingest", {"doc": doc["id"], "title": title, "chars": len(content)})
    return 201, {"ok": True, "documento": doc}


def dumps(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, default=str)
