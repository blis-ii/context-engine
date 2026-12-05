import tempfile
import unittest

from lcb.config import Settings
from lcb.context_engine.engine import ContextEngine, ContractNotFound
from lcb.ingestion.cdr import Block, chunk_blocks, extract_header_fields
from lcb.ingestion.pipeline import ingest_document
from lcb.sample_data import contract_lines, make_pdf, seed
from lcb.services import build_services
from lcb.storage.objects import LocalObjectStore, original_key


class Base(unittest.TestCase):
    vectors = "memory"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.s = build_services(Settings(repo="memory", objects="local", local_dir=self.tmp.name,
                                         vectors=self.vectors, embedder="hashing"))
        self.expected = seed(self.s)
        self.engine = ContextEngine(self.s)


class TestEngine(Base):
    def test_cenarios_sinteticos(self):
        for ext, want in self.expected.items():
            self.assertEqual(self.engine.validate(ext).status, want, ext)

    def test_motivos_dos_cenarios(self):
        self.assertEqual(self.engine.validate("CTR-002").reason_codes, ["APPROVAL_FOR_OTHER_VERSION"])
        self.assertEqual(self.engine.validate("CTR-004").reason_codes, ["APPROVER_NOT_AUTHORIZED"])

    def test_contrato_inexistente_e_erro_nao_status(self):
        with self.assertRaises(ContractNotFound):
            self.engine.validate("CTR-999")

    def test_arquivo_adulterado_no_armazenamento_e_detectado(self):
        doc = next(d for d in self.s.repo.documents.values() if d.original_filename == "CTR-001_v2.pdf")
        self.s.objects.path(doc.storage_key).write_bytes(b"conteudo alterado")
        r = self.engine.validate("CTR-001")
        self.assertEqual(r.status, "REVIEW_REQUIRED")
        self.assertIn("DOCUMENT_INTEGRITY_FAILURE", r.reason_codes)

    def test_arquivo_ausente_no_armazenamento_e_detectado(self):
        doc = next(d for d in self.s.repo.documents.values() if d.original_filename == "CTR-001_v2.pdf")
        self.s.objects.path(doc.storage_key).unlink()
        self.assertIn("DOCUMENT_INTEGRITY_FAILURE", self.engine.validate("CTR-001").reason_codes)

    def test_cada_validacao_fica_registrada(self):
        self.engine.validate("CTR-001")
        self.engine.validate("CTR-002", record=False)
        self.assertEqual(len(self.s.repo.validation_runs), 1)
        self.assertEqual(self.s.repo.validation_runs[0]["result"]["status"], "APPROVED")

    def test_seed_e_idempotente(self):
        docs, chunks, vecs = len(self.s.repo.documents), len(self.s.repo.chunks), self.s.vectors.count()
        seed(self.s)
        self.assertEqual((len(self.s.repo.documents), len(self.s.repo.chunks), self.s.vectors.count()),
                         (docs, chunks, vecs))
        self.assertEqual(self.engine.validate("CTR-001").status, "APPROVED")


class TestContexto(Base):
    def test_passagens_so_da_versao_atual(self):
        ctx = self.engine.build_context("CTR-002", "multa por atraso", top_k=3)
        cur_doc = next(d for d in self.s.repo.documents.values() if d.original_filename == "CTR-002_v3.pdf")
        self.assertTrue(ctx["passages"])
        self.assertTrue(all(p["document_id"] == cur_doc.id for p in ctx["passages"]))
        self.assertIn("5 por cento", " ".join(p["text"] for p in ctx["passages"]))
        self.assertEqual(ctx["retrieval"]["version_searched"], 3)

    def test_status_independe_da_pergunta(self):
        a = self.engine.build_context("CTR-001", "multa", record=False)["validation"]["status"]
        b = self.engine.build_context("CTR-001", "qualquer outra pergunta", record=False)["validation"]["status"]
        self.assertEqual((a, b), ("APPROVED", "APPROVED"))

    def test_sem_pergunta_nao_busca(self):
        ctx = self.engine.build_context("CTR-001")
        self.assertEqual((ctx["passages"], ctx["retrieval"]["method"]), ([], "none"))


class TestSemVetores(Base):
    vectors = "none"

    def test_cai_para_busca_textual(self):
        ctx = self.engine.build_context("CTR-001", "multa de atraso")
        self.assertEqual(ctx["retrieval"]["method"], "lexical")
        self.assertTrue(ctx["passages"])
        self.assertTrue(any("textual" in x for x in ctx["limitations"]))


class TestIngestao(Base):
    def test_mesmo_arquivo_nao_duplica(self):
        lines = contract_lines("CTR-777", "Teste", 1, 1000, 2)
        pdf = make_pdf(lines)
        blocks = [Block(1, "paragraph", x) for x in lines]
        a = ingest_document(self.s, pdf, "a.pdf", blocks=blocks)
        b = ingest_document(self.s, pdf, "copia.pdf", blocks=blocks)
        self.assertFalse(a.deduplicated)
        self.assertTrue(b.deduplicated)
        self.assertEqual(a.document_id, b.document_id)
        self.assertEqual(a.indexed, True)

    def test_original_fica_guardado_pelo_hash(self):
        pdf = make_pdf(["linha unica"])
        r = ingest_document(self.s, pdf, "x.pdf", blocks=[Block(1, "paragraph", "linha unica")])
        self.assertEqual(self.s.objects.get(original_key(r.sha256)), pdf)

    def test_extracao_de_cabecalho(self):
        f = extract_header_fields([Block(1, "paragraph", "Contrato No: CTR-042"),
                                   Block(1, "paragraph", "Versao: 3"), Block(1, "paragraph", "Valor: R$ 1.250.000,50")])
        self.assertEqual(f, {"contract_external_id": "CTR-042", "version_number": 3, "value_amount": "1250000.50"})

    def test_chunks_respeitam_pagina_e_tamanho(self):
        blocks = [Block(1, "paragraph", "a" * 300), Block(1, "paragraph", "b" * 300), Block(2, "paragraph", "c" * 10)]
        chunks = chunk_blocks("d", blocks, max_chars=500)
        self.assertEqual([(c.ordinal, c.page) for c in chunks], [(0, 1), (1, 1), (2, 2)])

    def test_pdf_sintetico_e_legivel_pelo_pypdf(self):
        try:
            from lcb.ingestion.cdr import blocks_from_pdf
        except ImportError:
            self.skipTest("pypdf ausente")
        try:
            blocks = blocks_from_pdf(make_pdf(contract_lines("CTR-001", "Teste", 2, 80000, 3)))
        except ImportError:
            self.skipTest("pypdf ausente")
        self.assertEqual(extract_header_fields(blocks)["contract_external_id"], "CTR-001")


class TestArmazenamentoLocal(unittest.TestCase):
    def test_recusa_chave_fora_da_raiz(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                LocalObjectStore(tmp).path("../fora")


if __name__ == "__main__":
    unittest.main()
