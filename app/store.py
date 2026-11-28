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

import hashlib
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

CREATE TABLE IF NOT EXISTS run_steps (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id     TEXT NOT NULL,
    seq        INTEGER NOT NULL,
    payload    TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_run_steps_run ON run_steps(run_id, seq);

CREATE TABLE IF NOT EXISTS docs (
    id           TEXT PRIMARY KEY,
    title        TEXT NOT NULL,
    source       TEXT,
    content_hash TEXT,
    created_at   TEXT NOT NULL,
    chars        INTEGER NOT NULL DEFAULT 0,
    chunks       INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS chunks (
    id     TEXT PRIMARY KEY,
    doc_id TEXT NOT NULL,
    idx    INTEGER NOT NULL,
    text   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chunks_doc ON chunks(doc_id);

CREATE TABLE IF NOT EXISTS chunk_embeddings (
    chunk_id TEXT PRIMARY KEY,
    model    TEXT NOT NULL,
    vec      BLOB NOT NULL
);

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
        self.has_fts5 = False
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA synchronous=NORMAL")
            self._db.executescript(SCHEMA)
            cols = {r[1] for r in self._db.execute("PRAGMA table_info(docs)").fetchall()}
            if "content_hash" not in cols:
                self._db.execute("ALTER TABLE docs ADD COLUMN content_hash TEXT")
            self._db.execute("CREATE INDEX IF NOT EXISTS idx_docs_hash ON docs(content_hash)")
            try:
                self._db.execute(
                    "CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5("
                    "chunk_id UNINDEXED, doc_id UNINDEXED, doc_title, text, "
                    "tokenize='unicode61 remove_diacritics 2')"
                )
                self.has_fts5 = True
            except sqlite3.OperationalError:
                self.has_fts5 = False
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
        seq = int(step.get("n") or 0)
        self._exec(
            "INSERT INTO run_steps (run_id, seq, payload, created_at) VALUES (?,?,?,?)",
            (run_id, seq, json.dumps(step, ensure_ascii=False), now_iso()),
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
        step_rows = self._rows(
            "SELECT payload FROM run_steps WHERE run_id = ? ORDER BY seq ASC, id ASC",
            (run_id,),
        )
        if step_rows:
            parsed: list[dict[str, Any]] = []
            for sr in step_rows:
                try:
                    parsed.append(json.loads(sr["payload"]))
                except json.JSONDecodeError:
                    continue
            row["steps"] = parsed
        else:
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

    def set_run_status(self, run_id: str, status: str) -> None:
        self._exec("UPDATE runs SET status = ? WHERE id = ?", (status, run_id))

    def delete_run(self, run_id: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM run_steps WHERE run_id = ?", (run_id,))
            self._db.execute("DELETE FROM runs WHERE id = ?", (run_id,))
            self._db.commit()

    # --------------------------------------------------------- conhecimento
    def add_document(
        self, title: str, source: str, text: str, chunk_texts: list[str]
    ) -> dict[str, Any]:
        content_hash = hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()
        existing = self._one(
            "SELECT id, title, source, created_at, chars, chunks FROM docs WHERE content_hash = ?",
            (content_hash,),
        )
        if existing:
            return {**existing, "deduplicado": True}

        doc_id = new_id("doc")
        ts = now_iso()
        chunk_rows = [(new_id("chk"), doc_id, i, chunk) for i, chunk in enumerate(chunk_texts)]
        with self._lock:
            self._db.execute(
                "INSERT INTO docs (id, title, source, content_hash, created_at, chars, chunks) VALUES (?,?,?,?,?,?,?)",
                (doc_id, title, source, content_hash, ts, len(text), len(chunk_texts)),
            )
            self._db.executemany(
                "INSERT INTO chunks (id, doc_id, idx, text) VALUES (?,?,?,?)",
                chunk_rows,
            )
            if self.has_fts5:
                self._db.executemany(
                    "INSERT INTO chunks_fts (chunk_id, doc_id, doc_title, text) VALUES (?,?,?,?)",
                    [(cid, doc_id, title, chunk) for cid, _, _, chunk in chunk_rows],
                )
            self._db.commit()
        return {"id": doc_id, "title": title, "source": source, "chars": len(text),
                "chunks": len(chunk_texts), "created_at": ts, "deduplicado": False,
                "chunk_ids": [c[0] for c in chunk_rows]}

    def list_documents(self) -> list[dict[str, Any]]:
        return self._rows(
            "SELECT id, title, source, created_at, chars, chunks FROM docs ORDER BY created_at DESC"
        )

    def delete_document(self, doc_id: str) -> None:
        with self._lock:
            self._db.execute(
                "DELETE FROM chunk_embeddings WHERE chunk_id IN (SELECT id FROM chunks WHERE doc_id = ?)",
                (doc_id,),
            )
            if self.has_fts5:
                self._db.execute("DELETE FROM chunks_fts WHERE doc_id = ?", (doc_id,))
            self._db.execute("DELETE FROM chunks WHERE doc_id = ?", (doc_id,))
            self._db.execute("DELETE FROM docs WHERE id = ?", (doc_id,))
            self._db.commit()

    def all_chunks(self) -> list[dict[str, Any]]:
        return self._rows(
            """SELECT c.id, c.doc_id, c.idx, c.text, d.title AS doc_title, d.source
               FROM chunks c JOIN docs d ON d.id = c.doc_id ORDER BY d.created_at, c.idx"""
        )

    def fts_search(self, terms: list[str], top_k: int = 8) -> list[dict[str, Any]]:
        if not self.has_fts5 or not terms:
            return []
        # OR query with safe quoted tokens
        fts_query = " OR ".join(f'"{t}"' for t in terms[:12] if t)
        if not fts_query:
            return []
        try:
            return self._rows(
                """SELECT c.id, c.doc_id, c.idx, c.text, d.title AS doc_title, d.source,
                          (-bm25(chunks_fts, 2.0, 1.0)) AS score
                   FROM chunks_fts
                   JOIN chunks c ON c.id = chunks_fts.chunk_id
                   JOIN docs d ON d.id = c.doc_id
                   WHERE chunks_fts MATCH ?
                   ORDER BY bm25(chunks_fts, 2.0, 1.0) ASC
                   LIMIT ?""",
                (fts_query, top_k),
            )
        except sqlite3.OperationalError:
            return []

    def save_chunk_embeddings(self, model: str, items: list[tuple[str, bytes]]) -> None:
        if not items:
            return
        with self._lock:
            self._db.executemany(
                "INSERT OR REPLACE INTO chunk_embeddings (chunk_id, model, vec) VALUES (?,?,?)",
                [(cid, model, blob) for cid, blob in items],
            )
            self._db.commit()

    def load_chunk_embeddings(self, model: str) -> list[dict[str, Any]]:
        return self._rows(
            """SELECT e.chunk_id, e.vec, c.doc_id, c.idx, c.text, d.title AS doc_title, d.source
               FROM chunk_embeddings e
               JOIN chunks c ON c.id = e.chunk_id
               JOIN docs d ON d.id = c.doc_id
               WHERE e.model = ?""",
            (model,),
        )

    def data_version(self) -> int:
        row = self._one("PRAGMA data_version")
        return int(list(row.values())[0]) if row else 0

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

    def search_notes(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        like = f"%{query.strip()}%"
        return self._rows(
            "SELECT * FROM notes WHERE title LIKE ? OR body LIKE ? OR tags LIKE ? "
            "ORDER BY created_at DESC LIMIT ?",
            (like, like, like, limit),
        )

    def delete_note(self, note_id: str) -> bool:
        with self._lock:
            cur = self._db.execute("DELETE FROM notes WHERE id = ?", (note_id,))
            self._db.commit()
            return cur.rowcount > 0

    # --------------------------------------------------------- auditoria
    def log(self, action: str, detail: Any = "") -> None:
        if not isinstance(detail, str):
            detail = json.dumps(detail, ensure_ascii=False, default=str)
        self._exec(
            "INSERT INTO audit (ts, action, detail) VALUES (?,?,?)", (now_iso(), action, detail)
        )

    def list_audit(self, limit: int = 100) -> list[dict[str, Any]]:
        return self._rows("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,))

    # --------------------------------------------------------- backup / restore
    def export_backup(self, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
        convs = self._rows("SELECT id, title, created_at, updated_at FROM conversations ORDER BY created_at")
        messages = self._rows(
            "SELECT id, conv_id, role, content, meta, created_at FROM messages ORDER BY created_at, rowid"
        )
        docs = self._rows(
            "SELECT id, title, source, content_hash, created_at, chars, chunks FROM docs ORDER BY created_at"
        )
        chunks = self._rows("SELECT id, doc_id, idx, text FROM chunks ORDER BY doc_id, idx")
        notes = self._rows("SELECT id, title, body, tags, created_at FROM notes ORDER BY created_at")
        return {
            "exported_at": now_iso(),
            "config": cfg or {},
            "conversations": convs,
            "messages": messages,
            "documents": docs,
            "chunks": chunks,
            "notes": notes,
        }

    def import_backup(self, payload: dict[str, Any]) -> dict[str, int]:
        if not isinstance(payload, dict):
            raise ValueError("Backup inválido: esperado objeto JSON.")
        convs = payload.get("conversations") or payload.get("conversas") or []
        messages = payload.get("messages") or payload.get("mensagens") or []
        docs = payload.get("documents") or payload.get("documentos") or []
        chunks = payload.get("chunks") or []
        notes = payload.get("notes") or payload.get("anotacoes") or []

        counts = {"conversations": 0, "messages": 0, "documents": 0, "chunks": 0, "notes": 0}
        with self._lock:
            for c in convs:
                cur = self._db.execute(
                    "INSERT OR IGNORE INTO conversations (id, title, created_at, updated_at) VALUES (?,?,?,?)",
                    (c["id"], c.get("title", "Conversa"), c.get("created_at", now_iso()), c.get("updated_at", now_iso())),
                )
                counts["conversations"] += cur.rowcount
            for m in messages:
                meta = m.get("meta")
                if not isinstance(meta, str):
                    meta = json.dumps(meta or {}, ensure_ascii=False)
                cur = self._db.execute(
                    "INSERT OR IGNORE INTO messages (id, conv_id, role, content, meta, created_at) VALUES (?,?,?,?,?,?)",
                    (m["id"], m["conv_id"], m["role"], m["content"], meta, m.get("created_at", now_iso())),
                )
                counts["messages"] += cur.rowcount
            for d in docs:
                cur = self._db.execute(
                    "INSERT OR IGNORE INTO docs (id, title, source, content_hash, created_at, chars, chunks) VALUES (?,?,?,?,?,?,?)",
                    (
                        d["id"],
                        d.get("title", "Documento"),
                        d.get("source", ""),
                        d.get("content_hash"),
                        d.get("created_at", now_iso()),
                        int(d.get("chars", 0)),
                        int(d.get("chunks", 0)),
                    ),
                )
                counts["documents"] += cur.rowcount
            for ch in chunks:
                cur = self._db.execute(
                    "INSERT OR IGNORE INTO chunks (id, doc_id, idx, text) VALUES (?,?,?,?)",
                    (ch["id"], ch["doc_id"], int(ch.get("idx", 0)), ch["text"]),
                )
                counts["chunks"] += cur.rowcount
            for n in notes:
                cur = self._db.execute(
                    "INSERT OR IGNORE INTO notes (id, title, body, tags, created_at) VALUES (?,?,?,?,?)",
                    (n["id"], n.get("title", "Anotação"), n["body"], n.get("tags", ""), n.get("created_at", now_iso())),
                )
                counts["notes"] += cur.rowcount
            self._db.commit()
        return counts
