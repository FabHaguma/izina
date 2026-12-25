import hashlib
import json
import sqlite3
import unittest
from contextlib import closing, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import dictionary


class LedgerTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        self.base = dictionary.validate([("Mugisha", 3, 6), ("Munezé", 1, 1)])
        self.history = [
            {"id": "a", "changes": [[" MUGISHA ", 2], ["Muneze\u0301", 3], ["Kiza", 1]]},
            {"id": "b", "changes": [["kiza", 2], ["WA", 4], ["Muneze", 1]]},
        ]

    def snapshot(self):
        return {p.name: p.read_bytes() for p in self.data.iterdir()}

    def test_rebuild_replays_history_once_and_keeps_originals(self):
        self.assertEqual(dictionary.load_imports(self.data), [])
        dictionary.build(self.base, self.data, write_csv=True)
        (self.data / "additions.txt").write_text("Wa\nNtwari\n", encoding="utf-8")
        merged = dictionary.build(self.base, self.data, imports=self.history)
        self.assertEqual(merged, [
            ("Kiza", 3, 3), ("Mugisha", 5, 8), ("Muneze", 1, 1), ("Munezé", 4, 4),
            ("Ntwari", 0, 0), ("Wa", 4, 4),
        ])
        self.assertEqual(dictionary.load_imports(self.data), self.history)
        self.assertEqual(dictionary.load_csv(self.data / "names.csv"), self.base)
        saved = self.snapshot()
        self.assertIn(b"Wa,Under four letters", saved["review.csv"])
        self.assertIn(b"name,observed,reported\nKiza,3,3\n", saved["izina.csv"])
        self.assertIn(b"Mugisha,5,8\n", saved["izina.csv"])
        self.assertIn(b"Kiza\n", saved["izina.txt"])
        self.assertEqual(json.loads(saved["izina.json"]), [e._asdict() for e in merged])
        with closing(sqlite3.connect(self.data / "izina.sqlite")) as db:
            self.assertEqual(db.execute("SELECT name, observed, reported FROM names "
                                        "ORDER BY name").fetchall(), merged)
        with patch.object(dictionary, "DATA", self.data), patch("sys.argv", ["dictionary.py"]), \
                redirect_stdout(StringIO()):
            dictionary.main()
        self.assertEqual(self.snapshot(), saved)

    def test_bad_history_never_overwrites_exports(self):
        dictionary.build(self.base, self.data, imports=self.history)
        saved = self.snapshot()
        for change in [["Wa", 0], ["Wa", -1], ["Wa", True], ["Wa", "3"], ["Wa", 2.5],
                       ["Wa", 2**53 - 1], ["Wa", 2**53], ["Two Names", 1], [None, 1], ["Wa"]]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                dictionary.build(self.base, self.data, imports=[{"changes": [change]}])
        self.assertEqual(self.snapshot(), saved)
        for invalid in ("{", "{}", "[{}]"):
            (self.data / "imports.json").write_text(invalid)
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                dictionary.build(self.base, self.data)

    def test_locked_output_or_ledger_rolls_back_every_replacement(self):
        dictionary.build(self.base, self.data, write_csv=True, imports=self.history[:1])
        (self.data / "izina.csv").unlink()  # Also check rollback of a newly created file.
        saved = self.snapshot()
        replace = Path.replace
        for locked in ("izina.sqlite", "imports.json"):
            def fail_if_locked(source, target):
                if target == self.data / locked:
                    raise PermissionError(locked)
                return replace(source, target)

            with self.subTest(locked=locked), patch.object(Path, "replace", fail_if_locked):
                with self.assertRaises(PermissionError):
                    dictionary.build(self.base, self.data, imports=self.history)
                self.assertEqual(self.snapshot(), saved)

    def test_workbook_fingerprint_and_replacement_guard(self):
        path = self.data / "source.xlsx"
        path.write_bytes(b"test workbook")
        with patch.object(dictionary, "DATA", self.data), \
                patch("sys.argv", ["dictionary.py", "--import-xlsx", str(path)]), \
                patch.object(dictionary, "import_xlsx", return_value=self.base), \
                redirect_stdout(StringIO()):
            dictionary.main()
        expected = hashlib.sha256(path.read_bytes()).hexdigest() + "\n"
        self.assertEqual((self.data / "source.sha256").read_bytes(), expected.encode())
        dictionary.build(self.base, self.data, imports=self.history)
        saved = self.snapshot()
        with self.assertRaisesRegex(ValueError, "--import-xlsx"):
            dictionary.build(self.base, self.data, write_csv=True, source_hash="a" * 64)
        self.assertEqual(self.snapshot(), saved)
