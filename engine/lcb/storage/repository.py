from __future__ import annotations

import re
from typing import Any, Protocol

from lcb.domain import (
    Approval, Authority, Chunk, Client, Contract, ContractBundle, ContractVersion,
    Document, Person, Source,
)


class Repository(Protocol):
    def init_schema(self) -> None: ...
    def save_client(self, client: Client) -> None: ...
    def save_person(self, person: Person) -> None: ...
    def save_authority(self, authority: Authority) -> None: ...
    def save_document(self, doc: Document) -> tuple[Document, bool]: ...
    def save_source(self, source: Source) -> None: ...
    def save_contract(self, contract: Contract) -> None: ...
    def save_contract_version(self, version: ContractVersion) -> None: ...
    def set_current_version(self, contract_id: str, version_id: str) -> None: ...
    def save_approval(self, approval: Approval) -> None: ...
    def save_chunks(self, chunks: list[Chunk]) -> None: ...
    def list_chunks(self, document_id: str) -> list[Chunk]: ...
    def get_chunks(self, chunk_ids: list[str]) -> list[Chunk]: ...
    def search_chunks_text(self, document_ids: list[str], query: str, limit: int) -> list[tuple[Chunk, float]]: ...
    def get_document(self, document_id: str) -> Document | None: ...
    def get_contract_bundle(self, external_id: str) -> ContractBundle | None: ...
    def save_validation_run(self, contract_id: str, result: dict[str, Any], rule_set_version: str) -> None: ...


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"\w{3,}", text.lower()))


class InMemoryRepository:
    def __init__(self) -> None:
        self.clients: dict[str, Client] = {}
        self.people: dict[str, Person] = {}
        self.authorities: list[Authority] = []
        self.documents: dict[str, Document] = {}
        self.sources: dict[str, Source] = {}
        self.contracts: dict[str, Contract] = {}
        self.versions: dict[str, ContractVersion] = {}
        self.approvals: dict[str, Approval] = {}
        self.chunks: dict[str, Chunk] = {}
        self.validation_runs: list[dict[str, Any]] = []

    def init_schema(self) -> None:
        return None

    def save_client(self, client: Client) -> None:
        self.clients.setdefault(client.id, client)

    def save_person(self, person: Person) -> None:
        self.people.setdefault(person.id, person)

    def save_authority(self, authority: Authority) -> None:
        if authority not in self.authorities:
            self.authorities.append(authority)

    def save_document(self, doc: Document) -> tuple[Document, bool]:
        for existing in self.documents.values():
            if existing.sha256 == doc.sha256:
                return existing, False
        self.documents[doc.id] = doc
        return doc, True

    def save_source(self, source: Source) -> None:
        self.sources.setdefault(source.id, source)

    def save_contract(self, contract: Contract) -> None:
        self.contracts.setdefault(contract.id, contract)

    def save_contract_version(self, version: ContractVersion) -> None:
        if any(v.contract_id == version.contract_id and v.version_number == version.version_number
               and v.id != version.id for v in self.versions.values()):
            raise ValueError("versão duplicada para o contrato")
        self.versions.setdefault(version.id, version)

    def set_current_version(self, contract_id: str, version_id: str) -> None:
        v = self.versions[version_id]
        if v.contract_id != contract_id:
            raise ValueError("a versão não pertence ao contrato")
        c = self.contracts[contract_id]
        self.contracts[contract_id] = Contract(c.id, c.external_id, c.client_id, c.contract_type, version_id)

    def save_approval(self, approval: Approval) -> None:
        self.approvals.setdefault(approval.id, approval)

    def save_chunks(self, chunks: list[Chunk]) -> None:
        for c in chunks:
            self.chunks.setdefault(c.id, c)

    def list_chunks(self, document_id: str) -> list[Chunk]:
        return sorted((c for c in self.chunks.values() if c.document_id == document_id), key=lambda c: c.ordinal)

    def get_chunks(self, chunk_ids: list[str]) -> list[Chunk]:
        return [self.chunks[i] for i in chunk_ids if i in self.chunks]

    def search_chunks_text(self, document_ids: list[str], query: str, limit: int) -> list[tuple[Chunk, float]]:
        q = _tokens(query)
        scored = []
        for c in self.chunks.values():
            if c.document_id in document_ids and q:
                score = len(q & _tokens(c.text)) / len(q)
                if score > 0:
                    scored.append((c, score))
        return sorted(scored, key=lambda x: -x[1])[:limit]

    def get_document(self, document_id: str) -> Document | None:
        return self.documents.get(document_id)

    def get_contract_bundle(self, external_id: str) -> ContractBundle | None:
        contract = next((c for c in self.contracts.values() if c.external_id == external_id), None)
        if contract is None:
            return None
        versions = sorted((v for v in self.versions.values() if v.contract_id == contract.id),
                          key=lambda v: v.version_number)
        vids = {v.id for v in versions}
        approvals = [a for a in self.approvals.values() if a.contract_version_id in vids]
        pids = {a.person_id for a in approvals}
        sids = {a.source_id for a in approvals if a.source_id}
        return ContractBundle(
            contract=contract,
            versions=versions,
            documents={v.document_id: self.documents[v.document_id] for v in versions},
            approvals=approvals,
            sources={i: self.sources[i] for i in sids if i in self.sources},
            people={i: self.people[i] for i in pids if i in self.people},
            authorities=[a for a in self.authorities if a.person_id in pids],
        )

    def save_validation_run(self, contract_id: str, result: dict[str, Any], rule_set_version: str) -> None:
        self.validation_runs.append(
            {"contract_id": contract_id, "rule_set_version": rule_set_version, "result": result}
        )
