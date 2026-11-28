"""Testes da base de conhecimento local (chunking + BM25)."""

from __future__ import annotations

import unittest

from app.rag import Retriever, build_context, normalize, split_chunks, tokenize
from tests.helpers import TempRuntime, sample_knowledge


class TokenizeTests(unittest.TestCase):
    def test_acentos_e_caixa(self) -> None:
        self.assertEqual(normalize("Mineração"), "mineracao")
        self.assertIn("mineracao", tokenize("Mineração"))
        self.assertEqual(tokenize("a de o para"), [])

    def test_stopwords(self) -> None:
        tokens = tokenize("qual é o prazo de devolução do produto")
        self.assertIn("prazo", tokens)
        self.assertIn("devolucao", tokens)
        self.assertNotIn("de", tokens)


class ChunkTests(unittest.TestCase):
    def test_chunk_respeita_tamanho(self) -> None:
        text = "\n\n".join(["Parágrafo de teste com algum conteúdo relevante." for _ in range(60)])
        chunks = split_chunks(text, chunk_chars=400, overlap=50)
        self.assertGreater(len(chunks), 3)
        for chunk in chunks:
            self.assertLessEqual(len(chunk), 400 + 50 + 10)

    def test_texto_vazio(self) -> None:
        self.assertEqual(split_chunks(""), [])
        self.assertEqual(split_chunks("   \n  "), [])


class RetrieverTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = TempRuntime()
        self.retriever: Retriever = self.tmp.runtime.retriever

    def tearDown(self) -> None:
        self.tmp.close()

    def test_base_vazia(self) -> None:
        self.assertEqual(self.retriever.search("qualquer coisa"), [])

    def test_recupera_trecho_correto(self) -> None:
        doc = self.retriever.ingest_text("Política de Devolução", sample_knowledge(), "teste")
        self.assertEqual(doc["chunks"], 1)

        hits = self.retriever.search("prazo para reclamar de defeito de fabricação")
        self.assertTrue(hits)
        self.assertEqual(hits[0]["doc_title"], "Política de Devolução")
        self.assertIn("30 dias", hits[0]["text"])
        self.assertGreater(hits[0]["score"], 0)

    def test_busca_sem_acento_encontra_com_acento(self) -> None:
        self.retriever.ingest_text("Contrato", "A remuneração é paga mensalmente.", "teste")
        hits = self.retriever.search("remuneracao")
        self.assertTrue(hits)

    def test_termo_inexistente_nao_retorna(self) -> None:
        self.retriever.ingest_text("Contrato", "A remuneração é paga mensalmente.", "teste")
        self.assertEqual(self.retriever.search("xilofone zeppelin"), [])

    def test_busca_respeita_top_k(self) -> None:
        for i in range(5):
            self.retriever.ingest_text(f"Documento {i}", f"Conteúdo sobre manutenção industrial número {i}.", "teste")
        hits = self.retriever.search("manutenção industrial", top_k=2)
        self.assertLessEqual(len(hits), 2)

    def test_indice_atualiza_apos_remocao(self) -> None:
        doc = self.retriever.ingest_text("Manual", "Procedimento de troca de óleo do equipamento.", "teste")
        self.assertTrue(self.retriever.search("troca de óleo"))
        self.tmp.runtime.store.delete_document(doc["id"])
        self.retriever.invalidate()
        self.assertEqual(self.retriever.search("troca de óleo"), [])

    def test_ingestao_vazia_falha(self) -> None:
        with self.assertRaises(ValueError):
            self.retriever.ingest_text("Vazio", "   ", "teste")

    def test_contexto_respeita_limite(self) -> None:
        for i in range(4):
            self.retriever.ingest_text(f"Doc {i}", "Texto de exemplo sobre manutenção. " * 6, "teste")
        hits = self.retriever.search("manutenção", top_k=4)
        context = build_context(hits, max_chars=400)
        self.assertGreater(len(context), 0)
        self.assertLessEqual(len(context), 400 + 300)


if __name__ == "__main__":
    unittest.main()
