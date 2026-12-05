from __future__ import annotations

import threading
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from lcb.domain import (
    Approval, Authority, Chunk, Client, Contract, ContractBundle, ContractVersion,
    Document, Person, Source,
)

SCHEMA_PATH = Path(__file__).resolve().parents[2] / "db" / "schema.sql"


def _uuids(ids: list[str]) -> list[uuid.UUID]:
    return [uuid.UUID(i) for i in ids]


def _s(value: Any) -> str | None:
    return None if value is None else str(value)


def _chunk(r: dict) -> Chunk:
    return Chunk(str(r["id"]), str(r["document_id"]), r["ordinal"], r["page"], r["block_type"], r["text"])


def _doc(r: dict) -> Document:
    return Document(str(r["id"]), r["sha256"], r["storage_key"], r["mime_type"],
                    r["original_filename"], r["size_bytes"], r["extracted_fields"] or {})


class PostgresRepository:
    """Repositório PostgreSQL com uma conexão reaproveitada entre operações.

    Abrir conexão a um banco remoto (ex.: Neon) custa segundos (TLS + auth), então a
    conexão é aberta uma vez e reutilizada. Cada operação continua sendo sua própria
    transação: commit ao final, rollback se houver exceção. Se a conexão cair (ex.: o
    Neon suspende o compute ocioso), a próxima operação reconecta.
    """

    def __init__(self, dsn: str):
        if not dsn:
            raise ValueError("DATABASE_URL não configurada")
        self.dsn = dsn
        self._connection = None
        self._lock = threading.RLock()  # a API atende em várias threads com uma só conexão

    def _get_connection(self):
        c = self._connection
        if c is None or c.closed or c.broken:
            import psycopg
            from psycopg.rows import dict_row

            self._connection = c = psycopg.connect(self.dsn, row_factory=dict_row, autocommit=True)
        return c

    @contextmanager
    def _conn(self):
        with self._lock:
            c = self._get_connection()
            with c.transaction():
                yield c

    def close(self) -> None:
        if self._connection is not None and not self._connection.closed:
            self._connection.close()
        self._connection = None

    def init_schema(self) -> None:
        with self._conn() as c:
            for name in ("schema.sql", "graph.sql", "fontes.sql", "playbook.sql", "auth.sql"):
                c.execute(SCHEMA_PATH.with_name(name).read_text(encoding="utf-8"))

    def save_client(self, client: Client) -> None:
        with self._conn() as c:
            c.execute("INSERT INTO client(id, name) VALUES (%s, %s) ON CONFLICT (id) DO NOTHING",
                      (client.id, client.name))

    def save_person(self, p: Person) -> None:
        with self._conn() as c:
            c.execute("INSERT INTO person(id, name, role_title) VALUES (%s, %s, %s) ON CONFLICT (id) DO NOTHING",
                      (p.id, p.name, p.role_title))

    def save_authority(self, a: Authority) -> None:
        with self._conn() as c:
            c.execute(
                """INSERT INTO approval_authority(person_id, contract_type, max_value, currency, valid_from, valid_until)
                   SELECT %s::uuid, %s::text, %s::numeric, %s::text, %s::date, %s::date
                   WHERE NOT EXISTS (SELECT 1 FROM approval_authority WHERE person_id = %s::uuid
                                     AND contract_type = %s::text AND valid_from = %s::date)""",
                (a.person_id, a.contract_type, a.max_value, a.currency, a.valid_from, a.valid_until,
                 a.person_id, a.contract_type, a.valid_from))

    def save_document(self, d: Document) -> tuple[Document, bool]:
        from psycopg.types.json import Jsonb

        with self._conn() as c:
            row = c.execute(
                """INSERT INTO document(id, sha256, storage_key, mime_type, original_filename, size_bytes, extracted_fields)
                   VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (sha256) DO NOTHING RETURNING id""",
                (d.id, d.sha256, d.storage_key, d.mime_type, d.original_filename, d.size_bytes,
                 Jsonb(d.extracted_fields))).fetchone()
            if row is not None:
                return d, True
            existing = c.execute("SELECT * FROM document WHERE sha256 = %s", (d.sha256,)).fetchone()
            return _doc(existing), False

    def get_document(self, document_id: str) -> Document | None:
        with self._conn() as c:
            r = c.execute("SELECT * FROM document WHERE id = %s", (document_id,)).fetchone()
            return _doc(r) if r else None

    def save_source(self, s: Source) -> None:
        with self._conn() as c:
            c.execute("""INSERT INTO source(id, source_type, reference, document_id) VALUES (%s, %s, %s, %s)
                         ON CONFLICT (id) DO NOTHING""", (s.id, s.source_type, s.reference, s.document_id))

    def save_contract(self, k: Contract) -> None:
        with self._conn() as c:
            c.execute("""INSERT INTO contract(id, external_id, client_id, contract_type) VALUES (%s, %s, %s, %s)
                         ON CONFLICT (id) DO NOTHING""", (k.id, k.external_id, k.client_id, k.contract_type))

    def save_contract_version(self, v: ContractVersion) -> None:
        with self._conn() as c:
            c.execute("""INSERT INTO contract_version(id, contract_id, version_number, document_id, value_amount, value_currency)
                         VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING""",
                      (v.id, v.contract_id, v.version_number, v.document_id, v.value_amount, v.value_currency))

    def set_current_version(self, contract_id: str, version_id: str) -> None:
        with self._conn() as c:
            c.execute("UPDATE contract SET current_version_id = %s WHERE id = %s", (version_id, contract_id))

    def save_approval(self, a: Approval) -> None:
        with self._conn() as c:
            c.execute("""INSERT INTO approval(id, contract_version_id, person_id, approval_date, approval_status,
                                              approved_document_sha256, source_id)
                         VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING""",
                      (a.id, a.contract_version_id, a.person_id, a.approval_date, a.status,
                       a.approved_document_sha256, a.source_id))

    def save_chunks(self, chunks: list[Chunk]) -> None:
        if not chunks:
            return
        with self._conn() as c:
            with c.cursor() as cur:
                cur.executemany(
                    """INSERT INTO document_chunk(id, document_id, ordinal, page, block_type, text)
                       VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (document_id, ordinal) DO NOTHING""",
                    [(k.id, k.document_id, k.ordinal, k.page, k.block_type, k.text) for k in chunks])

    def list_chunks(self, document_id: str) -> list[Chunk]:
        with self._conn() as c:
            rows = c.execute("SELECT * FROM document_chunk WHERE document_id = %s ORDER BY ordinal",
                             (document_id,)).fetchall()
            return [_chunk(r) for r in rows]

    def get_chunks(self, chunk_ids: list[str]) -> list[Chunk]:
        if not chunk_ids:
            return []
        with self._conn() as c:
            rows = c.execute("SELECT * FROM document_chunk WHERE id = ANY(%s::uuid[])", (_uuids(chunk_ids),)).fetchall()
        by_id = {str(r["id"]): _chunk(r) for r in rows}
        return [by_id[i] for i in chunk_ids if i in by_id]

    def search_chunks_text(self, document_ids: list[str], query: str, limit: int) -> list[tuple[Chunk, float]]:
        if not document_ids or not query.strip():
            return []
        with self._conn() as c:
            rows = c.execute(
                """SELECT *, ts_rank(to_tsvector('portuguese', text), websearch_to_tsquery('portuguese', %s)) AS score
                   FROM document_chunk
                   WHERE document_id = ANY(%s::uuid[])
                     AND to_tsvector('portuguese', text) @@ websearch_to_tsquery('portuguese', %s)
                   ORDER BY score DESC LIMIT %s""",
                (query, _uuids(document_ids), query, limit)).fetchall()
        return [(_chunk(r), float(r["score"])) for r in rows]

    def get_contract_bundle(self, external_id: str) -> ContractBundle | None:
        with self._conn() as c:
            r = c.execute("SELECT * FROM contract WHERE external_id = %s", (external_id,)).fetchone()
            if r is None:
                return None
            contract = Contract(str(r["id"]), r["external_id"], str(r["client_id"]), r["contract_type"],
                                _s(r["current_version_id"]))
            vrows = c.execute("SELECT * FROM contract_version WHERE contract_id = %s ORDER BY version_number",
                              (r["id"],)).fetchall()
            versions = [ContractVersion(str(v["id"]), str(v["contract_id"]), v["version_number"],
                                        str(v["document_id"]), v["value_amount"], v["value_currency"]) for v in vrows]
            doc_ids = [v.document_id for v in versions]
            docs = {str(d["id"]): _doc(d) for d in c.execute(
                "SELECT * FROM document WHERE id = ANY(%s::uuid[])", (_uuids(doc_ids),)).fetchall()} if doc_ids else {}
            arows = c.execute(
                """SELECT a.* FROM approval a JOIN contract_version v ON v.id = a.contract_version_id
                   WHERE v.contract_id = %s ORDER BY a.approval_date""", (r["id"],)).fetchall()
            approvals = [Approval(str(a["id"]), str(a["contract_version_id"]), str(a["person_id"]),
                                  a["approval_date"], a["approval_status"], a["approved_document_sha256"],
                                  _s(a["source_id"])) for a in arows]
            pids = list({a.person_id for a in approvals})
            sids = list({a.source_id for a in approvals if a.source_id})
            people = {str(p["id"]): Person(str(p["id"]), p["name"], p["role_title"] or "") for p in c.execute(
                "SELECT * FROM person WHERE id = ANY(%s::uuid[])", (_uuids(pids),)).fetchall()} if pids else {}
            sources = {str(s["id"]): Source(str(s["id"]), s["source_type"], s["reference"], _s(s["document_id"]))
                       for s in c.execute("SELECT * FROM source WHERE id = ANY(%s::uuid[])", (_uuids(sids),)).fetchall()
                       } if sids else {}
            auths = [Authority(str(x["person_id"]), x["contract_type"], x["max_value"], x["valid_from"],
                               x["valid_until"], x["currency"]) for x in c.execute(
                "SELECT * FROM approval_authority WHERE person_id = ANY(%s::uuid[])", (_uuids(pids),)).fetchall()
                     ] if pids else []
        return ContractBundle(contract, versions, docs, approvals, sources, people, auths)

    def save_validation_run(self, contract_id: str, result: dict[str, Any], rule_set_version: str) -> None:
        from psycopg.types.json import Jsonb

        with self._conn() as c:
            c.execute(
                """INSERT INTO validation_run(contract_id, evaluated_at, status, reason_codes, result, rule_set_version)
                   VALUES (%s, %s, %s, %s, %s, %s)""",
                (contract_id, result["evaluated_at"], result["status"], result["reason_codes"],
                 Jsonb(result), rule_set_version))
