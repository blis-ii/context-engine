import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lcb.config import load_env_files


class LoadEnvFilesTest(unittest.TestCase):
    def _write(self, d: str, name: str, text: str) -> str:
        p = Path(d) / name
        p.write_text(text, encoding="utf-8")
        return str(p)

    def test_first_file_wins_and_missing_files_are_ignored(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {}, clear=True):
            local = self._write(d, ".env.local", "DATABASE_URL=neon\n")
            base = self._write(d, ".env", "DATABASE_URL=docker\nLCB_REPO=postgres\n")
            load_env_files((str(Path(d) / "nao-existe"), local, base))
            self.assertEqual(os.environ["DATABASE_URL"], "neon")
            self.assertEqual(os.environ["LCB_REPO"], "postgres")

    def test_process_environment_is_never_overridden(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"DATABASE_URL": "processo"}, clear=True):
            local = self._write(d, ".env.local", 'DATABASE_URL="neon"\n')
            load_env_files((local,))
            self.assertEqual(os.environ["DATABASE_URL"], "processo")


if __name__ == "__main__":
    unittest.main()
