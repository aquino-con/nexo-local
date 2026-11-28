#!/usr/bin/env bash
# Nexo Local — atalho para Linux/macOS
# Uso: ./run.sh [--demo] [--port 8790] [doctor]

set -e
cd "$(dirname "$0")"

PY=""
for candidate in python3 python; do
  if command -v "$candidate" >/dev/null 2>&1; then
    version="$("$candidate" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null || echo 0.0)"
    if [ "$version" \> "3.9" ] || [ "$version" = "3.10" ]; then
      PY="$candidate"
      break
    fi
  fi
done

if [ -z "$PY" ]; then
  echo "Python 3.10+ nao encontrado. Instale python3 e tente novamente." >&2
  exit 1
fi

export PYTHONIOENCODING=utf-8
exec "$PY" -m app "$@"
