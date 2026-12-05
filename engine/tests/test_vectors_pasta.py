import os
import tempfile
import unittest

from lcb.index.vectors import InMemoryVectorStore, QdrantVectorStore, make_qdrant_client, point_id


def _p(doc_id, ordinal, pasta, vec=(1.0, 0.0, 0.0), **extra):
    payload = {"doc_id": doc_id, "texto": f"{doc_id} trecho {ordinal}", "local": f"cl. {ordinal}", **extra}
    if pasta is not None:
        payload["pasta"] = pasta
    return (point_id(doc_id, ordinal), list(vec), payload)


class Casos:
    def store(self):
        raise NotImplementedError

    def setUp(self):
        self.s = self.store()
        self.s.ensure_collection(3)

    def test_filtra_por_pasta(self):
        self.s.replace_doc("C1", [_p("C1", 0, "ALFA")])
        self.s.replace_doc("E4", [_p("E4", 0, "BETA")])
        hits = self.s.search_por_pastas([1.0, 0.0, 0.0], ["ALFA"], 10)
        self.assertEqual([h[2]["pasta"] for h in hits], ["ALFA"])

    def test_sem_pasta_nao_aparece(self):
        self.s.replace_doc("X", [_p("X", 0, None)])
        self.s.replace_doc("C1", [_p("C1", 0, "ALFA")])
        hits = self.s.search_por_pastas([1.0, 0.0, 0.0], ["ALFA", "BETA"], 10)
        self.assertEqual([h[2]["doc_id"] for h in hits], ["C1"])

    def test_lista_vazia_nada(self):
        self.s.replace_doc("C1", [_p("C1", 0, "ALFA")])
        self.assertEqual(self.s.search_por_pastas([1.0, 0.0, 0.0], [], 10), [])

    def test_replace_doc_sem_sobras(self):
        self.s.replace_doc("C1", [_p("C1", i, "ALFA") for i in range(3)])
        self.s.replace_doc("C1", [_p("C1", 0, "ALFA")])
        self.assertEqual(self.s.count(), 1)

    def test_payload_volta(self):
        self.s.replace_doc("C1", [_p("C1", 0, "ALFA")])
        _, _, payload = self.s.search_por_pastas([1.0, 0.0, 0.0], ["ALFA"], 1)[0]
        self.assertEqual(payload["texto"], "C1 trecho 0")
        self.assertEqual(payload["local"], "cl. 0")


class TestMemoria(Casos, unittest.TestCase):
    def store(self):
        return InMemoryVectorStore()


class TestQdrantMemoria(Casos, unittest.TestCase):
    def store(self):
        return QdrantVectorStore(":memory:", "t")


class TestIds(unittest.TestCase):
    def test_point_id_estavel(self):
        self.assertEqual(point_id("C1", 0), point_id("C1", 0))
        self.assertNotEqual(point_id("C1", 0), point_id("C1", 1))

    def test_make_client_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = make_qdrant_client("path:" + tmp)
            client.close()
            self.assertTrue(os.listdir(tmp))


if __name__ == "__main__":
    unittest.main()
