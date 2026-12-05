"""Gabarito: grade e alertas do protótipo Spinal na data 05/12/2026 (dados fictícios)."""
import tempfile
import unittest
from datetime import date

from fastapi.testclient import TestClient

from lcb.api.app import create_app
from lcb.auth.policy import User
from lcb.auth.tokens import DevVerifier
from lcb.auth.users import InMemoryUsers
from lcb.config import Settings
from lcb.graph.store import InMemoryGraph
from lcb.playbook import rules
from lcb.playbook.sample import CONTRACTS, seed_playbook
from lcb.playbook.store import InMemoryPlaybook
from lcb.services import build_services
from tests.test_auth_api import SECRET, token

TODAY = date(2026, 12, 5)
# O=conforme C=coberto U=sem cobertura S=fonte superada M=não localizado (colunas P1..P6)
GOLDEN = {"C1": "CSSSOO", "C2": "OCUMUO", "C3": "USSUCO", "C4": "CSSUOO", "C5": "OUUMOU", "C6": "USSSUO",
          "B1": "CSSSOO", "B2": "OUUMUO", "B3": "USSSOO", "G1": "OSSSOO", "G2": "UUSMUU"}
CODE = {rules.OK: "O", rules.COVERED: "C", rules.UNCOVERED: "U", rules.STALE: "S", rules.MISSING: "M"}


def fresh():
    store = InMemoryPlaybook()
    seed_playbook(store)
    return store


class GoldenTest(unittest.TestCase):
    def setUp(self):
        self.state = fresh().state()

    def test_all_66_cells(self):
        for contract, expected in GOLDEN.items():
            got = "".join(CODE[rules.cell(self.state, contract, f"P{i}", TODAY)["status"]] for i in range(1, 7))
            self.assertEqual(got, expected, contract)

    def test_summary(self):
        s = rules.summary(self.state, TODAY)
        self.assertEqual(s["cells"], {rules.OK: 19, rules.COVERED: 5, rules.UNCOVERED: 18, rules.STALE: 20,
                                      rules.MISSING: 4})
        self.assertEqual((s["contracts"], s["clients"], s["annual_value"], s["clauses_to_review"], s["alerts"]),
                         (11, 3, 13_130_000, 29, 6))

    def test_alert_priorities(self):
        got = {a["id"]: a["priority"] for a in rules.alerts(self.state, TODAY)}
        self.assertEqual(got, {"vigencia:P2": 23.6, "vigencia:P3": 23.6, "vigencia:P4": 4.2,
                               "vencimento:E1": 1.8, "reconfirmar:E3": 1.2, "expirada:E5": 1.2})

    def test_exception_respects_scope_client_and_expiry(self):
        self.assertEqual(rules.cell(self.state, "C1", "P1", date(2027, 1, 1))["status"], rules.UNCOVERED)
        self.assertEqual(rules.cell(self.state, "C6", "P1", TODAY)["exceptions"], [])
        self.assertEqual(rules.cell(self.state, "B3", "P1", TODAY)["exceptions"], [])


class PlaybookApiTest(unittest.TestCase):
    def setUp(self):
        every = frozenset(CONTRACTS)
        users = [User(1, "socia@example.com", "Sócia", "socio", every),
                 User(2, "adv@example.com", "Adv", "advogado", frozenset({"C1", "C6"})),
                 User(3, "est@example.com", "Est", "estagiario", every),
                 User(4, "adm@example.com", "Adm", "admin", every)]
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        app = create_app(build_services(Settings(local_dir=tmp.name)), InMemoryUsers(users), InMemoryGraph(),
                         DevVerifier(SECRET), playbook=fresh())
        self.client = TestClient(app)

    def call(self, who, method, url, **kw):
        headers = {"Authorization": f"Bearer {token(who + '@example.com')}"}
        return self.client.request(method, "/playbook" + url, headers=headers, **kw)

    def test_folder_and_profile_filters(self):
        self.assertEqual(sorted(self.call("adv", "GET", "/grid").json()["contracts"]), ["C1", "C6"])
        seen = {e["id"] for e in self.call("adv", "GET", "/exceptions").json()}
        self.assertTrue(seen <= {"E1", "E3", "E5"}, seen)  # nada da Beta, nem a E2 presa ao C3
        intern = self.call("est", "GET", "/grid").json()
        self.assertNotIn("annual_value", intern["contracts"]["C1"])
        self.assertTrue(all(not c["exceptions"] for c in intern["cells"]))
        for url in ("/exceptions", "/alerts", "/audit", "/requests"):
            self.assertEqual(self.call("est", "GET", url).status_code, 403, url)
        self.assertEqual(self.call("adm", "GET", "/grid").status_code, 403)

    def test_forward_approve_creates_exception_and_audit(self):
        body = {"contract": "C6", "position": "P1", "note": "cliente insiste"}
        self.assertEqual(self.call("adv", "POST", "/requests", json={**body, "contract": "C5"}).status_code, 404)
        rid = self.call("adv", "POST", "/requests", json=body).json()["id"]
        self.assertEqual(self.call("adv", "POST", "/requests", json=body).status_code, 409)
        decision = {"decision": "aprovar", "note": "só neste contrato"}
        url = f"/requests/{rid}/decision"
        self.assertEqual(self.call("adv", "POST", url, json=decision).status_code, 403)
        self.assertEqual(self.call("socia", "POST", url, json=decision).status_code, 200)
        self.assertEqual(self.call("socia", "POST", url, json=decision).status_code, 409)
        cells = self.call("adv", "GET", "/grid").json()["cells"]
        cell = next(c for c in cells if (c["contract"], c["position"]) == ("C6", "P1"))
        self.assertEqual(cell["status"], rules.COVERED)
        actions = [a["action"] for a in self.call("socia", "GET", "/audit").json()]
        self.assertIn("exceção criada pela aprovação", actions)

    def test_pending_reading_cannot_be_forwarded(self):
        r = self.call("socia", "POST", "/requests", json={"contract": "C3", "position": "P4"})
        self.assertEqual(r.status_code, 409)

    def test_review_norm_and_feedback(self):
        def ids():
            return [a["id"] for a in self.call("socia", "GET", "/alerts").json()]

        self.assertEqual(self.call("socia", "POST", "/positions/P2/review", json={"note": "ajustada"}).status_code, 200)
        self.assertNotIn("vigencia:P2", ids())
        norm = {"name": "Lei simulada 1/2026", "provisions": ["CC arts. 402-403"],
                "published": date.today().isoformat()}
        self.assertEqual(self.call("adv", "POST", "/norms", json=norm).status_code, 403)
        self.assertEqual(self.call("socia", "POST", "/norms", json=norm).status_code, 201)
        # revisão no mesmo dia da publicação já considera a norma; as anteriores ficam superadas
        done = self.call("socia", "POST", "/alerts/vigencia:P3/feedback", json={"feedback": "resolvido"})
        self.assertEqual(done.status_code, 200)
        self.assertNotIn("vigencia:P3", ids())


if __name__ == "__main__":
    unittest.main()
