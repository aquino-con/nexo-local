"""Permite `python -m app` (sem subcomando inicia o servidor)."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
