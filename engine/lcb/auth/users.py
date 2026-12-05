"""Usuários e pastas (tabelas do schema `fontes`). Sem auto-cadastro: quem não está na tabela não entra."""
from __future__ import annotations

from lcb.auth.policy import User


class InMemoryUsers:
    def __init__(self, users: list[User] | None = None):
        self.users = {u.email.lower(): u for u in users or []}

    def get(self, email: str) -> User | None:
        return self.users.get(email.lower())


class PostgresUsers:
    def __init__(self, repo):
        self.repo = repo

    def get(self, email: str) -> User | None:
        # consultado a cada requisição: revogar um acesso vale imediatamente
        with self.repo._conn() as c:
            row = c.execute("SELECT id, nome, email, papel FROM fontes.pessoas WHERE lower(email) = lower(%s)",
                            (email,)).fetchone()
            if row is None:
                return None
            codes = c.execute("""SELECT k.codigo FROM fontes.contratos k
                                 JOIN fontes.acessos a ON a.pasta_id = k.pasta_id WHERE a.pessoa_id = %s""",
                              (row["id"],)).fetchall()
        return User(row["id"], row["email"], row["nome"], row["papel"], frozenset(r["codigo"] for r in codes))


# Usuários FICTÍCIOS para desenvolvimento (domínio reservado example.com, sem senha).
DEMO_USERS = [
    ("Helena (sócia, demo)", "helena@example.com", "advogado", ("demo-societario", "demo-comercial")),
    ("João (advogado, demo)", "joao@example.com", "advogado", ("demo-societario",)),
    ("Estagiária (demo)", "estagiario@example.com", "estagiario", ("demo-societario",)),
    ("Admin (demo)", "admin@example.com", "admin", ("demo-societario", "demo-comercial")),
]
DEMO_CONTRACTS = {"demo-societario": ("CTR-001", "CTR-002"), "demo-comercial": ("CTR-003", "CTR-004")}


def seed_demo_access(repo) -> None:
    with repo._conn() as c:
        folders = {}
        for name in DEMO_CONTRACTS:
            c.execute("INSERT INTO fontes.pastas(nome) VALUES (%s) ON CONFLICT (nome) DO NOTHING", (name,))
            folders[name] = c.execute("SELECT id FROM fontes.pastas WHERE nome = %s", (name,)).fetchone()["id"]
        c.execute("""INSERT INTO fontes.clientes(nome, nome_normalizado) VALUES ('Cliente Demo', 'cliente demo')
                     ON CONFLICT (nome_normalizado) DO NOTHING""")
        client = c.execute("SELECT id FROM fontes.clientes WHERE nome_normalizado = 'cliente demo'").fetchone()["id"]
        for folder, codes in DEMO_CONTRACTS.items():
            for code in codes:
                c.execute("""INSERT INTO fontes.contratos(pasta_id, cliente_id, codigo, versao_vigente, vigente_desde)
                             VALUES (%s, %s, %s, 1, now()) ON CONFLICT (codigo) DO NOTHING""",
                          (folders[folder], client, code))
        for name, email, role, own in DEMO_USERS:
            c.execute("""INSERT INTO fontes.pessoas(nome, email, papel) VALUES (%s, %s, %s)
                         ON CONFLICT (email) DO NOTHING""", (name, email, role))
            person = c.execute("SELECT id FROM fontes.pessoas WHERE email = %s", (email,)).fetchone()["id"]
            for folder in own:
                c.execute("INSERT INTO fontes.acessos(pessoa_id, pasta_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                          (person, folders[folder]))
