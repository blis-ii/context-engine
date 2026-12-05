"""Regras determinísticas de validação de aprovação. Funções puras: sem I/O, sem LLM."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from lcb.domain import Approval, Authority, Contract, ContractVersion, Document, Person

RULE_SET_VERSION = "0.1.0"
INSUFFICIENT = frozenset({"NO_APPROVAL_FOUND", "APPROVAL_SOURCE_MISSING"})

REASON_TEXT = {
    "NO_CURRENT_VERSION": "O registro do contrato não indica uma versão atual.",
    "DOCUMENT_INTEGRITY_FAILURE": "O arquivo guardado da versão atual não confere com o hash registrado.",
    "PDF_HEADER_UNREADABLE": "Não foi possível ler o ID e a versão no texto do documento.",
    "PDF_HEADER_MISMATCH": "O ID ou a versão impressos no documento divergem do registro.",
    "NO_APPROVAL_FOUND": "Nenhum registro de aprovação foi encontrado para o contrato.",
    "APPROVAL_FOR_OTHER_VERSION": "Só existem aprovações de outras versões; a versão atual não foi aprovada.",
    "CONFLICTING_APPROVALS": "Há aprovação e rejeição na mesma data para a versão atual.",
    "EXPLICIT_REJECTION": "O registro mais recente da versão atual é uma rejeição explícita.",
    "APPROVAL_SOURCE_MISSING": "A aprovação não tem fonte registrada, logo não há evidência verificável.",
    "APPROVAL_CONTENT_UNVERIFIABLE": "A aprovação não identifica o documento aprovado (sem hash).",
    "APPROVED_CONTENT_MISMATCH": "O hash aprovado difere do hash da versão atual: o conteúdo pode ter mudado.",
    "APPROVER_NOT_AUTHORIZED": "O aprovador não tinha autorização vigente na data da aprovação.",
    "APPROVER_TYPE_NOT_ALLOWED": "As autorizações vigentes do aprovador não cobrem este tipo de contrato.",
    "APPROVER_VALUE_LIMIT_EXCEEDED": "O valor da versão excede o limite de alçada do aprovador.",
    "APPROVER_LIMIT_UNVERIFIABLE": "A autorização tem limite de valor, mas a versão não tem valor registrado.",
}


@dataclass(frozen=True)
class Check:
    name: str
    passed: bool
    detail: str


@dataclass(frozen=True)
class Evidence:
    source: str
    reference: str


@dataclass(frozen=True)
class ApprovalView:
    approval: Approval
    version_number: int
    source_reference: str | None
    version_value: Decimal | None = None


@dataclass(frozen=True)
class RuleInput:
    contract: Contract
    current_version: ContractVersion | None
    current_document: Document | None
    actual_sha256: str | None
    approvals: list[ApprovalView]
    people: dict[str, Person]
    authorities: list[Authority]


@dataclass
class ValidationResult:
    contract_external_id: str
    status: str
    reason_codes: list[str]
    current_version: int | None
    approved_version: int | None
    approver: dict[str, Any] | None
    checks: list[Check]
    evidence: list[Evidence]
    evaluated_at: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def brl(v: Decimal) -> str:
    return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def authorize(person: Person | None, authorities: list[Authority], contract_type: str,
              on: date, value: Decimal | None) -> tuple[bool, str | None, str]:
    if person is None:
        return False, "APPROVER_NOT_AUTHORIZED", "Aprovador não cadastrado."
    mine = [a for a in authorities if a.person_id == person.id]
    active = [a for a in mine if a.valid_from <= on and (a.valid_until is None or on <= a.valid_until)]
    if not active:
        return False, "APPROVER_NOT_AUTHORIZED", f"{person.name} não tinha concessão vigente em {on.isoformat()}."
    typed = [a for a in active if a.contract_type == contract_type]
    if not typed:
        return False, "APPROVER_TYPE_NOT_ALLOWED", f"As concessões vigentes de {person.name} não cobrem “{contract_type}”."
    if any(a.max_value is None for a in typed):
        return True, None, f"Concessão vigente sem limite de valor para “{contract_type}”."
    if value is None:
        return False, "APPROVER_LIMIT_UNVERIFIABLE", "Há limite de valor, mas a versão não tem valor registrado."
    if any(value <= a.max_value for a in typed):
        return True, None, f"Valor {brl(value)} dentro do limite de alçada."
    top = max(a.max_value for a in typed)
    return False, "APPROVER_VALUE_LIMIT_EXCEEDED", f"Valor {brl(value)} excede o maior limite vigente ({brl(top)})."


def evaluate(inp: RuleInput, now: datetime | None = None) -> ValidationResult:
    codes: list[str] = []
    checks: list[Check] = []
    evidence: list[Evidence] = []

    def add(code: str) -> None:
        if code not in codes:
            codes.append(code)

    def chk(name: str, passed: bool, detail: str) -> None:
        checks.append(Check(name, passed, detail))

    c = inp.contract
    cv = inp.current_version
    cur = cv.version_number if cv else None
    doc = inp.current_document

    chk("current_version_registered", cur is not None,
        f"Versão atual registrada: V{cur}." if cur is not None else "Sem versão atual no registro.")
    if cur is None:
        add("NO_CURRENT_VERSION")

    if doc is not None:
        ok = inp.actual_sha256 is not None and inp.actual_sha256 == doc.sha256
        chk("document_integrity", ok,
            "Hash do arquivo guardado confere com o registrado." if ok
            else "Hash do arquivo guardado difere do registrado (ou o arquivo não pôde ser lido).")
        if not ok:
            add("DOCUMENT_INTEGRITY_FAILURE")
        hid, hver = doc.extracted_fields.get("contract_external_id"), doc.extracted_fields.get("version_number")
        if hid is None or hver is None:
            add("PDF_HEADER_UNREADABLE")
            chk("document_header_matches_registry", False, "ID ou versão não encontrados no texto do documento.")
        else:
            match = hid == c.external_id and (cur is None or hver == cur)
            chk("document_header_matches_registry", match,
                f"Documento informa {hid} V{hver}; registro informa {c.external_id} V{cur if cur is not None else '—'}.")
            if not match:
                add("PDF_HEADER_MISMATCH")

    approvals = inp.approvals
    on_cur = [a for a in approvals if cur is not None and a.version_number == cur]
    other = [a for a in approvals if not (cur is not None and a.version_number == cur)]
    chk("approval_exists", bool(approvals), f"{len(approvals)} registro(s) de aprovação.")

    chosen: ApprovalView | None = None
    if not approvals:
        add("NO_APPROVAL_FOUND")
    elif not on_cur:
        add("APPROVAL_FOR_OTHER_VERSION")
        versions = ", ".join(sorted({f"V{a.version_number}" for a in other}))
        chk("approval_matches_current_version", False,
            f"Aprovações só para {versions}; versão atual: {'V' + str(cur) if cur is not None else '—'}.")
        last = max(other, key=lambda a: a.approval.approval_date)
        ok, code, detail = authorize(inp.people.get(last.approval.person_id), inp.authorities, c.contract_type,
                                     last.approval.approval_date, last.version_value)
        chk("other_version_approver_authorized", ok, detail)
        if not ok and code:
            add(code)
    else:
        chk("approval_matches_current_version", True, f"{len(on_cur)} registro(s) para V{cur}.")
        latest = max(a.approval.approval_date for a in on_cur)
        top = [a for a in on_cur if a.approval.approval_date == latest]
        if len({a.approval.status for a in top}) > 1:
            add("CONFLICTING_APPROVALS")
            chk("approval_not_conflicting", False, f"Aprovação e rejeição em {latest.isoformat()}.")
        else:
            chosen = top[-1]

    approver = None
    approved_version = None
    if chosen is not None:
        a = chosen.approval
        person = inp.people.get(a.person_id)
        approved_version = chosen.version_number
        evidence.append(Evidence(
            chosen.source_reference or "(sem fonte)",
            f"{a.status} da V{chosen.version_number} por {person.name if person else a.person_id} em {a.approval_date.isoformat()}"))
        if a.status == "REJECTED":
            add("EXPLICIT_REJECTION")
            chk("approval_not_rejected", False, "O registro mais recente é uma rejeição.")
        else:
            chk("approval_not_rejected", True, "O registro mais recente é uma aprovação.")
            has_source = bool(chosen.source_reference)
            chk("approval_source", has_source,
                f"Fonte: {chosen.source_reference}." if has_source else "Aprovação sem fonte registrada.")
            if not has_source:
                add("APPROVAL_SOURCE_MISSING")
            if not a.approved_document_sha256:
                add("APPROVAL_CONTENT_UNVERIFIABLE")
                chk("content_hash_match", False, "A aprovação não traz o hash do documento aprovado.")
            else:
                same = doc is not None and a.approved_document_sha256 == doc.sha256
                chk("content_hash_match", same,
                    "Hash aprovado = hash da versão atual." if same else "Hash aprovado difere do hash da versão atual.")
                if not same:
                    add("APPROVED_CONTENT_MISMATCH")
            ok, code, detail = authorize(person, inp.authorities, c.contract_type, a.approval_date,
                                         chosen.version_value)
            chk("approver_authorized", ok, detail)
            if not ok and code:
                add(code)
            approver = {"person_id": a.person_id, "name": person.name if person else None,
                        "authorized_at_approval_date": ok}

    if doc is not None:
        evidence.append(Evidence(doc.original_filename, f"sha256 {doc.sha256[:16]}…"))

    if "EXPLICIT_REJECTION" in codes:
        status = "REJECTED"
    elif any(code not in INSUFFICIENT for code in codes):
        status = "REVIEW_REQUIRED"
    elif codes:
        status = "INSUFFICIENT_EVIDENCE"
    else:
        status = "APPROVED"

    when = (now or datetime.now(timezone.utc)).isoformat()
    return ValidationResult(c.external_id, status, codes, cur, approved_version, approver, checks, evidence, when)
