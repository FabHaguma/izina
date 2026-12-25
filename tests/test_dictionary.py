"""Run with python -B -m unittest discover -s tests."""

import json
import sqlite3
import unittest
from contextlib import closing
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from tools import dictionary


class DictionaryTests(unittest.TestCase):
    def test_only_listed_tokens_are_counted_across_both_columns(self):
        # Minimal Excel parts, with the worksheets in reversed order.
        workbook = BytesIO()
        rels = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
        with ZipFile(workbook, "w") as archive:
            archive.writestr("xl/workbook.xml", f"""
                <workbook xmlns:r="{rels}"><sheets>
                  <sheet name="Unique Kinyarwanda names" r:id="names"/>
                  <sheet name="All names" r:id="all"/>
                </sheets></workbook>""")
            archive.writestr("xl/_rels/workbook.xml.rels", f"""
                <Relationships>
                  <Relationship Id="names" Type="{rels}/worksheet" Target="names.xml"/>
                  <Relationship Id="all" Type="{rels}/worksheet" Target="/xl/all.xml"/>
                </Relationships>""")
            archive.writestr("xl/sharedStrings.xml", "<sst><si><t>Munezé</t></si></sst>")
            archive.writestr("xl/names.xml", """
                <worksheet><sheetData>
                  <row><c r="A1"><v>Lastname (Kinyarwanda)</v></c><c r="B1"><v>Times seen</v></c></row>
                  <row><c r="A2" t="s"><v>0</v></c><c r="B2"><v>9</v></c></row>
                </sheetData></worksheet>""")
            archive.writestr("xl/all.xml", """
                <worksheet><sheetData>
                  <row><c r="A1"><v>Firstname</v></c><c r="B1"><v>Lastname</v></c></row>
                  <row><c r="A2" t="inlineStr"><is><t>Other Muneze\u0301</t></is></c></row>
                  <row><c r="B3" t="s"><v>0</v></c></row>
                </sheetData></worksheet>""")
        self.assertEqual(dictionary.import_xlsx(workbook), [("Munezé", 2, 9)])

    def test_reject_incomplete_or_duplicate_records(self):
        for record in [("Two Words", 1, 1), ("uwimana", 3, 6), ("Mugisha", 0, 2),
                       ("Mugisha", 2, "x"), ("Mugisha", 1)]:
            with self.subTest(record=record), self.assertRaises(ValueError):
                dictionary.validate([("Uwimana", 1, 1), record])

    def test_additions_survive_import_without_overwriting_originals(self):
        entries = dictionary.validate([("Mugisha", 3, 6), ("Wa", 1, 1)])
        with TemporaryDirectory() as tmp:
            data = Path(tmp)
            (data / "additions.txt").write_text("mugisha\nUwimana\n", encoding="utf-8")
            merged = dictionary.build(entries, data, write_csv=True)
            self.assertEqual(merged, [entries[0], ("Uwimana", 0, 0), entries[1]])
            self.assertEqual(dictionary.load_csv(data / "names.csv"), entries)
            self.assertIn("Wa,Under four letters", (data / "review.csv").read_text())

    def test_csv_round_trip_and_exports(self):
        entries = dictionary.validate([("Uwimana", 2, 3), ("Munezé", 1, 7), ("Ishimwe", 2, 5)])
        with TemporaryDirectory() as tmp:
            data = Path(tmp)
            dictionary.build(entries, data, write_csv=True)
            saved = {p.name: p.read_bytes() for p in data.iterdir()}
            dictionary.build(dictionary.load_csv(data / "names.csv"), data)
            self.assertEqual(saved, {p.name: p.read_bytes() for p in data.iterdir()})
            self.assertEqual(json.loads(saved["izina.json"]), [e._asdict() for e in entries])
            self.assertEqual(saved["izina.txt"].decode(), "Ishimwe\nMunezé\nUwimana\n")
            with closing(sqlite3.connect(data / "izina.sqlite")) as db:
                row = db.execute("SELECT name, observed, reported FROM names WHERE search_key = 'muneze'")
                self.assertEqual(row.fetchone(), ("Munezé", 1, 7))
            with ZipFile(data / "izina-gboard-sample.zip") as archive:
                self.assertEqual(archive.namelist(), ["dictionary.txt"])
                self.assertEqual(archive.read("dictionary.txt").decode(),
                                 "# Gboard Dictionary version:1\n\tIshimwe\t\n\tUwimana\t\n\tMunezé\t\n")
