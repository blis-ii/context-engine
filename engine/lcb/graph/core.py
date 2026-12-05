"""Grafo de dependências no tempo: travessia e regras puras (sem LLM, sem banco).

Aresta source -> target significa "target depende de source". Só arestas confirmadas propagam
alertas; sugestões (ex.: de IA) são listadas à parte até um humano confirmar.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import date

CONFIRMED = "confirmed"
SUGGESTED = "suggested"


@dataclass(frozen=True)
class Node:
    id: str                         # "tipo:chave", ex.: "law:lei-14905-2024"
    label: str
    reviewed_on: date | None = None  # última revisão humana
    changed_on: date | None = None   # quando o próprio conteúdo mudou (ex.: lei alterada)
    valid_until: date | None = None  # validade (ex.: exceção aprovada)
    ref: dict = field(default_factory=dict)

    @property
    def kind(self) -> str:
        return self.id.split(":", 1)[0]


@dataclass(frozen=True)
class Edge:
    source_id: str
    target_id: str
    relation: str
    method: str = "rule"            # rule | ai | manual
    status: str = CONFIRMED

    def __post_init__(self) -> None:
        if self.method == "ai" and self.status == CONFIRMED:
            raise ValueError("a IA nunca confirma um vínculo sozinha")


def dependents(edges: list[Edge], start: str) -> dict[str, list[str]]:
    """Tudo que depende de `start`: id -> caminho mais curto desde `start`. Tolera ciclos."""
    nxt: dict[str, list[str]] = {}
    for e in edges:
        if e.status == CONFIRMED:
            nxt.setdefault(e.source_id, []).append(e.target_id)
    paths = {start: [start]}
    queue = deque([start])
    while queue:
        cur = queue.popleft()
        for t in sorted(nxt.get(cur, [])):
            if t not in paths:
                paths[t] = paths[cur] + [t]
                queue.append(t)
    del paths[start]
    return paths


def node_flags(node: Node, upstream_changes: list[date], today: date) -> list[str]:
    flags = []
    if node.valid_until is not None and node.valid_until < today:
        flags.append("EXPIRED")
    if upstream_changes:
        latest = max(upstream_changes)
        if node.reviewed_on is None:
            flags.append("NEVER_REVIEWED")   # ausência de revisão nunca vira "está ok"
        elif node.reviewed_on < latest:
            flags.append("STALE_AFTER_CHANGE")
    return flags


def impact(nodes: dict[str, Node], edges: list[Edge], start: str, today: date) -> dict:
    """Responde "o que depende disto e precisa de revisão?" com o caminho (a prova) de cada item."""
    if start not in nodes:
        raise KeyError(start)
    reached = dependents(edges, start)
    changed = nodes[start].changed_on
    items = []
    for node_id, path in sorted(reached.items(), key=lambda kv: (len(kv[1]), kv[0])):
        n = nodes[node_id]
        items.append({"id": node_id, "label": n.label, "path": path,
                      "flags": node_flags(n, [changed] if changed else [], today)})
    pending = [{"source": e.source_id, "target": e.target_id, "relation": e.relation}
               for e in edges if e.status == SUGGESTED and (e.source_id == start or e.source_id in reached)]
    return {"start": start, "changed_on": changed, "dependents": items, "suggested_unconfirmed": pending}
