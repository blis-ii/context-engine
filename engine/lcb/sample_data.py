"""Dados fictícios. Os PDFs passam pela ingestão real (objetos + chunks + vetores)."""
from __future__ import annotations

import textwrap
import uuid
from datetime import date
from decimal import Decimal

from lcb.domain import Approval, Authority, Client, Contract, ContractVersion, Person, Source
from lcb.ingestion.cdr import Block
from lcb.ingestion.pipeline import ingest_document
from lcb.services import Services

NS = uuid.UUID("c0ffee00-0000-4000-8000-000000000001")
PS = "Prestação de Serviços"


def _id(*parts: str) -> str:
    return str(uuid.uuid5(NS, "|".join(parts)))


def make_pdf(lines: list[str]) -> bytes:
    wrapped = [w for line in lines for w in textwrap.wrap(line, 85) or [""]]
    content = "BT /F1 9 Tf 50 790 Td 14 TL " + " ".join(f"({w}) Tj T*" for w in wrapped) + " ET"
    objs = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    pdf, offsets = "%PDF-1.4\n", []
    for i, body in enumerate(objs, start=1):
        offsets.append(len(pdf))
        pdf += f"{i} 0 obj\n{body}\nendobj\n"
    xref = len(pdf)
    pdf += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n"
    pdf += "".join(f"{o:010d} 00000 n \n" for o in offsets)
    pdf += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF"
    return pdf.encode("ascii")


def _money(v: int) -> str:
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def contract_lines(ext_id: str, tipo_pdf: str, version: int, value: int, multa: int) -> list[str]:
    return [
        f"CONTRATO DE {tipo_pdf.upper()}",
        f"Contrato No: {ext_id}",
        f"Versao: {version}",
        f"Valor: R$ {_money(value)}",
        "Clausula 1: O prestador entrega os servicos descritos no anexo tecnico dentro do prazo acordado entre as partes.",
        f"Clausula 2: Em caso de atraso na entrega, a contratada pagara multa de {multa} por cento sobre o valor do contrato.",
        "Clausula 3: O pagamento sera realizado em ate 30 dias apos a aceitacao formal dos servicos pela contratante.",
        "Clausula 4: Qualquer das partes pode rescindir o contrato mediante aviso previo escrito de 60 dias.",
    ]


PEOPLE = {
    "ana": ("Ana Souza", "Diretora Jurídica"),
    "bruno": ("Bruno Lima", "Analista"),
    "carlos": ("Carlos Dias", "Gerente (cargo encerrado em 2026)"),
    "diana": ("Diana Rocha", "Gerente Comercial"),
}
AUTHORITIES = [
    ("ana", PS, Decimal(500000), date(2025, 1, 1), None),
    ("carlos", PS, Decimal(100000), date(2025, 1, 1), date(2026, 3, 1)),
    ("diana", PS, Decimal(50000), date(2025, 1, 1), None),
    ("diana", "NDA", None, date(2025, 1, 1), None),
]

# (versão, valor, multa%)  |  aprovações: (versão, pessoa, data, status, inclui_hash, fonte)
CONTRACTS = [
    dict(ext="CTR-001", client="ACME Ltda", current=2, versions=[(1, 60000, 2), (2, 80000, 3)],
         approvals=[(2, "ana", "2026-11-20", "APPROVED", True, "aprovacao_ctr001_v2.eml")],
         expected="APPROVED"),
    dict(ext="CTR-002", client="ACME Ltda", current=3, versions=[(1, 60000, 2), (2, 80000, 3), (3, 80000, 5)],
         approvals=[(2, "ana", "2026-11-20", "APPROVED", True, "aprovacao_ctr002_v2.eml")],
         expected="REVIEW_REQUIRED"),
    dict(ext="CTR-003", client="Beta S.A.", current=1, versions=[(1, 50000, 2)], approvals=[],
         expected="INSUFFICIENT_EVIDENCE"),
    dict(ext="CTR-004", client="Beta S.A.", current=1, versions=[(1, 50000, 2)],
         approvals=[(1, "bruno", "2026-11-20", "APPROVED", True, "aprovacao_ctr004_v1.eml")],
         expected="REVIEW_REQUIRED"),
]


def seed(services: Services) -> dict[str, str]:
    repo = services.repo
    clients: dict[str, str] = {}
    for spec in CONTRACTS:
        if spec["client"] not in clients:
            clients[spec["client"]] = _id("client", spec["client"])
            repo.save_client(Client(clients[spec["client"]], spec["client"]))
    for key, (name, role) in PEOPLE.items():
        repo.save_person(Person(_id("person", key), name, role))
    for key, tipo, maximo, desde, ate in AUTHORITIES:
        repo.save_authority(Authority(_id("person", key), tipo, maximo, desde, ate))

    expected: dict[str, str] = {}
    for spec in CONTRACTS:
        ext = spec["ext"]
        cid = _id("contract", ext)
        repo.save_contract(Contract(cid, ext, clients[spec["client"]], PS))
        shas: dict[int, str] = {}
        vids: dict[int, str] = {}
        for number, value, multa in spec["versions"]:
            lines = contract_lines(ext, "Prestacao de Servicos", number, value, multa)
            res = ingest_document(services, make_pdf(lines), f"{ext}_v{number}.pdf", "application/pdf",
                                  [Block(1, "paragraph", line) for line in lines])
            vids[number] = _id("version", ext, str(number))
            shas[number] = res.sha256
            repo.save_contract_version(
                ContractVersion(vids[number], cid, number, res.document_id, Decimal(value)))
        repo.set_current_version(cid, vids[spec["current"]])
        for version, person, when, status, with_hash, ref in spec["approvals"]:
            src = Source(_id("source", ref), "EMAIL", ref)
            repo.save_source(src)
            repo.save_approval(Approval(
                _id("approval", ext, str(version), person), vids[version], _id("person", person),
                date.fromisoformat(when), status, shas[version] if with_hash else None, src.id))
        expected[ext] = spec["expected"]
    return expected
