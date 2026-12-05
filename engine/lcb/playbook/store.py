"""Registros somente de acréscimo: o estado é o último de cada (tipo, chave) e o log é a auditoria."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from lcb.playbook.rules import State

KINDS = ("client", "contract", "position", "norm", "exception", "reading", "request", "alert")


class InMemoryPlaybook:
    def __init__(self) -> None:
        self.records: list[dict[str, Any]] = []

    def append(self, kind: str, key: str, data: dict, actor: str, action: str) -> None:
        self.append_many([(kind, key, data, actor, action)])

    def append_many(self, rows: list[tuple]) -> None:
        now = datetime.now(timezone.utc).isoformat()
        self.records += [{"kind": k, "key": key, "data": data, "actor": actor, "action": action, "at": now}
                         for k, key, data, actor, action in rows]

    def history(self) -> list[dict]:
        return list(self.records)

    def state(self) -> State:
        out: State = {k: {} for k in KINDS}
        for r in self.history():
            out[r["kind"]][r["key"]] = r["data"]
        return out


class PostgresPlaybook(InMemoryPlaybook):
    def __init__(self, repo):
        self.repo = repo

    def append_many(self, rows) -> None:
        from psycopg.types.json import Jsonb

        with self.repo._conn() as c, c.cursor() as cur:
            cur.executemany("INSERT INTO playbook_record(kind, key, data, actor, action) VALUES (%s, %s, %s, %s, %s)",
                            [(k, key, Jsonb(data), actor, action) for k, key, data, actor, action in rows])

    def history(self) -> list[dict]:
        with self.repo._conn() as c:
            rows = c.execute(
                "SELECT kind, key, data, actor, action, created_at FROM playbook_record ORDER BY id").fetchall()
        return [{**{k: r[k] for k in ("kind", "key", "data", "actor", "action")}, "at": r["created_at"].isoformat()}
                for r in rows]
