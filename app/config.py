"""Configuração do Nexo Local.

Regras do projeto:
  * Nenhuma dependência externa (stdlib apenas).
  * Nenhuma chamada para fora do loopback. Toda URL de modelo é validada.
"""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

APP_NAME = "Nexo Local"
VERSION = "0.1.0"

# Raiz do projeto: .../nexo_local
ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.json"

# Hosts aceitos para o modelo local. Nada além disso é permitido.
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}

DEFAULTS: dict[str, Any] = {
    "app": {
        "host": "127.0.0.1",
        "port": 8765,
        "data_dir": "data",
        "inbox_dir": "inbox",
        "open_browser": False,
    },
    "llm": {
        # auto | ollama | openai-compat | demo
        "backend": "auto",
        "base_url": "http://127.0.0.1:11434",
        "model": "qwen2.5:3b-instruct",
        "temperature": 0.3,
        "max_tokens": 900,
        "timeout_s": 180,
        "num_ctx": 4096,
        "native_tools": True,
    },
    "agent": {
        "max_steps": 8,
        "max_seconds": 240,
        "history_messages": 8,
        "context_chars": 4000,
        "allow_write_tools": True,
        "require_ui_approval": True,
    },
    "rag": {
        "top_k": 4,
        "chunk_chars": 900,
        "overlap": 120,
        "min_score": 0.05,
        "embeddings": {
            "enabled": False,
            "model": "nomic-embed-text",
        },
    },
    "security": {
        "loopback_only": True,
        "bind_local_only": True,
    },
}


def deep_merge(base: dict, override: dict) -> dict:
    """Mescla override sobre base, sem mutar os originais."""
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def assert_loopback(url: str) -> str:
    """Garante que a URL aponta para a própria máquina."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"Esquema não suportado: {parsed.scheme!r}")
    host = (parsed.hostname or "").lower()
    if host not in LOOPBACK_HOSTS:
        raise ValueError(
            f"Modo 100% offline: apenas 127.0.0.1/localhost são permitidos. Recebido: {host!r}"
        )
    return url


def load(overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    """Carrega defaults + config.json + variáveis de ambiente + overrides."""
    cfg = copy.deepcopy(DEFAULTS)

    if CONFIG_PATH.exists():
        try:
            user_cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(user_cfg, dict):
                cfg = deep_merge(cfg, user_cfg)
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            # Configuração inválida não deve derrubar o app.
            pass

    # Variáveis de ambiente (úteis para testes e para rodar sem editar arquivo).
    env_map = {
        "NEXO_PORT": ("app", "port", int),
        "NEXO_HOST": ("app", "host", str),
        "NEXO_BACKEND": ("llm", "backend", str),
        "NEXO_MODEL": ("llm", "model", str),
        "NEXO_BASE_URL": ("llm", "base_url", str),
        "NEXO_DATA_DIR": ("app", "data_dir", str),
    }
    for env_key, (section, key, cast) in env_map.items():
        raw = os.environ.get(env_key)
        if raw is None or raw == "":
            continue
        try:
            cfg[section][key] = cast(raw)
        except (TypeError, ValueError):
            pass

    if os.environ.get("NEXO_DEMO") in ("1", "true", "yes"):
        cfg["llm"]["backend"] = "demo"

    if overrides:
        cfg = deep_merge(cfg, overrides)

    assert_loopback(str(cfg["llm"]["base_url"]))
    return cfg


def save(cfg: dict[str, Any]) -> None:
    """Persiste a configuração mesclada (sem segredos — não há nenhum)."""
    CONFIG_PATH.write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def paths(cfg: dict[str, Any]) -> dict[str, Path]:
    """Resolve e cria os diretórios de trabalho."""
    data_dir = Path(cfg["app"]["data_dir"])
    if not data_dir.is_absolute():
        data_dir = ROOT / data_dir
    inbox_dir = Path(cfg["app"]["inbox_dir"])
    if not inbox_dir.is_absolute():
        inbox_dir = ROOT / inbox_dir

    resolved = {
        "root": ROOT,
        "data": data_dir,
        "inbox": inbox_dir,
        "notes": data_dir / "notes",
        "logs": data_dir / "logs",
        "db": data_dir / "nexo.sqlite3",
        "skills": ROOT / "skills",
        "static": ROOT / "app" / "static",
    }
    for key in ("data", "inbox", "notes", "logs"):
        resolved[key].mkdir(parents=True, exist_ok=True)
    return resolved


def public_config(cfg: dict[str, Any]) -> dict[str, Any]:
    """Config exposta na UI (nada sensível — não existe segredo no projeto)."""
    return copy.deepcopy(cfg)
