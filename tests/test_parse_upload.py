import io
import unittest
from zipfile import ZipFile

from tools.parse_upload import parse_upload


def workbook(first_name_cell='<c r="A2" t="s"><v>0</v></c>', prefix=""):
    """Two Excel sheets, deliberately in a different order than their file paths."""
    output = io.BytesIO()
    uri = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    with ZipFile(output, "w") as archive:
        archive.writestr("xl/workbook.xml", f"""
          <workbook xmlns:r="{uri}"><sheets>
            <sheet name="Summary" r:id="summary"/><sheet name="All names" r:id="all"/>
          </sheets></workbook>""")
        archive.writestr("xl/_rels/workbook.xml.rels", f"""
          <Relationships>
            <Relationship Id="all" Type="{uri}/worksheet" Target="worksheets/sheet1.xml"/>
            <Relationship Id="summary" Type="{uri}/worksheet" Target="/xl/worksheets/sheet2.xml"/>
          </Relationships>""")
        archive.writestr("xl/sharedStrings.xml", """
          <sst><si><t>Other</t></si><si><r><t>Uwi</t></r><r><t>mana</t></r></si></sst>""")
        archive.writestr("xl/worksheets/sheet1.xml", prefix + f"""
          <worksheet><sheetData>
            <row r="1"><c r="A1"><v>Firstname</v></c><c r="B1"><v>Lastname</v></c></row>
            <row r="2">{first_name_cell}<c r="B2" t="s"><v>1</v></c></row>
            <row r="6"><c r="B6" t="inlineStr"><is><t>Mugisha UWIMANA</t></is></c></row>
          </sheetData></worksheet>""")
        archive.writestr("xl/worksheets/sheet2.xml", """
          <worksheet><sheetData>
            <row><c r="A1"><v>Lastname (Kinyarwanda)</v></c><c r="B1"><v>Times seen</v></c></row>
            <row><c r="A2" t="s"><v>1</v></c><c r="B2" t="n"><v>12</v></c></row>
          </sheetData></worksheet>""")
    return output.getvalue()


class UploadParserTests(unittest.TestCase):
    def test_repeated_single_column_ignores_blanks_and_preserves_accents(self):
        data = "\ufeffMUNEZÉ\nMuneze\u0301\n\nMuneze\n"
        result = parse_upload(data.encode(), "csv", {})
        self.assertEqual(result, {
            "sheets": [], "sheet": "", "header": False, "columns": ["Column A"],
            "nameColumn": 0, "countColumn": None, "rows": 3,
            "counts": {"Munezé": 2, "Muneze": 1}, "invalid": 0, "issues": [], "multi": 0,
        })

    def test_counts_and_overrides(self):
        self.assertEqual(parse_upload(b"Name,Frequency count\nUwi,7", "csv", {})["counts"], {"Uwi": 7})
        data = b'Name;Frequency\nUwimana;10\n"UWIMANA";3\nKayiranga;1'
        self.assertEqual(parse_upload(data, "csv", {})["counts"], {"Uwimana": 13, "Kayiranga": 1})
        repeats = parse_upload(data, "csv", {"countColumn": None})
        self.assertEqual(repeats["counts"], {"Uwimana": 2, "Kayiranga": 1})
        manual = parse_upload(b"Other,Uwi,7\n", "csv",
                              {"header": False, "nameColumn": 1, "countColumn": 2})
        self.assertEqual(manual["counts"], {"Uwi": 7})
        for data in (b"5\tUwi\n1\tuwi", b"Uwi,5\nuwi,1"):
            self.assertEqual(parse_upload(data, "csv", {})["counts"], {"Uwi": 6})

    def test_invalid_rows_do_not_add_partial_counts_or_leak_values(self):
        data = "name,count\nMugisha,5\n" + "".join(
            f"Private,{n}\n" for n in ["-1", "0", "", "x", "1.5", "=1", "9" * 24, "na"] * 2
        ) + "Other Bad1,2\n,1\n"
        result = parse_upload(data.encode(), "csv", {})
        self.assertEqual(result["invalid"], 18)
        self.assertEqual(result["counts"], {"Mugisha": 5})
        self.assertEqual(len(result["issues"]), 10)
        self.assertIn("Row 3", result["issues"][0])
        self.assertNotIn("Private", str(result["issues"]))

    def test_excel_defaults_to_only_last_name_from_all_names(self):
        content = workbook()
        result = parse_upload(content, "xlsx", {})
        self.assertEqual(result["sheets"], ["Summary", "All names"])
        self.assertEqual(result["sheet"], "All names")
        self.assertEqual(result["columns"], ["Firstname", "Lastname"])
        self.assertEqual(result["nameColumn"], 1)
        self.assertIsNone(result["countColumn"])
        self.assertEqual(result["multi"], 1)
        self.assertEqual(result["counts"], {"Uwimana": 2, "Mugisha": 1})
        first = parse_upload(content, "xlsx", {"nameColumn": 0})
        self.assertEqual(first["counts"], {"Other": 1})
        self.assertIn("Row 6", first["issues"][0])
        summary = parse_upload(content, "xlsx", {"sheet": "Summary"})
        self.assertEqual(summary["countColumn"], 1)
        self.assertEqual(summary["counts"], {"Uwimana": 12})

    def test_reject_unsafe_excel_and_malformed_input(self):
        for content in [workbook('<c r="A2"><f>1+1</f><v>2</v></c>'),
                        workbook(prefix="<!DOCTYPE worksheet>"), b"not a workbook"]:
            with self.assertRaises(ValueError):
                parse_upload(content, "xlsx", {})
        for content in [b'\n', b'"\n', b'Uwimana\n' * 50_001, b"X\x00Y", b"\xff"]:
            with self.assertRaises(ValueError):
                parse_upload(content, "csv", {})
        for options in [{"nameColumn": -1}, {"nameColumn": 0, "countColumn": 0}, {"nameColumn": False}]:
            with self.assertRaises(ValueError):
                parse_upload(b"Uwimana,5\n", "csv", options)
