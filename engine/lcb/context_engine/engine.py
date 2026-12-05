from __future__ import annotations

from datetime import datetime
from typing import Any

from lcb.context_engine.rules import (
    RULE_SET_VERSION, ApprovalView, RuleInput, ValidationResult, evaluate,
)
from lcb.domain import ContractBundle
from lcb.services import Services
from lcb.storage.objects import sha256_hex


class ContractNotFound(LookupError):
    pass


class ContextEngine:
    """Monta o contexto confiável para os agentes. Decisões vêm de regras (rules.py), nunca do LLM."""

    def __init__(self, services: Services):
        self.s = services

    def _load(self, external_id: str) -> ContractBundle:
        bundle = self.s.repo.get_contract_bundle(external_id)
        if bundle is None:
            raise ContractNotFound(external_id)
        return bundle

    def _validate(self, bundle: ContractBundle, record: bool, now: datetime | None) -> ValidationResult:
        versions = {v.id: v for v in bundle.versions}
        cur_id = bundle.contract.current_version_id
        cur = versions.get(cur_id) if cur_id else None
        doc = bundle.documents.get(cur.document_id) if cur else None
        actual = None
        if doc is not None:
            try:
                actual = sha256_hex(self.s.objects.get(doc.storage_key))
            except Exception:
                actual = None
        views = []
        for a in bundle.approvals:
            v = versions[a.contract_version_id]
            src = bundle.sources.get(a.source_id) if a.source_id else None
            views.append(ApprovalView(a, v.version_number, src.reference if src else None, v.value_amount))
        result = evaluate(RuleInput(bundle.contract, cur, doc, actual, views, bundle.people, bundle.authorities), now)
        if record:
            self.s.repo.save_validation_run(bundle.contract.id, result.to_dict(), RULE_SET_VERSION)
        return result

    def validate(self, external_id: str, *, record: bool = True, now: datetime | None = None) -> ValidationResult:
        return self._validate(self._load(external_id), record, now)

    def build_context(self, external_id: str, question: str | None = None, top_k: int = 5,
                      *, record: bool = True) -> dict[str, Any]:
        bundle = self._load(external_id)
        result = self._validate(bundle, record, None)
        passages: list[dict[str, Any]] = []
        method = "none"
        limitations = ["O status vem das regras determinísticas; as passagens são evidência textual, não decisão."]

        cur = next((v for v in bundle.versions if v.id == bundle.contract.current_version_id), None)
        if question and cur is not None:
            doc_ids = [cur.document_id]
            if self.s.vectors is not None and self.s.embedder is not None:
                method = "semantic"
                hits = self.s.vectors.search(self.s.embedder.embed([question])[0], doc_ids, top_k)
                scores = dict(hits)
                found = [(c, scores[c.id]) for c in self.s.repo.get_chunks([i for i, _ in hits])]
            else:
                method = "lexical"
                limitations.append("Busca vetorial desativada: usada busca textual.")
                found = self.s.repo.search_chunks_text(doc_ids, question, top_k)
            passages = [{"chunk_id": c.id, "document_id": c.document_id, "ordinal": c.ordinal,
                         "page": c.page, "score": round(score, 4), "text": c.text} for c, score in found]
        elif question:
            limitations.append("Contrato sem versão atual: nenhuma passagem recuperada.")

        return {"validation": result.to_dict(), "passages": passages,
                "retrieval": {"method": method, "question": question, "version_searched": cur.version_number if cur else None},
                "limitations": limitations}
