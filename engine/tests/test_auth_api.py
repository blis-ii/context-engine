import json
import tempfile
import time
import unittest

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from lcb.api.app import create_app
from lcb.auth.policy import User, redact_money
from lcb.auth.tokens import AuthError, DevVerifier, OidcVerifier
from lcb.auth.users import InMemoryUsers
from lcb.config import Settings
from lcb.graph.sample import seed_graph
from lcb.graph.store import InMemoryGraph
from lcb.sample_data import seed
from lcb.services import build_services

SECRET = "s" * 40
A = frozenset({"CTR-001", "CTR-002"})
USERS = [User(1, "adv@example.com", "Adv", "advogado", A),
         User(2, "est@example.com", "Est", "estagiario", A),
         User(3, "adm@example.com", "Adm", "admin", A),
         User(4, "x@example.com", "X", "desconhecido", A)]


def token(email, secret=SECRET, exp=60, aud="lcb-api"):
    return jwt.encode({"email": email, "iss": "lcb-dev", "aud": aud, "exp": int(time.time()) + exp},
                      secret, algorithm="HS256")


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        services = build_services(Settings(local_dir=cls.tmp.name, vectors="memory", embedder="hashing"))
        seed(services)
        graph = InMemoryGraph()
        seed_graph_nodes = ["CTR-001", "CTR-003"]
        from lcb.graph.core import Node
        for c in seed_graph_nodes:
            graph.upsert_node(Node(f"contract:{c}", c))
        seed_graph(graph, seed_graph_nodes)
        cls.client = TestClient(create_app(services, InMemoryUsers(USERS), graph, DevVerifier(SECRET)))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def call(self, email, method, url, **kw):
        return self.client.request(method, url, headers={"Authorization": f"Bearer {token(email)}"}, **kw)

    def ctx(self, email, contract="CTR-001"):
        return self.call(email, "POST", f"/contracts/{contract}/context",
                         json={"question": "valor do contrato", "top_k": 10})

    def test_login_is_required_and_bad_tokens_are_refused(self):
        url = "/contracts/CTR-001/validation"
        self.assertEqual(self.client.get(url).status_code, 401)
        for bad in (token("adv@example.com", secret="o" * 40), token("adv@example.com", exp=-5),
                    token("adv@example.com", aud="outra"), "lixo"):
            self.assertEqual(self.client.get(url, headers={"Authorization": f"Bearer {bad}"}).status_code, 401)
        self.assertEqual(self.call("ninguem@example.com", "GET", url).status_code, 403)

    def test_folder_hides_contract_exactly_like_a_missing_one(self):
        for email in ("adv@example.com", "adm@example.com"):
            hidden = self.call(email, "GET", "/contracts/CTR-003/validation")
            missing = self.call(email, "GET", "/contracts/CTR-999/validation")
            self.assertEqual((hidden.status_code, hidden.json()), (missing.status_code, missing.json()))
            self.assertEqual(hidden.status_code, 404)
        self.assertEqual(self.ctx("adv@example.com", "CTR-003").status_code, 404)

    def test_lawyer_sees_values_and_details(self):
        body = self.ctx("adv@example.com").json()
        self.assertIn("R$", json.dumps(body["passages"]))
        self.assertIn("checks", body["validation"])

    def test_intern_gets_no_values_names_or_evidence(self):
        body = self.ctx("est@example.com").json()
        text = json.dumps(body, ensure_ascii=False)
        self.assertTrue(body["passages"])
        for forbidden in ("R$", "Ana Souza", "checks", "evidence", "approver\""):
            self.assertNotIn(forbidden, text)

    def test_admin_and_unknown_role_get_no_text(self):
        for email in ("adm@example.com", "x@example.com"):
            body = self.ctx(email).json()
            self.assertEqual(body["passages"], [])
            self.assertIsNone(body["retrieval"]["question"])
            self.assertNotIn("checks", body["validation"])

    def test_graph_is_filtered_by_folder_and_role(self):
        url = "/graph/impact/law:demo-juros"
        adv = [d["id"] for d in self.call("adv@example.com", "GET", url).json()["dependents"]]
        self.assertIn("contract:CTR-001", adv)
        self.assertIn("exception:demo-e1", adv)
        self.assertNotIn("contract:CTR-003", adv)
        est = [d["id"] for d in self.call("est@example.com", "GET", url).json()["dependents"]]
        self.assertNotIn("exception:demo-e1", est)
        self.assertEqual(self.call("adm@example.com", "GET", url).status_code, 404)
        self.assertEqual(self.call("adv@example.com", "GET", "/graph/impact/contract:CTR-003").status_code, 404)
        chunk = self.call("adv@example.com", "GET", "/graph/impact/chunk:abc")
        self.assertEqual(chunk.status_code, 404)


class RedactionTest(unittest.TestCase):
    def test_numeric_money_forms(self):
        for text in ("R$ 80.000,00", "BRL 5.000", "R$ 2,4 milhões", "80 mil reais", "300 reais"):
            self.assertEqual(redact_money(text), "[valor restrito]", text)
        self.assertEqual(redact_money("aviso de 60 dias"), "aviso de 60 dias")


class InterruptedIngestionTest(unittest.TestCase):
    def test_reingest_completes_document_left_without_chunks(self):
        from lcb.ingestion.cdr import Block
        from lcb.ingestion.pipeline import ingest_document

        with tempfile.TemporaryDirectory() as tmp:
            s = build_services(Settings(local_dir=tmp, vectors="memory", embedder="hashing"))
            blocks = [Block(1, "paragraph", "multa de 2 por cento")]
            original = s.repo.save_chunks
            s.repo.save_chunks = lambda chunks: (_ for _ in ()).throw(KeyboardInterrupt())
            with self.assertRaises(KeyboardInterrupt):
                ingest_document(s, b"x", "a.pdf", blocks=blocks)
            s.repo.save_chunks = original
            again = ingest_document(s, b"x", "a.pdf", blocks=blocks)
            self.assertEqual(len(s.repo.list_chunks(again.document_id)), 1)
            self.assertEqual(s.vectors.count(), 1)
            ingest_document(s, b"x", "a.pdf", blocks=blocks)
            self.assertEqual(len(s.repo.list_chunks(again.document_id)), 1)


class OidcTest(unittest.TestCase):
    def setUp(self):
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        public = self.key.public_key()

        class Keys:
            def get_signing_key_from_jwt(self, _):
                return type("K", (), {"key": public})()

        self.v = OidcVerifier("https://idp.test", "lcb", "", key_client=Keys())

    def tok(self, **over):
        claims = {"iss": "https://idp.test", "aud": "lcb", "exp": int(time.time()) + 60,
                  "email": "a@example.com", "email_verified": True, **over}
        return jwt.encode(claims, self.key, algorithm="RS256")

    def test_valid_and_invalid(self):
        self.assertEqual(self.v.email(self.tok()), "a@example.com")
        for over in ({"iss": "https://outro"}, {"aud": "outra"}, {"email_verified": False}, {"exp": 1}):
            with self.assertRaises(AuthError):
                self.v.email(self.tok(**over))
        with self.assertRaises(AuthError):
            self.v.email(token("a@example.com"))  # HS256 não é aceito no modo SSO


if __name__ == "__main__":
    unittest.main()
