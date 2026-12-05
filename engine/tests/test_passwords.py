import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from lcb.api.app import create_app
from lcb.auth.passwords import InMemoryCredentials, PasswordAuth, hash_password, verify_password
from lcb.auth.policy import User
from lcb.auth.tokens import AuthError, DevVerifier
from lcb.auth.users import InMemoryUsers
from lcb.config import Settings
from lcb.graph.store import InMemoryGraph
from lcb.services import build_services
from tests.test_auth_api import SECRET, token

GOOD = "frase-de-teste-longa"
MAIL = "adv@example.com"


class PasswordTest(unittest.TestCase):
    def setUp(self):
        self.store = InMemoryCredentials()
        self.store.set(MAIL, hash_password(GOOD))
        self.auth = PasswordAuth(self.store, "p" * 40)

    def test_hash_is_salted_and_never_contains_password(self):
        a, b = hash_password(GOOD), hash_password(GOOD)
        self.assertNotEqual(a, b)
        self.assertNotIn(GOOD, a)
        self.assertTrue(verify_password(GOOD, a))
        self.assertFalse(verify_password(GOOD + "x", a))
        with self.assertRaises(ValueError):
            hash_password("curta")

    def test_lock_after_five_failures_then_release(self):
        now = datetime.now(timezone.utc)
        for _ in range(5):
            with self.assertRaises(AuthError):
                self.auth.login(MAIL, "errada-errada", now)
        with self.assertRaises(AuthError):
            self.auth.login(MAIL, GOOD, now)  # bloqueado mesmo com a senha certa
        self.assertTrue(self.auth.login(MAIL, GOOD, now + timedelta(minutes=16)))

    def test_api_login_works_alongside_the_other_mode(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        users = InMemoryUsers([User(1, MAIL, "Adv", "advogado", frozenset())])
        client = TestClient(create_app(build_services(Settings(local_dir=tmp.name)), users, InMemoryGraph(),
                                       DevVerifier(SECRET), passwords=self.auth))
        wrong = client.post("/auth/login", json={"email": MAIL, "password": "errada-errada"})
        unknown = client.post("/auth/login", json={"email": "no@example.com", "password": GOOD})
        self.assertEqual((wrong.status_code, wrong.json()), (401, unknown.json()))
        session = client.post("/auth/login", json={"email": MAIL, "password": GOOD}).json()["access_token"]
        for t in (session, token(MAIL)):
            self.assertEqual(client.get("/me", headers={"Authorization": f"Bearer {t}"}).status_code, 200)
        invalid = client.post("/auth/login", json={"email": MAIL, "password": "x" * 500})
        self.assertEqual(invalid.status_code, 422)
        self.assertNotIn("x" * 500, invalid.text)  # a senha não volta na mensagem de erro

    def test_login_route_absent_when_disabled(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        client = TestClient(create_app(build_services(Settings(local_dir=tmp.name)), InMemoryUsers([]),
                                       InMemoryGraph(), DevVerifier(SECRET)))
        self.assertEqual(client.post("/auth/login", json={}).status_code, 404)


if __name__ == "__main__":
    unittest.main()
