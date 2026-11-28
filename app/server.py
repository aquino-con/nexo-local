"""Servidor HTTP local do Nexo Local (biblioteca padrão, sem frameworks).

Escuta apenas em loopback. Serve a API em /api/* e a interface em /.
"""

from __future__ import annotations

import argparse
import json
import sys
import traceback
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import api as api_module
from . import config as config_module
from .runtime import Runtime

MAX_BODY_BYTES = 8 * 1024 * 1024

MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".webp": "image/webp",
    ".woff2": "font/woff2",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
}

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; font-src 'self'; connect-src 'self'; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
}


class NexoHandler(BaseHTTPRequestHandler):
    server_version = f"NexoLocal/{config_module.VERSION}"
    protocol_version = "HTTP/1.1"

    # silencia o log padrão; erros vão para stderr com contexto
    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        if getattr(self.server, "verbose", False):
            sys.stderr.write("[http] " + (fmt % args) + "\n")

    # ------------------------------------------------------------------ verbos
    def do_GET(self) -> None:  # noqa: N802
        self._handle("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._handle("POST")

    def do_PUT(self) -> None:  # noqa: N802
        self._handle("PUT")

    def do_DELETE(self) -> None:  # noqa: N802
        self._handle("DELETE")

    def do_HEAD(self) -> None:  # noqa: N802
        self._handle("HEAD")

    # ------------------------------------------------------------------ núcleo
    def _handle(self, method: str) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(parsed.path)
        query = urllib.parse.parse_qs(parsed.query)

        try:
            if method == "GET" and path.startswith("/api/runs/") and path.endswith("/stream"):
                run_id = path[len("/api/runs/"):-len("/stream")].strip("/")
                self._serve_run_stream(run_id)
                return
            if path.startswith("/api/"):
                if method in ("POST", "PUT", "DELETE") and not self._origin_allowed():
                    self._send_json(403, {"ok": False, "erro": "Origem da requisição não permitida."})
                    return
                body = self._read_json_body() if method in ("POST", "PUT", "DELETE") else {}
                status, payload = api_module.dispatch(self.server.runtime, method, path, query, body)
                self._send_json(status, payload, head_only=(method == "HEAD"))
                return
            if method in ("GET", "HEAD"):
                self._serve_static(path, head_only=(method == "HEAD"))
                return
            self._send_json(405, {"ok": False, "erro": "Método não permitido."})
        except BrokenPipeError:
            pass
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            try:
                self._send_json(500, {"ok": False, "erro": "Erro interno do servidor."})
            except Exception:  # noqa: BLE001
                pass

    def _origin_allowed(self) -> bool:
        origin = self.headers.get("Origin") or self.headers.get("Referer")
        if not origin:
            return True
        parsed = urllib.parse.urlsplit(origin)
        host = (parsed.hostname or "").lower()
        return host in config_module.LOOPBACK_HOSTS

    def _read_json_body(self) -> dict[str, Any]:
        length_header = self.headers.get("Content-Length") or "0"
        try:
            length = int(length_header)
        except ValueError:
            length = 0
        if length > MAX_BODY_BYTES:
            self._send_json(413, {"ok": False, "erro": "Corpo da requisição muito grande."})
            raise ConnectionAbortedError("body too large")
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise api_module.ApiError(400, "JSON inválido no corpo da requisição.") from None
        return data if isinstance(data, dict) else {}

    # ------------------------------------------------------------------ respostas
    def _serve_run_stream(self, run_id: str) -> None:
        import queue as _queue

        rt = self.server.runtime
        run = rt.store.get_run(run_id)
        if not run:
            self._send_json(404, {"ok": False, "erro": "Execução não encontrada."})
            return

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        for key, value in SECURITY_HEADERS.items():
            if key != "Cache-Control":
                self.send_header(key, value)
        self.end_headers()

        def write_event(payload: dict[str, Any]) -> None:
            data = json.dumps(payload, ensure_ascii=False, default=str)
            self.wfile.write(f"data: {data}\n\n".encode("utf-8"))
            self.wfile.flush()

        q = rt.subscribe_run(run_id)
        if q is None:
            write_event({"type": "done", "status": run.get("status", "ok")})
            return

        try:
            while True:
                try:
                    ev = q.get(timeout=15.0)
                except _queue.Empty:
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
                    continue
                if ev is None:
                    break
                write_event(ev)
                if ev.get("type") == "done":
                    break
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            rt.unsubscribe_run(run_id, q)

    def _send_json(self, status: int, payload: dict[str, Any], head_only: bool = False) -> None:
        raw = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        for key, value in SECURITY_HEADERS.items():
            self.send_header(key, value)
        self.end_headers()
        if not head_only:
            self.wfile.write(raw)

    def _serve_static(self, path: str, head_only: bool = False) -> None:
        static_root: Path = self.server.runtime.paths["static"]
        relative = path.lstrip("/")
        if not relative:
            relative = "index.html"

        candidate = (static_root / relative).resolve()
        root = static_root.resolve()

        # SPA: rotas desconhecidas caem no index
        if not candidate.exists() or (root not in candidate.parents and candidate != root):
            candidate = root / "index.html"
        if candidate.is_dir():
            candidate = candidate / "index.html"

        if not candidate.exists():
            self._send_json(404, {"ok": False, "erro": "Arquivo não encontrado."})
            return

        content_type = MIME_TYPES.get(candidate.suffix.lower(), "application/octet-stream")
        data = candidate.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        for key, value in SECURITY_HEADERS.items():
            self.send_header(key, value)
        self.end_headers()
        if not head_only:
            self.wfile.write(data)


class NexoServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], runtime: Runtime, verbose: bool = False) -> None:
        self.runtime = runtime
        self.verbose = verbose
        super().__init__(address, NexoHandler)


# ---------------------------------------------------------------------- entrada
def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="nexo",
        description="Nexo Local — agente de IA 100% offline",
    )
    parser.add_argument("--host", default=None, help="Host (padrão: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=None, help="Porta (padrão: 8765)")
    parser.add_argument("--demo", action="store_true", help="Força o modo demonstração (sem modelo)")
    parser.add_argument("--data-dir", default=None, help="Diretório de dados")
    parser.add_argument("--model", default=None, help="Nome do modelo local (ex.: qwen2.5:3b-instruct)")
    parser.add_argument("--base-url", default=None, help="URL do servidor de modelo local")
    parser.add_argument("--verbose", action="store_true", help="Log de cada requisição HTTP")
    parser.add_argument("--no-browser", action="store_true", help="Não abre o navegador")
    return parser.parse_args(argv)


def build_runtime(args: argparse.Namespace) -> Runtime:
    overrides: dict[str, Any] = {"app": {}, "llm": {}}
    if args.host:
        overrides["app"]["host"] = args.host
    if args.port:
        overrides["app"]["port"] = args.port
    if args.data_dir:
        overrides["app"]["data_dir"] = args.data_dir
    if args.model:
        overrides["llm"]["model"] = args.model
    if args.base_url:
        overrides["llm"]["base_url"] = args.base_url
    if args.demo:
        overrides["llm"]["backend"] = "demo"
    return Runtime(overrides)


def banner(url: str, runtime: Runtime) -> str:
    info = runtime.model_info()
    mode = "DEMONSTRAÇÃO (sem modelo)" if info.get("demo") else f"{info.get('backend')} / {info.get('model')}"
    stats = runtime.store.knowledge_stats()
    return (
        "\n"
        "  ┌──────────────────────────────────────────────────────────────┐\n"
        "  │  NEXO LOCAL — agente de IA 100% offline                      │\n"
        "  └──────────────────────────────────────────────────────────────┘\n"
        f"   Interface : {url}\n"
        f"   Modelo    : {mode}\n"
        f"   Base local: {stats['docs']} documento(s) · {stats['chunks']} trecho(s)\n"
        f"   Dados     : {runtime.paths['db']}\n"
        "   Nenhum dado sai desta máquina. Ctrl+C para encerrar.\n"
    )


def main(argv: list[str] | None = None) -> int:
    # Console do Windows pode estar em cp1252: evita quebrar ao imprimir acentos.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError, OSError):
            pass

    args = parse_args(argv)
    runtime = build_runtime(args)

    host = str(runtime.cfg["app"]["host"])
    if host not in ("127.0.0.1", "localhost"):
        print("ERRO: por segurança o servidor só aceita 127.0.0.1 ou localhost.", file=sys.stderr)
        return 2
    port = int(runtime.cfg["app"]["port"])

    try:
        server = NexoServer((host, port), runtime, verbose=args.verbose)
    except OSError as exc:
        print(f"ERRO: não consegui abrir {host}:{port} — {exc}", file=sys.stderr)
        print("Dica: use --port 8790 para escolher outra porta.", file=sys.stderr)
        return 1

    url = f"http://{host}:{port}"
    print(banner(url, runtime))
    if runtime.cfg["app"].get("open_browser") and not args.no_browser:
        try:
            webbrowser.open(url)
        except Exception:  # noqa: BLE001
            pass

    try:
        server.serve_forever(poll_interval=0.3)
    except KeyboardInterrupt:
        print("\nEncerrando…")
    finally:
        server.shutdown()
        server.server_close()
        runtime.join_threads(3.0)
        runtime.store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
