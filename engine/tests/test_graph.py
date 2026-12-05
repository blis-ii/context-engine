import unittest
from datetime import date

from lcb.config import Settings
from lcb.graph.core import SUGGESTED, Edge, Node, dependents, impact
from lcb.graph.sample import seed_graph
from lcb.graph.store import InMemoryGraph, sync_contract
from lcb.sample_data import seed
from lcb.services import build_services

TODAY = date(2026, 12, 5)


class GraphRulesTest(unittest.TestCase):
    def test_ai_never_confirms(self):
        with self.assertRaises(ValueError):
            Edge("a:1", "b:1", "x", "ai")

    def test_cycle_terminates_and_paths_are_shortest(self):
        edges = [Edge("a:1", "b:1", "r"), Edge("b:1", "c:1", "r"), Edge("c:1", "a:1", "r"), Edge("a:1", "c:1", "r")]
        self.assertEqual(dependents(edges, "a:1"), {"b:1": ["a:1", "b:1"], "c:1": ["a:1", "c:1"]})

    def test_flags_and_suggestions(self):
        nodes = {n.id: n for n in [
            Node("law:x", "lei", changed_on=date(2024, 7, 1)),
            Node("position:old", "velha", reviewed_on=date(2023, 1, 1)),
            Node("position:new", "nova", reviewed_on=date(2025, 1, 1)),
            Node("position:none", "sem revisão"),
            Node("exception:e", "vencida", reviewed_on=date(2025, 1, 1), valid_until=date(2025, 6, 30)),
            Node("position:maybe", "sugerida"),
        ]}
        edges = [Edge("law:x", i, "r") for i in ("position:old", "position:new", "position:none", "exception:e")]
        edges.append(Edge("law:x", "position:maybe", "r", "ai", SUGGESTED))
        out = impact(nodes, edges, "law:x", TODAY)
        flags = {d["id"]: d["flags"] for d in out["dependents"]}
        self.assertEqual(flags["position:old"], ["STALE_AFTER_CHANGE"])
        self.assertEqual(flags["position:new"], [])
        self.assertEqual(flags["position:none"], ["NEVER_REVIEWED"])
        self.assertEqual(flags["exception:e"], ["EXPIRED"])
        self.assertNotIn("position:maybe", flags)
        self.assertEqual(out["suggested_unconfirmed"][0]["target"], "position:maybe")


class GraphSyncTest(unittest.TestCase):
    def test_chunk_reaches_contract_and_law_reaches_contract(self):
        services = build_services(Settings(local_dir=self.tmp, vectors="none"))
        seed(services)
        graph = InMemoryGraph()
        sync_contract(graph, services.repo, "CTR-001")
        chunk = next(i for i in graph.nodes if i.startswith("chunk:"))
        nodes, edges = graph.load(chunk)
        self.assertIn("contract:CTR-001", dependents(edges, chunk))
        seed_graph(graph, ["CTR-001"])
        nodes, edges = graph.load("law:demo-juros")
        ids = [d["id"] for d in impact(nodes, edges, "law:demo-juros", TODAY)["dependents"]]
        self.assertIn("contract:CTR-001", ids)

    def setUp(self):
        import tempfile

        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp = d.name


if __name__ == "__main__":
    unittest.main()
