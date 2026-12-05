"""Persistência do grafo (memória ou PostgreSQL) e sincronização a partir dos contratos."""
from __future__ import annotations

from lcb.graph.core import Edge, Node


class InMemoryGraph:
    def __init__(self) -> None:
        self.nodes: dict[str, Node] = {}
        self.edges: dict[tuple, Edge] = {}

    def upsert_node(self, n: Node) -> None:
        self.nodes[n.id] = n

    def add_edge(self, e: Edge) -> None:
        if e.source_id not in self.nodes or e.target_id not in self.nodes:
            raise ValueError(f"aresta para nó inexistente: {e.source_id} -> {e.target_id}")
        self.edges.setdefault((e.source_id, e.target_id, e.relation, e.status), e)

    def save(self, nodes: list[Node], edges: list[Edge]) -> None:
        for n in nodes:
            self.upsert_node(n)
        for e in edges:
            self.add_edge(e)

    def load(self, start: str) -> tuple[dict[str, Node], list[Edge]]:
        return self.nodes, list(self.edges.values())


class PostgresGraph:
    def __init__(self, repo):
        self.repo = repo

    def save(self, nodes: list[Node], edges: list[Edge]) -> None:
        """Grava em lote, numa transação (executemany usa pipeline: poucas idas ao banco)."""
        from psycopg.types.json import Jsonb

        with self.repo._conn() as c, c.cursor() as cur:
            if nodes:
                cur.executemany(
                    """INSERT INTO graph_node(id, kind, label, reviewed_on, changed_on, valid_until, ref)
                       VALUES (%s, %s, %s, %s, %s, %s, %s)
                       ON CONFLICT (id) DO UPDATE SET label = excluded.label, reviewed_on = excluded.reviewed_on,
                           changed_on = excluded.changed_on, valid_until = excluded.valid_until, ref = excluded.ref""",
                    [(n.id, n.kind, n.label, n.reviewed_on, n.changed_on, n.valid_until, Jsonb(n.ref)) for n in nodes])
            if edges:
                cur.executemany(
                    """INSERT INTO graph_edge(source_id, target_id, relation, method, status)
                       VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING""",
                    [(e.source_id, e.target_id, e.relation, e.method, e.status) for e in edges])

    def load(self, start: str) -> tuple[dict[str, Node], list[Edge]]:
        """Carrega só o subgrafo alcançável a partir de `start` (CTE recursiva; UNION evita ciclos)."""
        with self.repo._conn() as c:
            ids = [r["id"] for r in c.execute(
                """WITH RECURSIVE reach(id) AS (
                       SELECT id FROM graph_node WHERE id = %s
                       UNION
                       SELECT e.target_id FROM graph_edge e JOIN reach r ON e.source_id = r.id
                       WHERE e.status = 'confirmed')
                   SELECT id FROM reach""", (start,)).fetchall()]
            edges = [Edge(r["source_id"], r["target_id"], r["relation"], r["method"], r["status"])
                     for r in c.execute("SELECT * FROM graph_edge WHERE source_id = ANY(%s)", (ids,)).fetchall()]
            wanted = list(set(ids) | {e.target_id for e in edges})
            nodes = {r["id"]: Node(r["id"], r["label"], r["reviewed_on"], r["changed_on"], r["valid_until"], r["ref"])
                     for r in c.execute("SELECT * FROM graph_node WHERE id = ANY(%s)", (wanted,)).fetchall()}
        return nodes, edges


def sync_contract(graph, repo, external_id: str) -> int:
    """Projeta contrato -> versões -> documento -> trechos no grafo, usando os IDs já existentes.

    O contrato depende das versões, que dependem do documento, que depende dos trechos: as arestas
    vão do trecho para o contrato, para que o impacto suba até ele.
    """
    bundle = repo.get_contract_bundle(external_id)
    if bundle is None:
        return 0
    nodes: list[Node] = []
    edges: list[Edge] = []
    contract_node = f"contract:{external_id}"
    nodes.append(Node(contract_node, external_id, ref={"contract_id": bundle.contract.id}))
    for v in bundle.versions:
        doc = bundle.documents[v.document_id]
        version_node = f"version:{v.id}"
        doc_node = f"document:{doc.id}"
        nodes.append(Node(version_node, f"{external_id} v{v.version_number}", ref={"version_id": v.id}))
        nodes.append(Node(doc_node, doc.original_filename,
                               ref={"document_id": doc.id, "sha256": doc.sha256, "storage_key": doc.storage_key}))
        relation = "current_version" if v.id == bundle.contract.current_version_id else "version"
        edges.append(Edge(version_node, contract_node, relation))
        edges.append(Edge(doc_node, version_node, "content_of"))
        for ch in repo.list_chunks(doc.id):
            chunk_node = f"chunk:{ch.id}"
            nodes.append(Node(chunk_node, ch.text[:80],
                                   ref={"chunk_id": ch.id, "document_id": doc.id, "page": ch.page,
                                        "ordinal": ch.ordinal}))
            edges.append(Edge(chunk_node, doc_node, "excerpt_of"))
    graph.save(nodes, edges)
    return len(nodes)
