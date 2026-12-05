import unittest
from datetime import date
from decimal import Decimal

from lcb.context_engine.rules import ApprovalView, RuleInput, evaluate
from lcb.domain import Approval, Authority, Contract, ContractVersion, Document, Person

SHA = "a" * 64
PS = "Prestação de Serviços"
PEOPLE = {k: Person(k, k.title()) for k in ("ana", "bruno", "carlos", "diana")}
AUTHS = [
    Authority("ana", PS, Decimal(500000), date(2025, 1, 1)),
    Authority("carlos", PS, Decimal(100000), date(2025, 1, 1), date(2026, 3, 1)),
    Authority("diana", PS, Decimal(50000), date(2025, 1, 1)),
    Authority("diana", "NDA", None, date(2025, 1, 1)),
]
DEFAULT = object()


def make(cur=2, value=80000, ctype=PS, actual=SHA, registered=SHA, header=DEFAULT, approvals=(), auths=None):
    if header is DEFAULT:
        header = {"contract_external_id": "CTR-001", "version_number": cur}
    amount = None if value is None else Decimal(value)
    contract = Contract("c1", "CTR-001", "cl1", ctype, f"v{cur}" if cur else None)
    version = ContractVersion(f"v{cur}", "c1", cur, "d1", amount) if cur else None
    doc = Document("d1", registered, "k", "application/pdf", "f.pdf", 1, header) if cur else None
    views = []
    for i, (ver, person, when, status, h, src, *rest) in enumerate(approvals):
        vv = Decimal(rest[0]) if rest else amount
        views.append(ApprovalView(Approval(f"a{i}", f"v{ver}", person, date.fromisoformat(when), status, h,
                                           "s" if src else None), ver, src, vv))
    return RuleInput(contract, version, doc, actual, views, PEOPLE, AUTHS if auths is None else auths)


OK = (2, "ana", "2026-11-20", "APPROVED", SHA, "email.eml")


class TestNucleo(unittest.TestCase):
    def check(self, inp, status, codes):
        r = evaluate(inp)
        self.assertEqual(r.status, status, r.reason_codes)
        self.assertEqual(set(r.reason_codes), set(codes))
        return r

    def test_t1_valida(self):
        r = self.check(make(approvals=[OK]), "APPROVED", [])
        self.assertEqual(r.approved_version, 2)
        self.assertTrue(r.approver["authorized_at_approval_date"])

    def test_t2_versao_divergente(self):
        self.check(make(cur=3, approvals=[OK]), "REVIEW_REQUIRED", ["APPROVAL_FOR_OTHER_VERSION"])

    def test_t3_nao_autorizado(self):
        self.check(make(approvals=[(2, "bruno", "2026-11-20", "APPROVED", SHA, "e")]),
                   "REVIEW_REQUIRED", ["APPROVER_NOT_AUTHORIZED"])

    def test_t4_sem_aprovacao(self):
        self.check(make(), "INSUFFICIENT_EVIDENCE", ["NO_APPROVAL_FOUND"])

    def test_t5_rejeicao_explicita(self):
        self.check(make(approvals=[(2, "ana", "2026-11-20", "REJECTED", SHA, "e")]), "REJECTED", ["EXPLICIT_REJECTION"])

    def test_t6_mesmo_rotulo_conteudo_alterado(self):
        self.check(make(approvals=[(2, "ana", "2026-11-20", "APPROVED", "b" * 64, "e")]),
                   "REVIEW_REQUIRED", ["APPROVED_CONTENT_MISMATCH"])

    def test_t7_autorizacao_avaliada_na_data_da_aprovacao(self):
        self.check(make(approvals=[(2, "carlos", "2026-02-10", "APPROVED", SHA, "e")]), "APPROVED", [])

    def test_t7b_depois_do_fim_da_autorizacao(self):
        self.check(make(approvals=[(2, "carlos", "2026-03-02", "APPROVED", SHA, "e")]),
                   "REVIEW_REQUIRED", ["APPROVER_NOT_AUTHORIZED"])

    def test_t8_autorizacao_ainda_nao_vigente(self):
        self.check(make(approvals=[(2, "ana", "2024-12-31", "APPROVED", SHA, "e")]),
                   "REVIEW_REQUIRED", ["APPROVER_NOT_AUTHORIZED"])

    def test_t9_conflito_na_mesma_data(self):
        self.check(make(approvals=[OK, (2, "ana", "2026-11-20", "REJECTED", SHA, "e2")]),
                   "REVIEW_REQUIRED", ["CONFLICTING_APPROVALS"])

    def test_t9b_data_mais_recente_prevalece(self):
        self.check(make(approvals=[OK, (2, "ana", "2026-11-21", "REJECTED", SHA, "e2")]),
                   "REJECTED", ["EXPLICIT_REJECTION"])

    def test_t10_sem_fonte(self):
        self.check(make(approvals=[(2, "ana", "2026-11-20", "APPROVED", SHA, None)]),
                   "INSUFFICIENT_EVIDENCE", ["APPROVAL_SOURCE_MISSING"])

    def test_t11_arquivo_corrompido_ou_trocado(self):
        self.check(make(actual="c" * 64, approvals=[OK]), "REVIEW_REQUIRED", ["DOCUMENT_INTEGRITY_FAILURE"])

    def test_t11b_arquivo_ilegivel(self):
        self.check(make(actual=None, approvals=[OK]), "REVIEW_REQUIRED", ["DOCUMENT_INTEGRITY_FAILURE"])

    def test_t12_sem_versao_atual(self):
        self.check(make(cur=None, approvals=[OK]), "REVIEW_REQUIRED",
                   ["NO_CURRENT_VERSION", "APPROVAL_FOR_OTHER_VERSION"])

    def test_t14_multiplos_problemas(self):
        self.check(make(cur=3, approvals=[(2, "bruno", "2026-11-20", "APPROVED", SHA, "e")]),
                   "REVIEW_REQUIRED", ["APPROVAL_FOR_OTHER_VERSION", "APPROVER_NOT_AUTHORIZED"])

    def test_t15_aprovacao_sem_hash(self):
        self.check(make(approvals=[(2, "ana", "2026-11-20", "APPROVED", None, "e")]),
                   "REVIEW_REQUIRED", ["APPROVAL_CONTENT_UNVERIFIABLE"])

    def test_t16_tipo_nao_coberto(self):
        self.check(make(ctype="Locação", approvals=[OK]), "REVIEW_REQUIRED", ["APPROVER_TYPE_NOT_ALLOWED"])

    def test_t17_valor_acima_da_alcada(self):
        self.check(make(value=600000, approvals=[OK]), "REVIEW_REQUIRED", ["APPROVER_VALUE_LIMIT_EXCEEDED"])

    def test_t18_alcada_da_versao_antiga_nao_salva_a_atual(self):
        self.check(make(cur=3, value=90000, approvals=[(2, "diana", "2026-11-20", "APPROVED", SHA, "e", 40000)]),
                   "REVIEW_REQUIRED", ["APPROVAL_FOR_OTHER_VERSION"])

    def test_t19_limite_sem_valor_registrado(self):
        self.check(make(value=None, approvals=[(2, "diana", "2026-11-20", "APPROVED", SHA, "e")]),
                   "REVIEW_REQUIRED", ["APPROVER_LIMIT_UNVERIFIABLE"])

    def test_t20_varias_concessoes_basta_uma(self):
        auths = [Authority("ana", "NDA", None, date(2025, 1, 1)), Authority("ana", PS, Decimal(100000), date(2025, 1, 1))]
        self.check(make(approvals=[OK], auths=auths), "APPROVED", [])

    def test_concessao_sem_limite(self):
        self.check(make(ctype="NDA", value=9999999, approvals=[(2, "diana", "2026-11-20", "APPROVED", SHA, "e")]),
                   "APPROVED", [])


class TestCabecalhoEPrecedencia(unittest.TestCase):
    def test_cabecalho_diverge_do_registro(self):
        r = evaluate(make(header={"contract_external_id": "CTR-999", "version_number": 2}, approvals=[OK]))
        self.assertEqual((r.status, r.reason_codes), ("REVIEW_REQUIRED", ["PDF_HEADER_MISMATCH"]))

    def test_cabecalho_ilegivel(self):
        r = evaluate(make(header={}, approvals=[OK]))
        self.assertEqual((r.status, r.reason_codes), ("REVIEW_REQUIRED", ["PDF_HEADER_UNREADABLE"]))

    def test_rejeicao_prevalece_e_lista_todos_os_motivos(self):
        r = evaluate(make(header={}, approvals=[(2, "ana", "2026-11-20", "REJECTED", SHA, "e")]))
        self.assertEqual(r.status, "REJECTED")
        self.assertEqual(set(r.reason_codes), {"EXPLICIT_REJECTION", "PDF_HEADER_UNREADABLE"})

    def test_revisao_prevalece_sobre_evidencia_insuficiente(self):
        r = evaluate(make(approvals=[(2, "ana", "2026-11-20", "APPROVED", SHA, None)], actual="d" * 64))
        self.assertEqual(r.status, "REVIEW_REQUIRED")
        self.assertIn("APPROVAL_SOURCE_MISSING", r.reason_codes)

    def test_ausencia_de_informacao_nunca_aprova_nem_rejeita(self):
        for inp in (make(), make(cur=None), make(approvals=[(2, "ana", "2026-11-20", "APPROVED", SHA, None)])):
            self.assertNotIn(evaluate(inp).status, ("APPROVED", "REJECTED"))

    def test_resultado_e_serializavel(self):
        import json
        json.dumps(evaluate(make(approvals=[OK])).to_dict(), default=str)


if __name__ == "__main__":
    unittest.main()
