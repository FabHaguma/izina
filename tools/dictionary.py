"""Build Izina's portable dictionaries from names.csv or import a source workbook."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import posixpath
import shutil
import sqlite3
import unicodedata
import xml.etree.ElementTree as ET
from collections import Counter
from contextlib import closing
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple
from zipfile import BadZipFile, ZipFile, ZipInfo


DATA = Path(__file__).resolve().parents[1] / "data"
ALL_NAMES = "All names"
DICTIONARY = "Unique Kinyarwanda names"
MAX_SAFE_INTEGER = 2**53 - 1


class Entry(NamedTuple):
    name: str
    observed: int
    reported: int


def normalize(text):
    return unicodedata.normalize("NFC", text.strip())


def search_key(name):
    letters = unicodedata.normalize("NFD", name.lower())
    return "".join(c for c in letters if not unicodedata.category(c).startswith("M"))


def validate(rows):
    entries = []
    seen = set()
    for i, row in enumerate(rows, 2):
        if len(row) != 3:
            raise ValueError(f"Record {i}: expected name, observed, reported")
        name, observed, reported = row
        name = normalize(name)
        if not name.isalpha() or name.casefold() in seen:
            raise ValueError(f"Record {i}: expected one distinct alphabetic name")
        seen.add(name.casefold())
        if not all(str(n).isdecimal() and 0 < int(n) <= MAX_SAFE_INTEGER for n in (observed, reported)):
            raise ValueError(f"{name}: counts must be positive integers")
        entries.append(Entry(name, int(observed), int(reported)))
    if not entries:
        raise ValueError("The dictionary is empty")
    return sorted(entries)


def load_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.reader(source, strict=True)
        if next(reader, None) != list(Entry._fields):
            raise ValueError("Expected CSV header name,observed,reported")
        return validate(reader)


def with_additions(entries, path):
    """Local spellings have no workbook observations and survive re-imports."""
    if not path.exists():
        return entries
    names = {entry.name.casefold(): entry for entry in entries}
    for i, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        name = normalize(line)
        if not name:
            continue
        if not name.isalpha():
            raise ValueError(f"{path.name} line {i}: expected one alphabetic name")
        names.setdefault(name.casefold(), Entry(name, 0, 0))
    return sorted(names.values())


def load_imports(data: Path) -> list:
    """Read only committed imports. A missing history means no imports yet."""
    path = data / "imports.json"
    try:
        records = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return []
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid imports.json: {exc}") from exc
    if not isinstance(records, list):
        raise ValueError("Expected an array of imports in imports.json")
    return records


def merge_imports(entries, imports) -> list[Entry]:
    """Replay the history once against base names and additions, never against exports."""
    if not isinstance(imports, list):
        raise ValueError("Expected an array of imports")
    names = {}
    for name, observed, reported in entries:
        name = normalize(name)
        if not all(type(n) is int and n >= 0 for n in (observed, reported)):
            raise ValueError(f"{name}: expected non-negative integer counts")
        if not name.isalpha() or name.casefold() in names:
            raise ValueError("Expected distinct alphabetic names")
        names[name.casefold()] = Entry(name, observed, reported)

    for i, record in enumerate(imports, 1):
        if not isinstance(record, dict) or not isinstance(record.get("changes"), list):
            raise ValueError(f"Import {i}: missing changes array")
        for j, change in enumerate(record["changes"], 1):
            if not isinstance(change, (list, tuple)) or len(change) != 2:
                raise ValueError(f"Import {i}, change {j}: expected a name and a count")
            name, count = change
            name = normalize(name) if isinstance(name, str) else ""
            if not name.isalpha() or type(count) is not int or count <= 0:
                raise ValueError(f"Import {i}, change {j}: expected one name and a positive integer")
            key = name.casefold()
            old = names.get(key, Entry(name, 0, 0))
            names[key] = Entry(old.name, old.observed + count, old.reported + count)

    # Non-negative counts make this check cover both per-name counts and UI totals.
    if (sum(e.observed for e in names.values()) > MAX_SAFE_INTEGER or
            sum(e.reported for e in names.values()) > MAX_SAFE_INTEGER):
        raise ValueError(f"Dictionary totals cannot exceed {MAX_SAFE_INTEGER}")
    return sorted(names.values())


def read_sheet(archive, sheets, strings, title, header):
    """Read the two source columns, including rows with an omitted first cell."""
    if title not in sheets:
        raise ValueError(f"Missing worksheet: {title}")
    sheet = ET.fromstring(archive.read(sheets[title]))
    header_found = False
    for row in sheet.iterfind("{*}sheetData/{*}row"):
        values = {"A": "", "B": ""}
        for cell in row.iterfind("{*}c"):
            column = cell.get("r", "").rstrip("0123456789")
            if column not in values:
                continue
            if cell.find("{*}f") is not None:
                raise ValueError(f"Expected plain values in {title}, {cell.get('r')}")
            value = cell.findtext("{*}v", "")
            if cell.get("t") == "inlineStr":
                value = "".join(t.text or "" for t in cell.iterfind(".//{*}t"))
            elif cell.get("t") == "s":
                if not value.isdecimal() or int(value) >= len(strings):
                    raise ValueError(f"Invalid shared string in {title}")
                value = strings[int(value)]
            values[column] = normalize(value)
        pair = (values["A"], values["B"])
        if not any(pair):
            continue
        if not header_found:
            if pair != header:
                raise ValueError(f"Expected {header} in {title}")
            header_found = True
        else:
            yield pair
    if not header_found:
        raise ValueError(f"Empty worksheet: {title}")


def import_xlsx(path):
    """Only dictionary spellings may leave the importer, never personal name pairs."""
    with ZipFile(path) as archive:
        rels = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        targets = {
            rel.attrib["Id"]: posixpath.normpath(posixpath.join("xl", rel.attrib["Target"])).lstrip("/")
            for rel in rels if rel.get("Type", "").endswith("/worksheet")
        }
        book = ET.fromstring(archive.read("xl/workbook.xml"))
        rid = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
        sheets = {s.get("name"): targets[s.get(rid)]
                  for s in book.iterfind("{*}sheets/{*}sheet") if s.get(rid) in targets}
        strings = []
        if "xl/sharedStrings.xml" in archive.namelist():
            table = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            strings = ["".join(t.text or "" for t in item.iterfind(".//{*}t")) for item in table]

        # A name can occur in either column, alone or in a multi-word cell.
        observed = Counter()
        for first, last in read_sheet(archive, sheets, strings, ALL_NAMES, ("Firstname", "Lastname")):
            observed.update(first.split())
            observed.update(last.split())
        source = read_sheet(archive, sheets, strings, DICTIONARY,
                            ("Lastname (Kinyarwanda)", "Times seen"))
        return validate((name, observed[name], reported) for name, reported in source)


def write_entries(path, entries):
    with path.open("w", encoding="utf-8", newline="") as output:
        writer = csv.writer(output, lineterminator="\n")
        writer.writerow(Entry._fields)
        writer.writerows(entries)


def publish(stage, data):
    """Commit the ledger last and restore prior exports if a file is locked."""
    outputs = sorted(stage.iterdir(), key=lambda p: (p.name == "imports.json", p.name))
    backup = stage / "previous"
    backup.mkdir()
    for output in outputs:
        current = data / output.name
        if current.exists():
            shutil.copy2(current, backup / output.name)
    changed = []
    try:
        for output in outputs:
            changed.append(output.replace(data / output.name))
    except OSError:
        for current in reversed(changed):
            previous = backup / current.name
            if previous.exists():
                previous.replace(current)
            else:
                current.unlink(missing_ok=True)
        raise


def build(entries, data, write_csv=False, *, imports=None, source_hash=None) -> list[Entry]:
    history = load_imports(data) if imports is None or write_csv else []
    if write_csv and history:
        raise ValueError("Cannot replace names.csv with --import-xlsx while imports.json has "
                         "committed imports. This could double-count names.")
    base = list(entries)
    entries = merge_imports(with_additions(base, data / "additions.txt"),
                            history if imports is None else imports)
    data.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=data) as directory:
        stage = Path(directory)
        if write_csv:
            write_entries(stage / "names.csv", base)
        if source_hash is not None:
            digest = source_hash.lower()
            if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
                raise ValueError("Expected a SHA-256 source fingerprint")
            (stage / "source.sha256").write_bytes((digest + "\n").encode("ascii"))
        if imports is not None:
            payload = json.dumps(imports, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            (stage / "imports.json").write_bytes((payload + "\n").encode())
        write_entries(stage / "izina.csv", entries)

        # Produce a short human review list without altering any spellings.
        with (stage / "review.csv").open("w", encoding="utf-8", newline="") as output:
            writer = csv.writer(output, lineterminator="\n")
            writer.writerow(["name", "reason"])
            for entry in entries:
                if len(entry.name) < 4:
                    writer.writerow([entry.name, "Under four letters"])
                elif search_key(entry.name)[-1] not in "aeiou":
                    writer.writerow([entry.name, "Ends in a consonant"])

        with closing(sqlite3.connect(stage / "izina.sqlite")) as db, db:
            db.execute("""CREATE TABLE names (
                name TEXT PRIMARY KEY NOT NULL,
                observed INTEGER NOT NULL CHECK(observed >= 0),
                reported INTEGER NOT NULL CHECK(reported >= 0),
                search_key TEXT NOT NULL
            )""")
            db.executemany("INSERT INTO names VALUES (?, ?, ?, ?)",
                           ((*e, search_key(e.name)) for e in entries))
            db.execute("CREATE INDEX names_search_key ON names(search_key)")

        records = (json.dumps(e._asdict(), ensure_ascii=False, separators=(",", ":"))
                   for e in entries)
        (stage / "izina.json").write_bytes(("[\n" + ",\n".join(records) + "\n]\n").encode())
        (stage / "izina.txt").write_bytes("".join(e.name + "\n" for e in entries).encode())

        top = sorted(entries, key=lambda e: (-e.observed, e.name))[:10]
        sample = "# Gboard Dictionary version:1\n" + "".join(f"\t{e.name}\t\n" for e in top)
        with ZipFile(stage / "izina-gboard-sample.zip", "w") as archive:
            info = ZipInfo("dictionary.txt")  # Fixed timestamp for reproducible archives.
            info.create_system = 0
            archive.writestr(info, sample.encode())

        publish(stage, data)
    return entries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--import-xlsx", type=Path, metavar="PATH",
                        help="replace data/names.csv from the workbook before rebuilding")
    args = parser.parse_args()
    try:
        if args.import_xlsx:
            source = args.import_xlsx.read_bytes()
            entries = build(import_xlsx(BytesIO(source)), DATA, write_csv=True,
                            source_hash=hashlib.sha256(source).hexdigest())
        else:
            entries = build(load_csv(DATA / "names.csv"), DATA)
    except (OSError, ValueError, BadZipFile, KeyError, ET.ParseError, csv.Error, sqlite3.Error) as exc:
        parser.error(str(exc))
    print(f"{len(entries):,} names, {sum(e.observed for e in entries):,} observed, "
          f"{sum(e.reported for e in entries):,} reported, "
          f"{sum(e.observed != e.reported for e in entries):,} differing counts.")


if __name__ == "__main__":
    main()
