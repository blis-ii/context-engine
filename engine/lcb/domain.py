from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

SOURCE_TYPES = ("DOCUMENT", "EMAIL", "SYSTEM_RECORD", "MANUAL")
APPROVAL_STATUSES = ("APPROVED", "REJECTED")


def new_id() -> str:
    return str(uuid.uuid4())


@dataclass(frozen=True)
class Client:
    id: str
    name: str


@dataclass(frozen=True)
class Person:
    id: str
    name: str
    role_title: str = ""


@dataclass(frozen=True)
class Authority:
    person_id: str
    contract_type: str
    max_value: Decimal | None
    valid_from: date
    valid_until: date | None = None
    currency: str = "BRL"


@dataclass(frozen=True)
class Document:
    id: str
    sha256: str
    storage_key: str
    mime_type: str
    original_filename: str
    size_bytes: int
    extracted_fields: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Source:
    id: str
    source_type: str
    reference: str
    document_id: str | None = None


@dataclass(frozen=True)
class Contract:
    id: str
    external_id: str
    client_id: str
    contract_type: str
    current_version_id: str | None = None


@dataclass(frozen=True)
class ContractVersion:
    id: str
    contract_id: str
    version_number: int
    document_id: str
    value_amount: Decimal | None = None
    value_currency: str = "BRL"


@dataclass(frozen=True)
class Approval:
    id: str
    contract_version_id: str
    person_id: str
    approval_date: date
    status: str
    approved_document_sha256: str | None = None
    source_id: str | None = None


@dataclass(frozen=True)
class Chunk:
    id: str
    document_id: str
    ordinal: int
    page: int | None
    block_type: str
    text: str


@dataclass
class ContractBundle:
    contract: Contract
    versions: list[ContractVersion]
    documents: dict[str, Document]
    approvals: list[Approval]
    sources: dict[str, Source]
    people: dict[str, Person]
    authorities: list[Authority]
