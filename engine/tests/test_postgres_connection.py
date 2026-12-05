"""Reuso de conexão do PostgresRepository, sem banco real (psycopg.connect simulado)."""
import contextlib
import unittest
from unittest import mock

from lcb.domain import Client, Person
from lcb.storage.postgres import PostgresRepository


class FakeConnection:
    def __init__(self):
        self.closed = False
        self.broken = False
        self.executed: list[str] = []
        self.commits = 0
        self.rollbacks = 0

    def execute(self, sql, params=None):
        self.executed.append(sql)
        return mock.MagicMock()

    @contextlib.contextmanager
    def transaction(self):
        try:
            yield
        except BaseException:
            self.rollbacks += 1
            raise
        else:
            self.commits += 1

    def close(self):
        self.closed = True


class PostgresConnectionReuseTest(unittest.TestCase):
    def setUp(self):
        self.created: list[FakeConnection] = []

        def fake_connect(*args, **kwargs):
            c = FakeConnection()
            self.created.append(c)
            return c

        patcher = mock.patch("psycopg.connect", side_effect=fake_connect)
        self.connect = patcher.start()
        self.addCleanup(patcher.stop)
        self.repo = PostgresRepository("postgresql://fake")

    def test_operations_share_one_connection_each_in_own_transaction(self):
        self.repo.save_client(Client("00000000-0000-0000-0000-000000000001", "A"))
        self.repo.save_person(Person("00000000-0000-0000-0000-000000000002", "B", "sócio"))
        self.assertEqual(self.connect.call_count, 1)
        self.assertEqual(self.created[0].commits, 2)
        self.assertEqual(self.connect.call_args.kwargs.get("autocommit"), True)

    def test_failed_operation_rolls_back_and_connection_is_reused(self):
        conn = self.repo._get_connection()
        with self.assertRaises(RuntimeError):
            with self.repo._conn():
                raise RuntimeError("falha na operação")
        self.assertEqual(conn.rollbacks, 1)
        self.repo.save_client(Client("00000000-0000-0000-0000-000000000001", "A"))
        self.assertEqual(self.connect.call_count, 1)

    def test_reconnects_when_connection_is_broken_or_closed(self):
        self.repo.save_client(Client("00000000-0000-0000-0000-000000000001", "A"))
        self.created[0].broken = True
        self.repo.save_client(Client("00000000-0000-0000-0000-000000000001", "A"))
        self.assertEqual(self.connect.call_count, 2)
        self.created[1].closed = True
        self.repo.save_client(Client("00000000-0000-0000-0000-000000000001", "A"))
        self.assertEqual(self.connect.call_count, 3)

    def test_close_releases_connection(self):
        self.repo.save_client(Client("00000000-0000-0000-0000-000000000001", "A"))
        self.repo.close()
        self.assertTrue(self.created[0].closed)
        self.repo.save_client(Client("00000000-0000-0000-0000-000000000001", "A"))
        self.assertEqual(self.connect.call_count, 2)


if __name__ == "__main__":
    unittest.main()
