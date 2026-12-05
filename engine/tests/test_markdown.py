import tempfile
import unittest
from pathlib import Path

from lcb.config import Settings
from lcb.ingestion.markdown import cortar, ingerir_pasta, ler_md
from lcb.services import build_services

CONTRATO = """**CONTRATO — C4**

Preâmbulo das partes.

**CLÁUSULA OITAVA – DOS DADOS**

8.3 Comunicar em 10 dias úteis.
8.4 Outra.

**ANEXO I – CONDIÇÕES COMERCIAIS**

1. Faturamento mensal.
2. Juros de 1% a.m.
"""


def _md(cab: str, corpo: str) -> str:
    return f"---\n{cab}\n---\n{corpo}"


class TestLerMd(unittest.TestCase):
    def test_cabecalho(self):
        cab, corpo = ler_md(_md('id: C1\ntipo: contrato\npasta: ALFA  # cliente\ntitulo: "A: b"', "corpo"))
        self.assertEqual(cab, {"id": "C1", "tipo": "contrato", "pasta": "ALFA", "titulo": "A: b"})
        self.assertEqual(corpo, "corpo")

    def test_sem_cabecalho_erro(self):
        with self.assertRaises(ValueError):
            ler_md("sem cabeçalho")

    def test_cabecalho_sem_pasta_erro(self):
        for falta in ("id", "tipo", "pasta"):
            campos = {"id": "C1", "tipo": "contrato", "pasta": "ALFA"}
            del campos[falta]
            with self.assertRaises(ValueError, msg=falta):
                ler_md(_md("\n".join(f"{k}: {v}" for k, v in campos.items()), "x"))


class TestCortar(unittest.TestCase):
    def test_corte_contrato(self):
        trechos = cortar({"tipo": "contrato"}, CONTRATO)
        locais = [t.local for t in trechos]
        self.assertEqual(locais, ["preâmbulo", "cl. 8.3", "cl. 8.4", "Anexo I, item 1", "Anexo I, item 2"])
        self.assertTrue(trechos[1].texto.startswith("CLÁUSULA OITAVA – DOS DADOS\n8.3"))
        self.assertEqual([t.ordinal for t in trechos], list(range(5)))

    def test_corte_anexo(self):
        t = [x for x in cortar({"tipo": "contrato"}, CONTRATO) if x.local == "Anexo I, item 2"][0]
        self.assertIn("Juros de 1% a.m.", t.texto)
        self.assertTrue(t.texto.startswith("ANEXO I – CONDIÇÕES COMERCIAIS"))

    def test_corte_inteiro(self):
        for tipo, local in (("email", "e-mail"), ("playbook", "posição"), ("norma", "alteração")):
            trechos = cortar({"tipo": tipo}, "linha 1\n\nlinha 2\n")
            self.assertEqual(len(trechos), 1)
            self.assertEqual(trechos[0].local, local)
            self.assertEqual(trechos[0].texto, "linha 1\n\nlinha 2")


class TestIngerirPasta(unittest.TestCase):
    def test_ingerir_pasta_idempotente(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            (raiz / "contrato").mkdir()
            (raiz / "contrato" / "C4.md").write_text(
                _md("id: C4\ntipo: contrato\npasta: ALFA\ntitulo: DataGuard", CONTRATO), encoding="utf-8")
            (raiz / "email.md").write_text(
                _md("id: email_04\ntipo: email\npasta: BETA", "Teto de 3 meses."), encoding="utf-8")
            s = build_services(Settings(repo="memory", objects="local", local_dir=tmp,
                                        vectors="memory", embedder="hashing"))
            res = ingerir_pasta(s, raiz)
            self.assertEqual(res, {"C4": 5, "email_04": 1})
            ingerir_pasta(s, raiz)
            self.assertEqual(s.vectors.count(), 6)
            _, _, payload = s.vectors.search_por_pastas(s.embedder.embed(["Teto"])[0], ["BETA"], 1)[0]
            self.assertEqual(payload["doc_id"], "email_04")
            self.assertEqual(payload["local"], "e-mail")
            self.assertEqual(payload["embedding_model"], "hashing")
            self.assertEqual(payload["suspeita_injecao"], False)

    def test_md_malformado_nao_interrompe(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            (raiz / "a_ruim.md").write_text("sem cabeçalho", encoding="utf-8")
            (raiz / "b_bom.md").write_text(_md("id: B\ntipo: email\npasta: ALFA", "ok"), encoding="utf-8")
            s = build_services(Settings(repo="memory", objects="local", local_dir=tmp,
                                        vectors="memory", embedder="hashing"))
            res = ingerir_pasta(s, raiz)
            self.assertEqual(res["B"], 1)
            self.assertIn("erro", res["_erros"]["a_ruim.md"])
            self.assertEqual(s.vectors.count(), 1)


if __name__ == "__main__":
    unittest.main()
