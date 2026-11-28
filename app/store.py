"""Camada de persistência local (SQLite, biblioteca padrão).

Tudo fica em um único arquivo: <data_dir>/nexo.sqlite3
  * conversas e mensagens
  * execuções do agente (com o passo-a-passo auditável)
  * base de conhecimento (documentos + trechos)
  * anotações
  * log de auditoria

Uma única conexão compartilhada, protegida por RLock: suficiente para uso
local e evita problemas de "database is locked" entre threads do servidor.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id          TEXT PRIMARY KEY,
    title       TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id          TEXT PRIMARY KEY,
    conv_id     TEXT NOT NULL,
    role        TEXT NOT NULL,
    content     TEXT NOT NULL,
    meta        TEXT,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conv_id, created_at);

CREATE TABLE IF NOT EXISTS runs (
    id          TEXT PRIMARY KEY,
    conv_id     TEXT,
    question    TEXT NOT NULL,
    status      TEXT NOT NULL,
    answer      TEXT,
    steps       TEXT NOT NULL DEFAULT '[]',
    error       TEXT,
    model       TEXT,
    skill       TEXT,
    demo        INTEGER NOT NULL DEFAULT 0,
    elapsed_ms  INTEGER,
    created_at  TEXT NOT NULL,
    finished_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_runs_created ON runs(created_at DESC);

CREATE TABLE IF NOT EXISTS docs (
    id         TEXT PRIMARY KEY,
    title      TEXT NOT NULL,
    source     TEXT,
    created_at TEXT NOT NULL,
    chars      INTEGER NOT NULL DEFAULT 0,
    chunks     INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS chunks (
    id     TEXT PRIMARY KEY,
    doc_id TEXT NOT NULL,
    idx    INTEGER NOT NULL,
    text   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chunks_doc ON chunks(doc_id);

CREATE TABLE IF NOT EXISTS notes (
    id         TEXT PRIMARY KEY,
    title      TEXT NOT NULL,
    body       TEXT NOT NULL,
    tags       TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit (
    id     INTEGER PRIMARY KEY AUTOINCREMENT,
    ts     TEXT NOT NULL,
    action TEXT NOT NULL,
    detail TEXT
);
"""


class Store:
    def __init__(self, db_path: str | Path) -> None:
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(self.path), check_same_thread=False, timeout=15)
        self._db.row_factory = sqlite3.Row
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA synchronous=NORMAL")
            self._db.executescript(SCHEMA)
            self._db.commit()

    # ------------------------------------------------------------------ base
    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _rows(self, sql: str, args: Iterable[Any] = ()) -> list[dict[str, Any]]:
        with self._lock:
            cur = self._db.execute(sql, tuple(args))
            return [dict(row) for row in cur.fetchall()]

    def _one(self, sql: str, args: Iterable[Any] = ()) -> dict[str, Any] | None:
        rows = self._rows(sql, args)
        return rows[0] if rows else None

    def _exec(self, sql: str, args: Iterable[Any] = ()) -> None:
        with self._lock:
            self._db.execute(sql, tuple(args))
            self._db.commit()

    # --------------------------------------------------------- conversas
    def create_conversation(self, title: str = "Nova conversa") -> dict[str, Any]:
        conv_id = new_id("conv")
        ts = now_iso()
        self._exec(
            "INSERT INTO conversations (id, title, created_at, updated_at) VALUES (?,?,?,?)",
            (conv_id, title.strip() or "Nova conversa", ts, ts),
        )
        return {"id": conv_id, "title": title, "created_at": ts, "updated_at": ts}

    def list_conversations(self, limit: int = 50) -> list[dict[str, Any]]:
        return self._rows(
            """SELECT c.id, c.title, c.created_at, c.updated_at,
                      (SELECT COUNT(*) FROM messages m WHERE m.conv_id = c.id) AS messages
               FROM conversations c
               ORDER BY c.updated_at DESC LIMIT ?""",
            (limit,),
        )

    def get_conversation(self, conv_id: str) -> dict[str, Any] | None:
        return self._one("SELECT * FROM conversations WHERE id = ?", (conv_id,))

    def touch_conversation(self, conv_id: str, title: str | None = None) -> None:
        if title:
            self._exec(
                "UPDATE conversations SET updated_at = ?, title = ? WHERE id = ?",
                (now_iso(), title, conv_id),
            )
        else:
            self._exec(
                "UPDATE conversations SET updated_at = ? WHERE id = ?",
                (now_iso(), conv_id),
            )

    def delete_conversation(self, conv_id: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM messages WHERE conv_id = ?", (conv_id,))
            self._db.execute("DELETE FROM conversations WHERE id = ?", (conv_id,))
            self._db.commit()

    # --------------------------------------------------------- mensagens
    def add_message(
        self, conv_id: str, role: str, content: str, meta: dict | None = None
    ) -> dict[str, Any]:
        msg_id = new_id("msg")
        ts = now_iso()
        self._exec(
            "INSERT INTO messages (id, conv_id, role, content, meta, created_at) VALUES (?,?,?,?,?,?)",
            (msg_id, conv_id, role, content, json.dumps(meta or {}, ensure_ascii=False), ts),
        )
        self.touch_conversation(conv_id)
        return {"id": msg_id, "conv_id": conv_id, "role": role, "content": content, "created_at": ts}

    def list_messages(self, conv_id: str, limit: int = 200) -> list[dict[str, Any]]:
        rows = self._rows(
            "SELECT id, role, content, meta, created_at FROM messages WHERE conv_id = ? "
            "ORDER BY created_at ASC, rowid ASC LIMIT ?",
            (conv_id, limit),
        )
        for row in rows:
            try:
                row["meta"] = json.loads(row["meta"] or "{}")
            except json.JSONDecodeError:
                row["meta"] = {}
        return rows

    def recent_messages(self, conv_id: str, count: int = 8) -> list[dict[str, Any]]:
        rows = self._rows(
            "SELECT role, content FROM messages WHERE conv_id = ? "
            "ORDER BY created_at DESC, rowid DESC LIMIT ?",
            (conv_id, count),
        )
        return list(reversed(rows))

    # --------------------------------------------------------- execuções
    def create_run(
        self, conv_id: str | None, question: str, model: str, skill: str, demo: bool
    ) -> str:
        run_id = new_id("run")
        self._exec(
            """INSERT INTO runs (id, conv_id, question, status, steps, model, skill, demo, created_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (run_id, conv_id, question, "running", "[]", model, skill, 1 if demo else 0, now_iso()),
        )
        return run_id

    def append_step(self, run_id: str, step: dict[str, Any]) -> None:
        run = self.get_run(run_id)
        if not run:
            return
        steps = run["steps"]
        steps.append(step)
        self._exec(
            "UPDATE runs SET steps = ? WHERE id = ?",
            (json.dumps(steps, ensure_ascii=False), run_id),
        )

    def finish_run(
        self,
        run_id: str,
        status: str,
        answer: str = "",
        error: str = "",
        elapsed_ms: int = 0,
        steps: list[dict[str, Any]] | None = None,
    ) -> None:
        fields = ["status = ?", "answer = ?", "error = ?", "elapsed_ms = ?", "finished_at = ?"]
        args: list[Any] = [status, answer, error, elapsed_ms, now_iso()]
        if steps is not None:
            fields.append("steps = ?")
            args.append(json.dumps(steps, ensure_ascii=False))
        args.append(run_id)
        self._exec(f"UPDATE runs SET {', '.join(fields)} WHERE id = ?", args)

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        row = self._one("SELECT * FROM runs WHERE id = ?", (run_id,))
        if not row:
            return None
        try:
            row["steps"] = json.loads(row["steps"] or "[]")
        except json.JSONDecodeError:
            row["steps"] = []
        return row

    def list_runs(self, limit: int = 40) -> list[dict[str, Any]]:
        rows = self._rows(
            "SELECT id, conv_id, question, status, model, skill, demo, elapsed_ms, created_at, "
            "finished_at, answer, error FROM runs ORDER BY created_at DESC LIMIT ?",
            (limit,),
        )
        return rows

    def delete_run(self, run_id: str) -> None:
        self._exec("DELETE FROM runs WHERE id = ?", (run_id,))

    # --------------------------------------------------------- conhecimento
    def add_document(
        self, title: str, source: str, text: str, chunk_texts: list[str]
    ) -> dict[str, Any]:
        doc_id = new_id("doc")
        ts = now_iso()
        with self._lock:
            self._db.execute(
                "INSERT INTO docs (id, title, source, created_at, chars, chunks) VALUES (?,?,?,?,?,?)",
                (doc_id, title, source, ts, len(text), len(chunk_texts)),
            )
            self._db.executemany(
                "INSERT INTO chunks (id, doc_id, idx, text) VALUES (?,?,?,?)",
                [(new_id("chk"), doc_id, i, chunk) for i, chunk in enumerate(chunk_texts)],
            )
            self._db.commit()
        return {"id": doc_id, "title": title, "source": source, "chars": len(text),
                "chunks": len(chunk_texts), "created_at": ts}

    def list_documents(self) -> list[dict[str, Any]]:
        return self._rows(
            "SELECT id, title, source, created_at, chars, chunks FROM docs ORDER BY created_at DESC"
        )

    def delete_document(self, doc_id: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM chunks WHERE doc_id = ?", (doc_id,))
            self._db.execute("DELETE FROM docs WHERE id = ?", (doc_id,))
            self._db.commit()

    def all_chunks(self) -> list[dict[str, Any]]:
        return self._rows(
            """SELECT c.id, c.doc_id, c.idx, c.text, d.title AS doc_title, d.source
               FROM chunks c JOIN docs d ON d.id = c.doc_id ORDER BY d.created_at, c.idx"""
        )

    def knowledge_stats(self) -> dict[str, Any]:
        docs = self._one("SELECT COUNT(*) AS n FROM docs") or {"n": 0}
        chunks = self._one("SELECT COUNT(*) AS n FROM chunks") or {"n": 0}
        chars = self._one("SELECT COALESCE(SUM(chars), 0) AS n FROM docs") or {"n": 0}
        return {"docs": docs["n"], "chunks": chunks["n"], "chars": chars["n"]}

    # --------------------------------------------------------- anotações
    def add_note(self, title: str, body: str, tags: str = "") -> dict[str, Any]:
        note_id = new_id("note")
        ts = now_iso()
        self._exec(
            "INSERT INTO notes (id, title, body, tags, created_at) VALUES (?,?,?,?,?)",
            (note_id, title, body, tags, ts),
        )
        return {"id": note_id, "title": title, "body": body, "tags": tags, "created_at": ts}

    def list_notes(self, limit: int = 50) -> list[dict[str, Any]]:
        return self._rows(
            "SELECT * FROM notes ORDER BY created_at DESC LIMIT ?", (limit,)
        )

    # --------------------------------------------------------- auditoria
    def log(self, action: str, detail: Any = "") -> None:
        if not isinstance(detail, str):
            detail = json.dumps(detail, ensure_ascii=False, default=str)
        self._exec(
            "INSERT INTO audit (ts, action, detail) VALUES (?,?,?)", (now_iso(), action, detail)
        )

    def list_audit(self, limit: int = 100) -> list[dict[str, Any]]:
        return self._rows("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,))
