"""Rotas do playbook. A pasta limita os contratos; o perfil limita o conteúdo e quem decide."""
from __future__ import annotations

import uuid
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from lcb.auth.policy import User, redact_money
from lcb.playbook import rules

LAWYERS = ("socio", "advogado")
Value = bool | int | float | str


class ForwardBody(BaseModel):
    contract: str
    position: str
    note: str = Field("", max_length=1000)


class DecisionBody(BaseModel):
    decision: Literal["aprovar", "recusar"]
    valid_until: date | None = None
    note: str = Field("", max_length=1000)


class ReadingBody(BaseModel):
    """Entrada da etapa de leitura (extrator) ou correção humana."""
    values: dict[str, Value] | None
    label: str = Field(max_length=200)
    clause: str | None = Field(None, max_length=100)
    reading_status: Literal["auto", "revisar"] = "revisar"


class ReviewBody(BaseModel):
    note: str = Field(min_length=3, max_length=1000)
    rule: list[tuple[str, Literal["==", ">=", "<="], Value]] | None = None


class NormBody(BaseModel):
    name: str = Field(min_length=3, max_length=100)
    provisions: list[str] = Field(min_length=1)
    published: date


class FeedbackBody(BaseModel):
    feedback: Literal["resolvido", "nao_se_aplica"]


def router(store, current_user) -> APIRouter:
    r = APIRouter(prefix="/playbook")

    def reader(user: User = Depends(current_user)) -> User:
        if user.role not in (*LAWYERS, "estagiario"):
            raise HTTPException(403, "seu perfil não acessa o playbook")
        return user

    def lawyer(user: User = Depends(reader)) -> User:
        if user.role not in LAWYERS:
            raise HTTPException(403, "ação restrita a advogados")
        return user

    def partner(user: User = Depends(reader)) -> User:
        if user.role != "socio":
            raise HTTPException(403, "ação restrita ao sócio")
        return user

    def mine(state, user: User) -> list[str]:
        return sorted(c for c in state["contract"] if user.can_see(c))

    def need_cell(state, user: User, contract: str, position: str) -> None:
        if contract not in mine(state, user) or position not in state["position"]:
            raise HTTPException(404, "célula não encontrada")

    def visible_exceptions(state, user: User) -> list[str]:
        clients = {state["contract"][c]["client"] for c in mine(state, user)}

        def ok(e: dict) -> bool:
            target = e["scope"].get("contract")
            return e["client"] in clients and (target is None or user.can_see(target))

        return sorted(k for k, e in state["exception"].items() if ok(e))

    def hide(user: User, cells: list[dict]) -> list[dict]:
        if user.profile.approval_details:
            return cells
        return [{**c, "exceptions": [], "expired_exceptions": [], "label": redact_money(c["label"] or "") or None}
                for c in cells]

    @r.get("/summary")
    def summary(on: date | None = None, user: User = Depends(reader)) -> dict:
        state = store.state()
        out = rules.summary(state, on or date.today(), mine(state, user))
        if not user.profile.money:
            del out["annual_value"]
        return out

    @r.get("/grid")
    def grid(on: date | None = None, user: User = Depends(reader)) -> dict:
        state = store.state()
        ids = mine(state, user)
        hidden = () if user.profile.money else ("annual_value",)
        contracts = {c: {k: v for k, v in state["contract"][c].items() if k not in hidden} for c in ids}
        return {"contracts": contracts, "cells": hide(user, rules.grid(state, on or date.today(), ids))}

    @r.get("/positions")
    def positions(on: date | None = None, user: User = Depends(reader)) -> list[dict]:
        state, today = store.state(), on or date.today()
        return [{"id": k, **p, "superseded_by": rules.norms_after_review(state, k, today)}
                for k, p in sorted(state["position"].items())]

    @r.get("/exceptions")
    def exceptions(on: date | None = None, user: User = Depends(lawyer)) -> list[dict]:
        state, today, out = store.state(), on or date.today(), []
        cells = rules.grid(state, today, mine(state, user))
        for k in visible_exceptions(state, user):
            e = state["exception"][k]
            days = (rules.d(e["valid_until"]) - today).days if e.get("valid_until") else None
            newer = [n for n in rules.norms_after_review(state, e["position"], today)
                     if state["norm"][n]["published"] > e["approved_on"]]
            situation = ("expirada" if days is not None and days < 0
                         else "vencendo" if days is not None and days <= rules.EXPIRING_DAYS
                         else "reconfirmar" if newer else "ativa")
            out.append({"id": k, **e, "situation": situation, "days_left": days,
                        "covers": [c["contract"] for c in cells if k in c["exceptions"]]})
        return out

    @r.get("/alerts")
    def alerts(on: date | None = None, archived: bool = False, user: User = Depends(lawyer)) -> list[dict]:
        state = store.state()
        return rules.alerts(state, on or date.today(), mine(state, user), archived)

    @r.get("/graph")
    def graph(on: date | None = None, user: User = Depends(reader)) -> dict:
        state = store.state()
        g = rules.graph(state, on or date.today(), mine(state, user))
        if not user.profile.approval_details:
            g["nodes"] = [n for n in g["nodes"] if not n.startswith("exception:")]
            g["edges"] = [e for e in g["edges"] if not any(n.startswith("exception:") for n in e)]
        return g

    @r.post("/alerts/{alert_id}/feedback")
    def feedback(alert_id: str, body: FeedbackBody, user: User = Depends(lawyer)) -> dict:
        state = store.state()
        if alert_id not in {a["id"] for a in rules.alerts(state, date.today(), mine(state, user))}:
            raise HTTPException(404, "alerta não encontrado")
        fb = state["alert"].get(alert_id, {})
        data = {"relevant": fb.get("relevant", 5) + (body.feedback == "resolvido"),
                "total": fb.get("total", 10) + 1, "archived": body.feedback}
        store.append("alert", alert_id, data, user.email, f"alerta marcado como {body.feedback}")
        return data

    @r.put("/readings/{contract}/{position}")
    def reading(contract: str, position: str, body: ReadingBody, user: User = Depends(lawyer)) -> dict:
        need_cell(store.state(), user, contract, position)
        store.append("reading", f"{contract}:{position}", body.model_dump(), user.email, "leitura registrada")
        return rules.cell(store.state(), contract, position, date.today())

    @r.get("/requests")
    def requests(user: User = Depends(lawyer)) -> list[dict]:
        return [{"id": k, **v} for k, v in sorted(store.state()["request"].items()) if user.can_see(v["contract"])]

    @r.post("/requests", status_code=201)
    def forward(body: ForwardBody, user: User = Depends(lawyer)) -> dict:
        state = store.state()
        need_cell(state, user, body.contract, body.position)
        current = rules.cell(state, body.contract, body.position, date.today())
        if current["status"] != rules.UNCOVERED:
            raise HTTPException(409, "só desvio sem cobertura é encaminhado ao sócio")
        if current["needs_review"]:
            raise HTTPException(409, "confirme a leitura antes de encaminhar")
        if any(q["status"] == "pendente" and (q["contract"], q["position"]) == (body.contract, body.position)
               for q in state["request"].values()):
            raise HTTPException(409, "já existe pedido pendente para esta célula")
        key = str(uuid.uuid4())
        data = {**body.model_dump(), "status": "pendente", "requested_by": user.email,
                "values": state["reading"][f"{body.contract}:{body.position}"]["values"]}
        store.append("request", key, data, user.email, "desvio encaminhado ao sócio")
        return {"id": key, **data}

    @r.post("/requests/{request_id}/decision")
    def decide(request_id: str, body: DecisionBody, user: User = Depends(partner)) -> dict:
        state = store.state()
        req = state["request"].get(request_id)
        if req is None or not user.can_see(req["contract"]):
            raise HTTPException(404, "pedido não encontrado")
        if req["status"] != "pendente":
            raise HTTPException(409, "pedido já decidido")
        if req["requested_by"] == user.email:
            raise HTTPException(409, "quem encaminhou não decide o próprio pedido")
        if state["reading"][f"{req['contract']}:{req['position']}"]["values"] != req["values"]:
            raise HTTPException(409, "a leitura mudou depois do encaminhamento: encaminhe de novo")
        if body.valid_until and body.valid_until < date.today():
            raise HTTPException(422, "validade no passado")
        status = "aprovado" if body.decision == "aprovar" else "recusado"
        data = {**req, "status": status, "decided_by": user.email, "decision_note": body.note}
        rows = [("request", request_id, data, user.email, f"desvio {status}")]
        if status == "aprovado":
            exc = {"position": req["position"], "client": state["contract"][req["contract"]]["client"],
                   "scope": {"contract": req["contract"]},
                   "allows": [[k, "==", v] for k, v in req["values"].items()], "approved_by": user.name,
                   "approved_on": date.today().isoformat(),
                   "valid_until": body.valid_until.isoformat() if body.valid_until else None,
                   "text": body.note or f"Desvio aprovado no contrato {req['contract']}",
                   "evidence": f"request:{request_id}"}
            rows.append(("exception", f"E-{request_id[:8]}", exc, user.email, "exceção criada pela aprovação"))
        store.append_many(rows)
        return data

    @r.post("/positions/{position}/review")
    def review(position: str, body: ReviewBody, user: User = Depends(partner)) -> dict:
        state = store.state()
        if position not in state["position"]:
            raise HTTPException(404, "posição não encontrada")
        data = {**state["position"][position], "reviewed_on": date.today().isoformat(), "reviewed_by": user.name}
        if body.rule is not None:
            data["rule"] = [list(c) for c in body.rule]
        store.append("position", position, data, user.email, f"posição revisada: {body.note}")
        return data

    @r.post("/norms", status_code=201)
    def publish(body: NormBody, user: User = Depends(partner)) -> dict:
        state = store.state()
        known = {p for pos in state["position"].values() for p in pos["provisions"]}
        if body.name in state["norm"]:
            raise HTTPException(409, "norma já registrada")
        if not set(body.provisions) <= known:
            raise HTTPException(422, "dispositivo não ligado a nenhuma posição")
        data = {"published": body.published.isoformat(), "provisions": body.provisions}
        store.append("norm", body.name, data, user.email, "norma registrada")
        return {"name": body.name, **data}

    @r.get("/audit")
    def audit(limit: int = 100, user: User = Depends(lawyer)) -> list[dict]:
        exceptions_ok = set(visible_exceptions(store.state(), user))

        def visible(rec: dict) -> bool:
            kind, key = rec["kind"], rec["key"]
            if kind == "reading":
                return user.can_see(key.split(":")[0])
            if kind == "contract":
                return user.can_see(key)
            if kind == "request":
                return user.can_see(rec["data"]["contract"])
            if kind == "exception":
                return key in exceptions_ok
            return kind in ("position", "norm")

        rows = [{k: rec[k] for k in ("at", "actor", "action", "kind", "key")} for rec in store.history()
                if rec["actor"] != "carga-demo" and visible(rec)]
        return rows[::-1][:max(1, min(limit, 500))]

    return r
