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

import math
import re
import unicodedata
from typing import Any

STOPWORDS = {
    "a", "o", "as", "os", "um", "uma", "uns", "umas", "de", "da", "do", "das", "dos",
    "em", "no", "na", "nos", "nas", "por", "para", "pra", "com", "sem", "sob", "sobre",
    "e", "ou", "mas", "que", "se", "ao", "aos", "à", "às", "como", "mais", "menos",
    "muito", "pouco", "ja", "nao", "sim", "ser", "estar", "ter", "foi", "era", "sao",
    "the", "of", "and", "to", "in", "is", "it", "for", "on", "with", "as", "at", "by",
}

TOKEN_RE = re.compile(r"[a-z0-9]{2,}")


def normalize(text: str) -> str:
    """Minúsculas e sem acentos, para casar 'mineração' com 'mineracao'."""
    decomposed = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower()


def tokenize(text: str) -> list[str]:
    return [t for t in TOKEN_RE.findall(normalize(text)) if t not in STOPWORDS]


def split_chunks(text: str, chunk_chars: int = 900, overlap: int = 120) -> list[str]:
    """Divide por parágrafos e agrupa até `chunk_chars`, com sobreposição."""
    text = (text or "").replace("\r\n", "\n").strip()
    if not text:
        return []

    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks: list[str] = []
    buffer = ""

    for para in paragraphs:
        if len(para) > chunk_chars:
            # parágrafo gigante: quebra por frase
            sentences = re.split(r"(?<=[.!?;])\s+", para)
            for sentence in sentences:
                if len(buffer) + len(sentence) + 1 <= chunk_chars:
                    buffer = f"{buffer} {sentence}".strip()
                else:
                    if buffer:
                        chunks.append(buffer)
                    buffer = sentence
        elif len(buffer) + len(para) + 2 <= chunk_chars:
            buffer = f"{buffer}\n\n{para}".strip()
        else:
            if buffer:
                chunks.append(buffer)
            buffer = para

    if buffer:
        chunks.append(buffer)

    if not chunks:
        return []

    # Sobreposição: injeta o final do trecho anterior no início do próximo.
    if overlap > 0 and len(chunks) > 1:
        merged = [chunks[0]]
        for i in range(1, len(chunks)):
            tail = merged[-1][-overlap:] if len(merged[-1]) > overlap else merged[-1]
            merged.append((tail + " " + chunks[i]).strip())
        chunks = merged

    return chunks


class Retriever:
    """Índice BM25 mantido em memória, reconstruído quando a base muda."""

    K1 = 1.5
    B = 0.75

    def __init__(self, store, cfg: dict[str, Any]) -> None:
        self.store = store
        self.cfg = cfg
        self._signature: tuple[int, int] | None = None
        self._chunks: list[dict[str, Any]] = []
        self._tokens: list[list[str]] = []
        self._df: dict[str, int] = {}
        self._avg_len = 0.0

    # ---------------------------------------------------------------- índice
    def _ensure_index(self) -> None:
        stats = self.store.knowledge_stats()
        signature = (stats["docs"], stats["chunks"])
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
    def search(self, query: str, top_k: int | None = None) -> list[dict[str, Any]]:
        self._ensure_index()
        top_k = int(top_k or self.cfg["rag"]["top_k"])
        terms = tokenize(query)
        if not terms or not self._chunks:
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
