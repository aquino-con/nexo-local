"""CLI do Nexo Local.

    python -m app doctor            # diagnóstico do ambiente
    python -m app serve             # inicia a interface (padrão)
    python -m app ingest <arquivo>  # indexa arquivo(s) na base local
    python -m app selftest          # autoteste de offline em JSON
    python -m app backup <saida>    # exporta dados locais
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from . import config as config_module
from . import server as server_module
from .runtime import Runtime

OK = "[ok]"
FAIL = "[--]"


def cmd_doctor(rt: Runtime) -> int:
    report = rt.selftest()
    print("\nNexo Local — diagnóstico do ambiente\n" + "=" * 52)
    for item in report["checks"]:
        mark = OK if item["ok"] else FAIL
        print(f"{mark} {item['check']}")
        if item["detail"]:
            print(f"      {item['detail']}")
    print("=" * 52)
    print(f"{report['passed']}/{report['total']} verificações aprovadas")
    if not report["ok"]:
        print("\nAlgumas verificações falharam. Veja docs/INSTALACAO_OFFLINE.md.")
    return 0 if report["ok"] else 1


def cmd_selftest(rt: Runtime) -> int:
    print(json.dumps(rt.selftest(), ensure_ascii=False, indent=2))
    return 0


def _iter_files(target: Path) -> list[Path]:
    allowed = {".md", ".txt", ".csv", ".json", ".log", ".html", ".htm", ".yaml", ".yml", ".pdf"}
    if target.is_file():
        return [target] if target.suffix.lower() in allowed else []
    return [p for p in sorted(target.rglob("*")) if p.is_file() and p.suffix.lower() in allowed]


def _read_text(path: Path) -> str:
    if path.suffix.lower() == ".pdf":
        from .tools import read_pdf_text

        return read_pdf_text(path)
    raw = path.read_text(encoding="utf-8", errors="replace")
    if path.suffix.lower() in {".html", ".htm"}:
        import re

        raw = re.sub(r"<script.*?</script>|<style.*?</style>", " ", raw, flags=re.S | re.I)
        raw = re.sub(r"<[^>]+>", " ", raw)
    return raw


def cmd_ingest(rt: Runtime, target: str) -> int:
    base = Path(target)
    if not base.is_absolute():
        base = Path.cwd() / base
    if not base.exists():
        print(f"ERRO: caminho inexistente: {base}", file=sys.stderr)
        return 1

    files = _iter_files(base)
    if not files:
        print("Nenhum arquivo de texto suportado encontrado.", file=sys.stderr)
        return 1

    total_chunks = 0
    for path in files:
        text = _read_text(path)
        if not text.strip():
            continue
        doc = rt.retriever.ingest_text(title=path.stem, text=text, source=str(path))
        total_chunks += doc["chunks"]
        print(f"{OK} {path.name}: {doc['chars']} caracteres → {doc['chunks']} trecho(s)")

    rt.store.log("cli.ingest", {"arquivos": len(files), "trechos": total_chunks})
    print(f"\nBase atual: {rt.store.knowledge_stats()}")
    return 0


def cmd_backup(rt: Runtime, output: str) -> int:
    out = Path(output)
    if not out.is_absolute():
        out = config_module.ROOT / out
    payload = {
        "app": config_module.APP_NAME,
        "version": config_module.VERSION,
        **rt.store.export_backup(rt.cfg),
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{OK} Backup completo gravado em {out}")
    return 0


def cmd_restore(rt: Runtime, input_file: str) -> int:
    src = Path(input_file)
    if not src.is_absolute():
        src = Path.cwd() / src
    if not src.exists():
        print(f"ERRO: arquivo de backup inexistente: {src}", file=sys.stderr)
        return 1
    data = json.loads(src.read_text(encoding="utf-8"))
    counts = rt.store.import_backup(data)
    rt.retriever.invalidate()
    print(f"{OK} Backup restaurado: {counts}")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)

    # `python -m app --port 8790` (flags sem subcomando) vai direto para o servidor.
    if argv and argv[0].startswith("-"):
        return server_module.main(argv)

    parser = argparse.ArgumentParser(
        prog="python -m app",
        description="Nexo Local — agente de IA 100% offline (sem internet, sem chave de API)",
    )
    sub = parser.add_subparsers(dest="comando")

    doctor = sub.add_parser("doctor", help="Diagnóstico do ambiente")
    doctor.add_argument("--data-dir", default=None)

    sub.add_parser("selftest", help="Autoteste em JSON")

    ingest = sub.add_parser("ingest", help="Indexa arquivo ou pasta na base local")
    ingest.add_argument("caminho", help="Arquivo ou pasta")
    ingest.add_argument("--data-dir", default=None)

    backup = sub.add_parser("backup", help="Exporta dados locais em JSON")
    backup.add_argument("saida", help="Arquivo de saída")

    restore = sub.add_parser("restore", help="Restaura dados locais de um backup JSON")
    restore.add_argument("entrada", help="Arquivo de backup JSON")

    eval_cmd = sub.add_parser("eval", help="Roda suíte de avaliação automatizada do agente")
    eval_cmd.add_argument("--demo", action="store_true", help="Força modo demonstração")
    eval_cmd.add_argument("--json", action="store_true", help="Imprime saída em JSON")

    serve = sub.add_parser("serve", help="Inicia a interface web local")
    serve.add_argument("--port", type=int, default=None)
    serve.add_argument("--host", default=None)
    serve.add_argument("--demo", action="store_true")
    serve.add_argument("--no-browser", action="store_true")
    serve.add_argument("--verbose", action="store_true")

    args, _unknown = parser.parse_known_args(argv)

    # Sem subcomando: repassa as flags direto para o servidor.
    if not args.comando:
        return server_module.main(argv)

    if args.comando == "serve":
        return server_module.main([a for a in argv if a != "serve"])

    if args.comando in ("doctor", "selftest", "ingest"):
        overrides: dict[str, Any] = {}
        if getattr(args, "data_dir", None):
            overrides = {"app": {"data_dir": args.data_dir}}
        rt = Runtime(overrides)
        try:
            if args.comando == "doctor":
                return cmd_doctor(rt)
            if args.comando == "selftest":
                return cmd_selftest(rt)
            return cmd_ingest(rt, args.caminho)
        finally:
            rt.store.close()

    if args.comando == "backup":
        rt = Runtime()
        try:
            return cmd_backup(rt, args.saida)
        finally:
            rt.store.close()

    if args.comando == "restore":
        rt = Runtime()
        try:
            return cmd_restore(rt, args.entrada)
        finally:
            rt.store.close()

    if args.comando == "eval":
        from .eval import run_eval

        report = run_eval(use_demo=bool(args.demo))
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            print(f"\nNexo Local — Avaliação ({report['model']})\n" + "=" * 52)
            for item in report["cases"]:
                mark = OK if item["ok"] else FAIL
                print(f"{mark} {item['id']} ({item['elapsed_ms']}ms) tools={item['tools_used']}")
            print("=" * 52)
            print(f"{report['passed']}/{report['total']} casos aprovados · média {report['avg_ms']}ms")
        return 0 if report["ok"] else 1

    parser.print_help()
    return 2
