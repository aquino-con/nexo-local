"""Runtime: junta configuração, banco, índice e ferramentas em um único objeto.

Também concentra o autoteste de offline (usado pela tela Sistema e pelo CLI).
"""

from __future__ import annotations

import importlib
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any

from . import config as config_module
from .llm import list_local_models, resolve_llm
from .rag import Retriever
from .store import Store
from .tools import build_toolbox


class Runtime:
    def __init__(self, overrides: dict[str, Any] | None = None) -> None:
        self.cfg = config_module.load(overrides)
        self.paths = config_module.paths(self.cfg)
        self.store = Store(self.paths["db"])
        self.retriever = Retriever(self.store, self.cfg)
        self.toolbox = build_toolbox(self.cfg, self.store, self.retriever, self.paths)
        self._client: Any = None
        self._info: dict[str, Any] = {}
        self._lock = threading.Lock()
        self._threads: list[threading.Thread] = []
        self._run_controls: dict[str, dict[str, Any]] = {}

    # ------------------------------------------------------------------ controle de execução
    def register_run_control(self, run_id: str) -> dict[str, Any]:
        with self._lock:
            self._run_controls[run_id] = {
                "cancel": threading.Event(),
                "approval_event": threading.Event(),
                "approved": None,
                "pending": None,
                "subscribers": [],
            }
        return self._run_controls[run_id]

    def clear_run_control(self, run_id: str) -> None:
        with self._lock:
            ctrl = self._run_controls.pop(run_id, None)
            if ctrl:
                for q in ctrl.get("subscribers", []):
                    q.put(None)

    def subscribe_run(self, run_id: str):
        import queue
        q: queue.Queue = queue.Queue()
        with self._lock:
            ctrl = self._run_controls.get(run_id)
            if not ctrl:
                return None
            ctrl["subscribers"].append(q)
        return q

    def unsubscribe_run(self, run_id: str, q: Any) -> None:
        with self._lock:
            ctrl = self._run_controls.get(run_id)
            if ctrl and q in ctrl.get("subscribers", []):
                ctrl["subscribers"].remove(q)

    def emit_run_event(self, run_id: str, event: dict[str, Any]) -> None:
        with self._lock:
            ctrl = self._run_controls.get(run_id)
            subs = list(ctrl.get("subscribers", [])) if ctrl else []
        for q in subs:
            q.put(event)

    def get_pending_action(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            ctrl = self._run_controls.get(run_id)
            return dict(ctrl["pending"]) if ctrl and ctrl.get("pending") else None

    def request_approval(self, run_id: str, tool_name: str, tool_args: dict[str, Any], timeout_s: float = 120.0) -> bool:
        with self._lock:
            ctrl = self._run_controls.get(run_id)
            if not ctrl:
                return False
            ctrl["approved"] = None
            ctrl["approval_event"].clear()
            ctrl["pending"] = {"tool": tool_name, "args": tool_args}
        self.store.set_run_status(run_id, "aguardando_aprovacao")
        signaled = ctrl["approval_event"].wait(timeout=timeout_s)
        with self._lock:
            ctrl["pending"] = None
            approved = bool(ctrl["approved"]) if signaled else False
        if not ctrl["cancel"].is_set():
            self.store.set_run_status(run_id, "running")
        return approved

    def resolve_approval(self, run_id: str, approved: bool) -> bool:
        with self._lock:
            ctrl = self._run_controls.get(run_id)
            if not ctrl or not ctrl.get("pending"):
                return False
            ctrl["approved"] = bool(approved)
            ctrl["approval_event"].set()
            return True

    def cancel_run(self, run_id: str) -> bool:
        with self._lock:
            ctrl = self._run_controls.get(run_id)
            if not ctrl:
                return False
            ctrl["cancel"].set()
            ctrl["approved"] = False
            ctrl["approval_event"].set()
            return True

    # ------------------------------------------------------------------ modelo
    def client(self) -> Any:
        with self._lock:
            if self._client is None:
                self._client, self._info = resolve_llm(self.cfg, self.store)
            return self._client

    def model_info(self) -> dict[str, Any]:
        self.client()
        return dict(self._info)

    def reset_client(self) -> None:
        with self._lock:
            self._client = None
            self._info = {}

    # ------------------------------------------------------------------ config
    def apply_config(self, patch: dict[str, Any]) -> dict[str, Any]:
        merged = config_module.deep_merge(self.cfg, patch or {})
        config_module.assert_loopback(str(merged["llm"]["base_url"]))
        config_module.save(merged)
        self.cfg = merged
        self.paths = config_module.paths(self.cfg)
        self.retriever.cfg = self.cfg
        self.retriever.invalidate()
        self.toolbox.cfg = self.cfg
        self.toolbox.paths = self.paths
        self.reset_client()
        self.store.log("config.update", patch)
        return self.cfg

    # ------------------------------------------------------------------ threads
    def track(self, thread: threading.Thread) -> None:
        self._threads = [t for t in self._threads if t.is_alive()]
        self._threads.append(thread)

    def join_threads(self, timeout: float = 5.0) -> None:
        for thread in list(self._threads):
            thread.join(timeout=timeout)

    # ------------------------------------------------------------------ saúde
    def health(self) -> dict[str, Any]:
        info = self.model_info()
        return {
            "app": config_module.APP_NAME,
            "version": config_module.VERSION,
            "offline": True,
            "demo": bool(info.get("demo")),
            "backend": info.get("backend"),
            "model": info.get("model"),
            "note": info.get("note", ""),
            "knowledge": self.store.knowledge_stats(),
            "config": {
                "host": self.cfg["app"]["host"],
                "port": self.cfg["app"]["port"],
                "base_url": self.cfg["llm"]["base_url"],
            },
        }

    # ------------------------------------------------------------------ autoteste
    def selftest(self) -> dict[str, Any]:
        checks: list[dict[str, Any]] = []

        def check(name: str, ok: bool, detail: str = "") -> None:
            checks.append({"check": name, "ok": bool(ok), "detail": detail})

        check(
            "Python >= 3.10",
            sys.version_info >= (3, 10),
            f"versão atual {sys.version.split()[0]}",
        )

        # escrita no diretório de dados
        try:
            with tempfile.NamedTemporaryFile(dir=self.paths["data"], delete=True) as tmp:
                tmp.write(b"ok")
                tmp.flush()
            check("Diretório de dados gravável", True, str(self.paths["data"]))
        except OSError as exc:
            check("Diretório de dados gravável", False, str(exc))

        # banco
        try:
            stats = self.store.knowledge_stats()
            check("Banco SQLite operacional", True, f"{stats['docs']} doc(s), {stats['chunks']} trecho(s)")
        except Exception as exc:  # noqa: BLE001
            check("Banco SQLite operacional", False, str(exc))

        # loopback
        try:
            config_module.assert_loopback(str(self.cfg["llm"]["base_url"]))
            check(
                "Modelo configurado em loopback",
                True,
                str(self.cfg["llm"]["base_url"]),
            )
        except ValueError as exc:
            check("Modelo configurado em loopback", False, str(exc))

        # dependências: só stdlib
        external = self._external_imports()
        check(
            "Sem dependências de terceiros",
            not external,
            "apenas biblioteca padrão" if not external else f"encontrado: {', '.join(sorted(external))}",
        )

        # UI sem recursos remotos
        remote = self._remote_assets()
        check(
            "Interface sem recursos remotos (CDN)",
            not remote,
            "nenhuma referência externa" if not remote else "referências: " + ", ".join(remote[:5]),
        )

        # modelo
        info = self.model_info()
        if info.get("demo"):
            check("Modelo local ativo", False, f"modo demonstração — {info.get('note', '')}")
        else:
            check("Modelo local ativo", True, f"{info.get('backend')} / {info.get('model')}")

        # índice
        try:
            results = self.retriever.search("teste", top_k=1)
            check(
                "Índice de conhecimento consultável",
                True,
                f"{len(results)} resultado(s) para 'teste'",
            )
        except Exception as exc:  # noqa: BLE001
            check("Índice de conhecimento consultável", False, str(exc))

        # permissão de escrita do agente
        check(
            "Ferramentas de escrita",
            bool(self.cfg["agent"]["allow_write_tools"]),
            "habilitadas (exigem confirmado=true)" if self.cfg["agent"]["allow_write_tools"] else "bloqueadas",
        )

        passed = sum(1 for c in checks if c["ok"])
        return {
            "ok": passed == len(checks),
            "passed": passed,
            "total": len(checks),
            "checks": checks,
        }

    def _external_imports(self) -> set[str]:
        """Verifica se algum módulo do app importa algo fora da stdlib."""
        stdlib = set(getattr(sys, "stdlib_module_names", set()))
        local = {"app", "__future__"}
        found: set[str] = set()
        for path in (config_module.ROOT / "app").glob("*.py"):
            try:
                source = path.read_text(encoding="utf-8")
            except OSError:
                continue
            for line in source.splitlines():
                stripped = line.strip()
                if stripped.startswith("import "):
                    module = stripped[7:].split()[0].split(".")[0].strip(",")
                elif stripped.startswith("from ") and " import " in stripped:
                    module = stripped[5:].split(" import ")[0].split(".")[0].strip()
                else:
                    continue
                if module and module not in stdlib and module not in local:
                    found.add(module)
        return found

    def _remote_assets(self) -> list[str]:
        """Garante que a UI não dependa de CDN (nada de <script src='http...'>)."""
        hits: list[str] = []
        allowed_hosts = ("127.0.0.1", "localhost", "www.w3.org")
        static = self.paths["static"]
        if not static.exists():
            return hits
        for path in static.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in {".html", ".css", ".js", ".svg"}:
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            for marker in ("http://", "https://", "//cdn.", "unpkg.com", "jsdelivr"):
                if marker in text and marker in ("http://", "https://"):
                    for line in text.splitlines():
                        if marker in line and not any(host in line for host in allowed_hosts):
                            hits.append(f"{path.name}: {line.strip()[:80]}")
                            break
                elif marker in text and marker not in ("http://", "https://"):
                    hits.append(f"{path.name}: {marker}")
        return hits
