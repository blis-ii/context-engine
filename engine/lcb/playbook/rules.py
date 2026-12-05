"""Playbook × contratos: regras puras (etapas 3 e 4). A leitura vem de fora; a regra decide.

O estado é um dicionário {tipo: {chave: dados}} montado a partir de registros somente de acréscimo.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

State = dict[str, dict[str, dict[str, Any]]]

OK, COVERED, UNCOVERED, STALE, MISSING = ("conforme", "desvio_coberto", "desvio_sem_cobertura",
                                          "fonte_superada", "nao_localizado")
EXPIRING_DAYS = 60
SPECIFICITY = ("contract", "supplier", "category")


def d(value: str) -> date:
    return date.fromisoformat(value)


def matches(conditions: list, values: dict | None, client: dict) -> bool:
    """Todas as condições [campo, operador, esperado]. Campo ausente nunca satisfaz."""
    for field, op, expected in conditions:
        actual = (values or {}).get(field)
        if expected == "$domicile":
            expected = client.get("domicile")
        if actual is None or expected is None:
            return False
        if op == "==" and actual != expected:
            return False
        if op in (">=", "<="):
            if not isinstance(actual, (int, float)) or isinstance(actual, bool):
                return False
            if (op == ">=" and actual < expected) or (op == "<=" and actual > expected):
                return False
    return True


def norms_after_review(state: State, position_id: str, today: date) -> list[str]:
    position = state["position"][position_id]
    reviewed = d(position["reviewed_on"])
    hits = [n for n, norm in state.get("norm", {}).items()
            if set(norm["provisions"]) & set(position["provisions"]) and reviewed < d(norm["published"]) <= today]
    return sorted(hits, key=lambda n: state["norm"][n]["published"])


def exception_applies(exc: dict, contract_id: str, contract: dict) -> bool:
    scope = exc["scope"]
    return (exc["client"] == contract["client"]
            and scope.get("contract", contract_id) == contract_id
            and scope.get("supplier", contract["supplier"]) == contract["supplier"]
            and scope.get("category", contract["category"]) == contract["category"]
            and contract["annual_value"] <= scope.get("max_annual_value", contract["annual_value"]))


def covering_exceptions(state: State, contract_id: str, position_id: str, values: dict,
                        today: date) -> tuple[list, list]:
    """(válidas, expiradas) que cobririam o desvio. A mais específica e recente vem primeiro."""
    contract = state["contract"][contract_id]
    client = state["client"][contract["client"]]
    valid, expired = [], []
    for eid, exc in state.get("exception", {}).items():
        if (exc["position"] != position_id or d(exc["approved_on"]) > today
                or not exception_applies(exc, contract_id, contract) or not matches(exc["allows"], values, client)):
            continue
        (expired if exc.get("valid_until") and d(exc["valid_until"]) < today else valid).append(eid)

    def rank(eid: str):
        exc = state["exception"][eid]
        level = next((i for i, k in enumerate(SPECIFICITY) if k in exc["scope"]), len(SPECIFICITY))
        return level, -d(exc["approved_on"]).toordinal(), eid

    return sorted(valid, key=rank), sorted(expired, key=rank)


def cell(state: State, contract_id: str, position_id: str, today: date) -> dict[str, Any]:
    contract = state["contract"][contract_id]
    position = state["position"][position_id]
    reading = state.get("reading", {}).get(f"{contract_id}:{position_id}")
    stale = norms_after_review(state, position_id, today)
    out = {"contract": contract_id, "position": position_id, "status": MISSING, "label": None, "clause": None,
           "position_superseded": bool(stale), "exceptions": [], "expired_exceptions": [], "needs_review": False}
    if reading is None or reading.get("values") is None:
        out["label"] = (reading or {}).get("label")
        return out  # ausência de informação nunca vira conforme nem desvio
    out.update(label=reading["label"], clause=reading.get("clause"),
               needs_review=reading.get("reading_status") == "revisar")
    if matches(position["rule"], reading["values"], state["client"][contract["client"]]):
        out["status"] = STALE if stale else OK
        return out
    valid, expired = covering_exceptions(state, contract_id, position_id, reading["values"], today)
    out.update(status=COVERED if valid else UNCOVERED, exceptions=valid, expired_exceptions=expired)
    return out


def _ids(state: State, contracts) -> list[str]:
    return sorted(state.get("contract", {}) if contracts is None else contracts)


def grid(state: State, today: date, contracts: list[str] | None = None) -> list[dict]:
    return [cell(state, c, p, today) for c in _ids(state, contracts) for p in sorted(state.get("position", {}))]


def urgency(days: int) -> int:
    return 3 if days <= 30 else 2 if days <= 90 else 1


def alerts(state: State, today: date, contracts: list[str] | None = None,
           include_archived: bool = False) -> list[dict]:
    """Derivados na hora. Prioridade = relevância × exposição (R$ milhões) × urgência."""
    cells = grid(state, today, contracts)
    found: list[dict] = []

    def add(key: str, kind: str, affected: list[str], days: int, **extra):
        if not affected:
            return
        fb = state.get("alert", {}).get(key, {})
        relevance = fb.get("relevant", 5) / fb.get("total", 10)
        exposure = sum(state["contract"][c]["annual_value"] for c in affected)
        found.append({"id": key, "type": kind, "contracts": affected, "days": days, "exposure": exposure,
                      "relevance": round(relevance, 3), "archived": fb.get("archived"),
                      "priority": round(relevance * exposure / 1_000_000 * urgency(days), 1), **extra})

    def days_to_end(cs: list[str]) -> int:
        return min(((d(state["contract"][c]["end"]) - today).days for c in cs), default=10_000)

    for pid in sorted(state.get("position", {})):
        norms = norms_after_review(state, pid, today)
        if norms:
            affected = [c["contract"] for c in cells if c["position"] == pid and c["status"] != MISSING]
            add(f"vigencia:{pid}", "vigencia", affected, days_to_end(affected), position=pid, norms=norms)
    for eid, exc in sorted(state.get("exception", {}).items()):
        pid = exc["position"]
        using = [c["contract"] for c in cells if eid in c["exceptions"]]
        lapsed = [c["contract"] for c in cells if eid in c["expired_exceptions"] and c["status"] == UNCOVERED]
        if lapsed:
            add(f"expirada:{eid}", "excecao_expirada", lapsed, 0, position=pid, exception=eid)
        if not using:
            continue
        end = d(exc["valid_until"]) if exc.get("valid_until") else None
        if end and today <= end <= today + timedelta(days=EXPIRING_DAYS):
            add(f"vencimento:{eid}", "vencimento", using, (end - today).days, position=pid, exception=eid)
        newer = [n for n in norms_after_review(state, pid, today)
                 if d(state["norm"][n]["published"]) > d(exc["approved_on"])]
        if newer:
            add(f"reconfirmar:{eid}", "reconfirmar", using, days_to_end(using), position=pid, exception=eid,
                norms=newer)
    visible = [a for a in found if include_archived or not a["archived"]]
    return sorted(visible, key=lambda a: (-a["priority"], a["id"]))


def summary(state: State, today: date, contracts: list[str] | None = None) -> dict[str, Any]:
    ids = _ids(state, contracts)
    cells = grid(state, today, ids)
    open_alerts = alerts(state, today, ids)
    return {"contracts": len(ids), "clients": len({state["contract"][c]["client"] for c in ids}),
            "annual_value": sum(state["contract"][c]["annual_value"] for c in ids),
            "cells": {s: sum(c["status"] == s for c in cells) for s in (OK, COVERED, UNCOVERED, STALE, MISSING)},
            "clauses_to_review": sum(c["position_superseded"] and c["status"] != MISSING for c in cells),
            "alerts": len(open_alerts), "validity_alerts": sum(a["type"] == "vigencia" for a in open_alerts)}


def graph(state: State, today: date, contracts: list[str] | None = None) -> dict[str, list]:
    """Norma -> dispositivo -> posição -> modelo/exceção -> contrato."""
    ids = _ids(state, contracts)
    edges = set()
    for nid, norm in state.get("norm", {}).items():
        if d(norm["published"]) <= today:
            edges |= {(f"norm:{nid}", f"provision:{p}") for p in norm["provisions"]}
    for pid, pos in state.get("position", {}).items():
        edges |= {(f"provision:{p}", f"position:{pid}") for p in pos["provisions"]}
        edges.add((f"position:{pid}", f"template:{pos['template']}"))
        edges |= {(f"template:{pos['template']}", f"contract:{c}") for c in ids}
    for c in grid(state, today, ids):
        for eid in c["exceptions"] + c["expired_exceptions"]:
            edges.add((f"position:{c['position']}", f"exception:{eid}"))
            edges.add((f"exception:{eid}", f"contract:{c['contract']}"))
    return {"nodes": sorted({n for e in edges for n in e}), "edges": [list(e) for e in sorted(edges)]}
