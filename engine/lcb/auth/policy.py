"""O que cada perfil vê. Regras puras, em código (nunca no LLM), com negação por padrão.

Duas camadas independentes:
1. Pasta (fontes.acessos) decide QUAIS contratos a pessoa vê, inclusive para admin.
2. Perfil (fontes.pessoas.papel) decide O QUE aparece dentro deles.

A matriz abaixo é uma PROPOSTA a validar com o escritório. A saída é montada por lista de permissão:
campo novo no pacote de contexto não aparece para ninguém restrito até ser liberado aqui.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from lcb.context_engine.rules import REASON_TEXT


@dataclass(frozen=True)
class Profile:
    passages: bool          # lê trechos do contrato
    money: bool             # vê valores
    approval_details: bool  # aprovador, checagens e evidências
    graph_kinds: frozenset[str]


PROFILES: dict[str, Profile] = {
    "socio": Profile(True, True, True, frozenset({"law", "position", "template", "exception", "contract"})),
    "advogado": Profile(True, True, True, frozenset({"law", "position", "template", "exception", "contract"})),
    "estagiario": Profile(True, False, False, frozenset({"law", "position", "template", "contract"})),
    # admin cuida de usuários e operação: vê o status, não o conteúdo (sigilo profissional)
    "admin": Profile(False, False, False, frozenset()),
}
NOTHING = Profile(False, False, False, frozenset())


@dataclass(frozen=True)
class User:
    id: int
    email: str
    name: str
    role: str
    contracts: frozenset[str] = field(default_factory=frozenset)  # códigos liberados pelas pastas

    @property
    def profile(self) -> Profile:
        return PROFILES.get(self.role, NOTHING)

    def can_see(self, contract_code: str) -> bool:
        return contract_code in self.contracts


# Limitação conhecida: pega valores em algarismos ("R$ 80.000,00", "80 mil reais"), não por extenso.
_MONEY = re.compile(
    r"(?:R\$|BRL)\s*\d[\d.,]*(?:\s*(?:milh[õo]es|milh[ãa]o|bilh[õo]es|bilh[ãa]o|mil)\b)?"
    r"|\b\d[\d.,]*\s*(?:mil\s+|milhão\s+de\s+|milhões\s+de\s+)?reais\b", re.IGNORECASE)


def redact_money(text: str) -> str:
    return _MONEY.sub("[valor restrito]", text)


def filter_validation(result: dict[str, Any], profile: Profile) -> dict[str, Any]:
    keys = ["contract_external_id", "status", "reason_codes", "current_version", "approved_version", "evaluated_at"]
    if profile.approval_details:
        keys += ["approver", "checks", "evidence"]
    out = {k: result[k] for k in keys}
    out["reasons"] = [REASON_TEXT[c] for c in result["reason_codes"]]  # textos fixos, sem nomes nem valores
    return out


def filter_context(package: dict[str, Any], profile: Profile) -> dict[str, Any]:
    passages: list[dict[str, Any]] = []
    limitations = list(package["limitations"])
    if profile.passages:
        for p in package["passages"]:
            item = {k: p[k] for k in ("chunk_id", "document_id", "ordinal", "page", "score", "text")}
            if not profile.money:
                item["text"] = redact_money(item["text"])
            passages.append(item)
        if not profile.money:
            limitations.append("Valores ocultados para o seu perfil.")
    else:
        limitations.append("Seu perfil não tem acesso ao texto dos contratos.")
    return {"validation": filter_validation(package["validation"], profile), "passages": passages,
            "retrieval": package["retrieval"], "limitations": limitations}


def filter_impact(result: dict[str, Any], user: User) -> dict[str, Any]:
    """Um item só aparece se ele E todo o caminho até ele forem visíveis ao usuário."""
    def visible(node_id: str) -> bool:
        kind, _, key = node_id.partition(":")
        if kind not in user.profile.graph_kinds:
            return False
        return user.can_see(key) if kind == "contract" else True

    return {
        "start": result["start"],
        "changed_on": result["changed_on"],
        "dependents": [d for d in result["dependents"] if all(visible(n) for n in d["path"])],
        "suggested_unconfirmed": [s for s in result["suggested_unconfirmed"]
                                  if visible(s["source"]) and visible(s["target"])],
    }
