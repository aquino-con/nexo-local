"""Recuperação de conhecimento 100% local (BM25, sem embeddings, sem rede).

Por que BM25 e não vetores?
  * Zero dependências: nada de numpy/torch/modelo de embedding.
  * Roda em qualquer máquina, inclusive offline em campo.
  * Para bases pequenas/médias (manuais, procedimentos, tabelas de preço),
    busca lexical com BM25 tem precisão surpreendentemente boa.
  * Se quiser semântica depois, o ponto de extensão é `search()`.

Cada documento é quebrado em trechos (~900 caracteres) com sobreposição.
"""

from __future__ import annotations

import json
import math
import re
import unicodedata
import urllib.error
import urllib.request
from array import array
from typing import Any

from . import config as config_module

STOPWORDS = {
    "a", "o", "as", "os", "um", "uma", "uns", "umas", "de", "da", "do", "das", "dos",
    "em", "no", "na", "nos", "nas", "por", "para", "pra", "com", "sem", "sob", "sobre",
    "e", "ou", "mas", "que", "se", "ao", "aos", "à", "às", "como", "mais", "menos",
    "muito", "pouco", "ja", "nao", "sim", "ser", "estar", "ter", "foi", "era", "sao",
    "the", "of", "and", "to", "in", "is", "it", "for", "on", "with", "as", "at", "by",
}

TOKEN_RE = re.compile(r"[a-z0-9]{2,}")
_HEADING_RE = re.compile(r"^(#{1,4})\s+(.+)$")
_TABLE_SEP_RE = re.compile(r"^\s*\|?[\s:\-]+\|[\s:\-\|]+\s*$")


def normalize(text: str) -> str:
    """Minúsculas e sem acentos, para casar 'mineração' com 'mineracao'."""
    decomposed = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower()


def tokenize(text: str) -> list[str]:
    return [t for t in TOKEN_RE.findall(normalize(text)) if t not in STOPWORDS]


def _word_tail(text: str, overlap: int) -> str:
    """Retorna os últimos `overlap` caracteres sem cortar palavras ao meio."""
    if overlap <= 0 or len(text) <= overlap:
        return text if overlap > 0 else ""
    start = len(text) - overlap
    space = text.find(" ", start)
    if space != -1 and space < len(text) - 1:
        return text[space + 1 :].strip()
    return text[start:].strip()


def _split_table_para(para: str, chunk_chars: int) -> list[str]:
    """Divide tabela Markdown mantendo as 2 linhas de cabeçalho em cada trecho."""
    lines = [ln for ln in para.splitlines() if ln.strip()]
    if len(lines) < 3 or not _TABLE_SEP_RE.match(lines[1]):
        return []
    header = lines[0] + "\n" + lines[1]
    out: list[str] = []
    cur = header
    for row in lines[2:]:
        if len(cur) + len(row) + 1 <= chunk_chars:
            cur = cur + "\n" + row
        else:
            if cur != header:
                out.append(cur)
            cur = header + "\n" + row
    if cur:
        out.append(cur)
    return out


def split_chunks(text: str, chunk_chars: int = 900, overlap: int = 120) -> list[str]:
    """Divide por parágrafos/seções Markdown e tabelas, com sobreposição em limite de palavra."""
    text = (text or "").replace("\r\n", "\n").strip()
    if not text:
        return []

    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks: list[str] = []
    buffer = ""
    current_heading = ""

    def flush() -> None:
        nonlocal buffer
        if buffer:
            chunks.append(buffer)
            buffer = ""

    for para in paragraphs:
        first_line = para.splitlines()[0].strip()
        if _HEADING_RE.match(first_line) and len(para.splitlines()) == 1:
            current_heading = first_line

        if len(para) > chunk_chars:
            table_parts = _split_table_para(para, chunk_chars)
            if table_parts:
                flush()
                for part in table_parts:
                    if current_heading and current_heading not in part:
                        part = f"{current_heading}\n{part}"
                    chunks.append(part[:chunk_chars] if len(part) > chunk_chars else part)
                continue

            # parágrafo gigante: quebra por frase
            sentences = re.split(r"(?<=[.!?;])\s+", para)
            for sentence in sentences:
                if len(buffer) + len(sentence) + 1 <= chunk_chars:
                    buffer = f"{buffer} {sentence}".strip()
                else:
                    flush()
                    if current_heading and current_heading not in sentence and len(current_heading) + len(sentence) + 2 <= chunk_chars:
                        buffer = f"{current_heading}\n{sentence}"
                    else:
                        buffer = sentence
        elif len(buffer) + len(para) + 2 <= chunk_chars:
            buffer = f"{buffer}\n\n{para}".strip()
        else:
            flush()
            if current_heading and current_heading not in para and len(current_heading) + len(para) + 2 <= chunk_chars:
                buffer = f"{current_heading}\n\n{para}"
            else:
                buffer = para

    flush()

    if not chunks:
        return []

    # Sobreposição em fronteira de palavra.
    if overlap > 0 and len(chunks) > 1:
        merged = [chunks[0]]
        for i in range(1, len(chunks)):
            tail = _word_tail(chunks[i - 1], overlap)
            combined = (tail + " " + chunks[i]).strip() if tail and not chunks[i].startswith(tail) else chunks[i]
            merged.append(combined)
        chunks = merged

    return chunks


# ---------------------------------------------------------------- embeddings locais
def _pack_vec(vec: list[float]) -> bytes:
    return array("f", vec).tobytes()


def _unpack_vec(blob: bytes) -> list[float]:
    arr = array("f")
    arr.frombytes(blob)
    return list(arr)


def _cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def local_embed(texts: list[str], cfg: dict[str, Any]) -> list[list[float]]:
    """Gera embeddings 100% locais via Ollama (/api/embed) ou llama.cpp (/embedding)."""
    emb_cfg = cfg.get("rag", {}).get("embeddings") or {}
    if not emb_cfg.get("enabled") or not texts:
        return []
    base_url = str(cfg["llm"]["base_url"]).rstrip("/")
    config_module.assert_loopback(base_url)
    model = str(emb_cfg.get("model") or "nomic-embed-text")

    # Tenta Ollama /api/embed (suporta batch)
    url = f"{base_url}/api/embed"
    req = urllib.request.Request(
        url,
        data=json.dumps({"model": model, "input": texts}, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15.0) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        vecs = data.get("embeddings")
        if isinstance(vecs, list) and len(vecs) == len(texts):
            return [[float(x) for x in v] for v in vecs]
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError, ValueError):
        pass
    return []


class Retriever:
    """Índice híbrido local (SQLite FTS5 / BM25 + embeddings locais opcionais)."""

    K1 = 1.5
    B = 0.75

    def __init__(self, store, cfg: dict[str, Any]) -> None:
        self.store = store
        self.cfg = cfg
        self._signature: tuple[int, int, int] | None = None
        self._chunks: list[dict[str, Any]] = []
        self._tokens: list[list[str]] = []
        self._df: dict[str, int] = {}
        self._avg_len = 0.0

    # ---------------------------------------------------------------- índice
    def _ensure_index(self) -> None:
        stats = self.store.knowledge_stats()
        signature = (stats["docs"], stats["chunks"], self.store.data_version())
        if signature == self._signature and self._chunks:
            return

        self._chunks = self.store.all_chunks()
        self._tokens = [tokenize(c["text"]) + tokenize(c["doc_title"]) * 2 for c in self._chunks]

        df: dict[str, int] = {}
        for tokens in self._tokens:
            for term in set(tokens):
                df[term] = df.get(term, 0) + 1
        self._df = df
        total = sum(len(t) for t in self._tokens)
        self._avg_len = (total / len(self._tokens)) if self._tokens else 0.0
        self._signature = signature

    def invalidate(self) -> None:
        self._signature = None

    # ---------------------------------------------------------------- busca
    def _lexical_search(self, terms: list[str], top_k: int) -> list[dict[str, Any]]:
        if getattr(self.store, "has_fts5", False):
            fts_hits = self.store.fts_search(terms, top_k=top_k)
            if fts_hits:
                return [
                    {
                        "chunk_id": r["id"],
                        "doc_id": r["doc_id"],
                        "doc_title": r["doc_title"],
                        "source": r.get("source") or "",
                        "idx": r["idx"],
                        "score": max(0.01, round(float(r["score"]), 4)),
                        "text": r["text"],
                        "snippet": make_snippet(r["text"], terms),
                    }
                    for r in fts_hits
                ]

        self._ensure_index()
        if not self._chunks:
            return []

        n_docs = len(self._chunks)
        scores: list[float] = []
        idf_cache: dict[str, float] = {}

        for tokens in self._tokens:
            length = len(tokens) or 1
            counts: dict[str, int] = {}
            for token in tokens:
                counts[token] = counts.get(token, 0) + 1

            score = 0.0
            for term in terms:
                freq = counts.get(term, 0)
                if not freq:
                    continue
                if term not in idf_cache:
                    df = self._df.get(term, 0)
                    idf_cache[term] = math.log(1 + (n_docs - df + 0.5) / (df + 0.5))
                denom = freq + self.K1 * (1 - self.B + self.B * (length / (self._avg_len or 1)))
                score += idf_cache[term] * (freq * (self.K1 + 1)) / (denom or 1)
            scores.append(score)

        best = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)[:top_k]
        min_score = float(self.cfg["rag"].get("min_score", 0.0))
        results: list[dict[str, Any]] = []

        for i in best:
            if scores[i] <= min_score:
                continue
            chunk = self._chunks[i]
            results.append(
                {
                    "chunk_id": chunk["id"],
                    "doc_id": chunk["doc_id"],
                    "doc_title": chunk["doc_title"],
                    "source": chunk.get("source") or "",
                    "idx": chunk["idx"],
                    "score": round(scores[i], 4),
                    "text": chunk["text"],
                    "snippet": make_snippet(chunk["text"], terms),
                }
            )
        return results

    def search(self, query: str, top_k: int | None = None) -> list[dict[str, Any]]:
        top_k = int(top_k or self.cfg["rag"]["top_k"])
        terms = tokenize(query)
        if not terms:
            return []

        lex_results = self._lexical_search(terms, top_k=max(top_k * 2, top_k))
        emb_cfg = self.cfg.get("rag", {}).get("embeddings") or {}
        if not emb_cfg.get("enabled"):
            return lex_results[:top_k]

        model = str(emb_cfg.get("model") or "nomic-embed-text")
        q_vecs = local_embed([query], self.cfg)
        stored = self.store.load_chunk_embeddings(model) if q_vecs else []
        if not q_vecs or not stored:
            return lex_results[:top_k]

        q_vec = q_vecs[0]
        vec_scored = []
        for row in stored:
            sim = _cosine(q_vec, _unpack_vec(row["vec"]))
            if sim > 0.15:
                vec_scored.append((sim, row))
        vec_scored.sort(key=lambda x: x[0], reverse=True)
        vec_top = [r for _, r in vec_scored[: max(top_k * 2, top_k)]]

        # Reciprocal Rank Fusion (RRF)
        rrf_scores: dict[str, float] = {}
        by_id: dict[str, dict[str, Any]] = {}
        for rank, item in enumerate(lex_results, start=1):
            cid = item["chunk_id"]
            rrf_scores[cid] = rrf_scores.get(cid, 0.0) + 1.0 / (60 + rank)
            by_id[cid] = item
        for rank, row in enumerate(vec_top, start=1):
            cid = row["chunk_id"]
            rrf_scores[cid] = rrf_scores.get(cid, 0.0) + 1.0 / (60 + rank)
            if cid not in by_id:
                by_id[cid] = {
                    "chunk_id": cid,
                    "doc_id": row["doc_id"],
                    "doc_title": row["doc_title"],
                    "source": row.get("source") or "",
                    "idx": row["idx"],
                    "score": 0.0,
                    "text": row["text"],
                    "snippet": make_snippet(row["text"], terms),
                }

        ranked = sorted(rrf_scores.items(), key=lambda kv: kv[1], reverse=True)[:top_k]
        fused: list[dict[str, Any]] = []
        for cid, rrf in ranked:
            item = dict(by_id[cid])
            item["score"] = round(rrf, 4)
            fused.append(item)
        return fused

    # ---------------------------------------------------------------- ingestão
    def ingest_text(
        self, title: str, text: str, source: str = "colado na interface"
    ) -> dict[str, Any]:
        chunk_chars = int(self.cfg["rag"]["chunk_chars"])
        overlap = int(self.cfg["rag"]["overlap"])
        pieces = split_chunks(text, chunk_chars, overlap)
        if not pieces:
            raise ValueError("Documento vazio: nada para indexar.")
        doc = self.store.add_document(title.strip()[:120] or "Documento", source, text, pieces)
        if not doc.get("deduplicado") and (self.cfg.get("rag", {}).get("embeddings") or {}).get("enabled"):
            vecs = local_embed(pieces, self.cfg)
            chunk_ids = doc.get("chunk_ids") or []
            if vecs and len(vecs) == len(chunk_ids):
                model = str(self.cfg["rag"]["embeddings"].get("model") or "nomic-embed-text")
                self.store.save_chunk_embeddings(model, [(cid, _pack_vec(v)) for cid, v in zip(chunk_ids, vecs)])
        self.invalidate()
        return doc


def make_snippet(text: str, terms: list[str], width: int = 240) -> str:
    """Recorta o trecho em volta do primeiro termo encontrado."""
    flat = " ".join(text.split())
    norm = normalize(flat)
    best_pos = -1
    for term in terms:
        pos = norm.find(term)
        if pos != -1 and (best_pos == -1 or pos < best_pos):
            best_pos = pos
    if best_pos == -1:
        return flat[:width] + ("…" if len(flat) > width else "")
    start = max(0, best_pos - width // 3)
    end = min(len(flat), start + width)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(flat) else ""
    return f"{prefix}{flat[start:end]}{suffix}"


def build_context(results: list[dict[str, Any]], max_chars: int = 4000) -> str:
    """Monta o bloco de contexto injetado no prompt do agente."""
    blocks: list[str] = []
    used = 0
    for i, res in enumerate(results, start=1):
        block = f"[{i}] {res['doc_title']} (trecho {res['idx'] + 1})\n{res['text'].strip()}"
        if used + len(block) > max_chars:
            break
        blocks.append(block)
        used += len(block)
    return "\n\n---\n\n".join(blocks)
