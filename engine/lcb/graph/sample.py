"""Cenário FICTÍCIO de demonstração do grafo. Datas de revisão, exceções e vínculos são inventados
para o exemplo; não são informação jurídica."""
from __future__ import annotations

from datetime import date

from lcb.graph.core import SUGGESTED, Edge, Node

NODES = [
    Node("law:demo-juros", "Lei fictícia de juros (demo)", changed_on=date(2024, 7, 1)),
    Node("position:demo-juros-mora", "Playbook: juros de mora (demo)", reviewed_on=date(2023, 5, 10)),
    Node("template:demo-clausula-juros", "Modelo de cláusula de juros (demo)", reviewed_on=date(2023, 6, 1)),
    Node("exception:demo-e1", "Exceção aprovada E1 (demo)", reviewed_on=date(2025, 2, 1),
         valid_until=date(2025, 6, 30)),
    Node("position:demo-foro", "Playbook: foro (demo)"),
]
EDGES = [
    Edge("law:demo-juros", "position:demo-juros-mora", "supports", "manual"),
    Edge("position:demo-juros-mora", "template:demo-clausula-juros", "used_by", "manual"),
    Edge("position:demo-juros-mora", "exception:demo-e1", "exception_to", "manual"),
    Edge("law:demo-juros", "position:demo-foro", "may_support", "ai", SUGGESTED),
]


def seed_graph(graph, contract_external_ids: list[str]) -> None:
    links = [Edge("template:demo-clausula-juros", f"contract:{ext}", "used_in", "manual")
             for ext in contract_external_ids]
    graph.save(NODES, EDGES + links)
