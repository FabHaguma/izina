"""Read one name column from a CSV or XLSX upload. No files are written."""

import csv
import io
import posixpath
import re
import unicodedata
import xml.etree.ElementTree as ET
import zlib
from zipfile import BadZipFile, ZipFile, ZIP_DEFLATED, ZIP_STORED


MAX_ROWS = 50_000
MAX_COLUMNS = 100
MAX_EXPANDED = 32 * 1024 * 1024
MAX_TOTAL = 2**53 - 1  # Counts must round-trip through JavaScript.
NAME_HEADERS = (
    "lastnamekinyarwanda", "kinyarwandaname", "kinyarwandanames", "kinyarwanda",
    "lastname", "surname", "familyname", "rwandanname", "rwandannames",
    "name", "names", "izina", "amazina", "nom", "firstname", "givenname",
)
COUNT_HEADERS = (
    "observed", "frequency", "count", "timesseen", "occurrences", "freq",
    "frequencycount", "frequencycounts", "totalcount", "counts", "numberofoccurrences",
    "numberoftimes", "occurrence", "total", "reported", "times",
    "frequencies", "number", "occurrencecount", "totalcount", "timesobserved",
    "weight", "nombre", "fréquence", "frequence",
)


def _csv_rows(content):
    encoding = "utf-16" if content.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    try:
        text = content.decode(encoding)
    except UnicodeError:
        raise ValueError("Save the CSV with UTF-8 encoding and try again.") from None
    if "\x00" in text:
        raise ValueError("The file does not look like a CSV. Try exporting it again.")
    # Examine only the first populated line. Malformed later counts must still
    # appear in the preview for their original row numbers.
    first = next((line for line in io.StringIO(text, newline="") if line.strip()), "")
    delimiter = max(",;\t", key=first.count)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    try:
        for row in reader:
            yield reader.line_num, row
    except csv.Error:
        raise ValueError(f"Row {reader.line_num}: check CSV quoting and cell lengths.") from None


def _xml(archive, path, limit=MAX_EXPANDED):
    # Only read internal ZIP members. Never extract paths, load links or use DTDs.
    if archive.getinfo(path).file_size > limit:
        raise ValueError("Excel metadata is too large. Export a CSV instead.")
    data = archive.read(path)
    if b"\0" in data or b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise ValueError("Unsupported XML in the workbook. Export a CSV instead.")
    return data


def _elements(archive, path, tag):
    """Stream the large tables, clearing each row after reading its cells."""
    depth = 0
    data = io.BytesIO(_xml(archive, path))
    for i, (event, node) in enumerate(ET.iterparse(data, events=("start", "end"))):
        if event == "start":
            depth += 1
            if depth > 40 or i > 2_000_000:
                raise ValueError("The Excel sheet is too complex. Export a CSV instead.")
        else:
            if node.tag.rsplit("}", 1)[-1] == tag:
                yield node
                node.clear()
            depth -= 1


def _text(element):
    # Plain strings and rich-text runs, excluding phonetic annotations.
    return "".join(t.text or "" for t in
                   element.findall("{*}t") + element.findall("{*}r/{*}t"))


def _excel_rows(archive, path):
    strings = []
    if "xl/sharedStrings.xml" in archive.namelist():
        for item in _elements(archive, "xl/sharedStrings.xml", "si"):
            strings.append(_text(item))
            if len(strings) > 300_000:
                raise ValueError("Too many Excel strings. Export one sheet as a CSV.")

    for position, row in enumerate(_elements(archive, path, "row"), 1):
        number = row.get("r", str(position))
        if not re.fullmatch(r"[1-9][0-9]{0,6}", number):
            raise ValueError("Invalid Excel row number.")
        values = []
        for cell in row.iterfind("{*}c"):
            ref = cell.get("r")
            if ref:
                match = re.fullmatch(r"([A-Z]{1,3})[0-9]+", ref)
                if not match:
                    raise ValueError(f"Row {number}: invalid Excel cell address.")
                column = 0
                for letter in match[1]:
                    column = column * 26 + ord(letter) - 64
                if column <= len(values) or column > MAX_COLUMNS:
                    raise ValueError(f"Row {number}: use ordered columns within the first {MAX_COLUMNS}.")
                values.extend([""] * (column - len(values) - 1))
            if cell.find("{*}f") is not None:
                raise ValueError(f"Row {number}: replace Excel formulas with their values.")
            kind = cell.get("t", "n")
            value = cell.findtext("{*}v", "")
            if kind == "inlineStr":
                inline = cell.find("{*}is")
                value = _text(inline) if inline is not None else ""
            elif kind == "s":
                if not re.fullmatch(r"[0-9]{1,8}", value) or int(value) >= len(strings):
                    raise ValueError(f"Row {number}: invalid Excel text reference.")
                value = strings[int(value)]
            elif kind not in ("str", "n"):
                raise ValueError(f"Row {number}: use plain text and numbers in Excel.")
            values.append(value)
        yield int(number), values


def _xlsx(content, requested):
    try:
        with ZipFile(io.BytesIO(content)) as archive:
            files = archive.infolist()
            if len(files) > 1_000 or sum(f.file_size for f in files) > MAX_EXPANDED:
                raise ValueError("Use a workbook below 32 MB uncompressed or export a CSV.")
            if len(set(archive.namelist())) != len(files) or any(
                f.flag_bits & 1 or f.compress_type not in (ZIP_DEFLATED, ZIP_STORED)
                or f.filename.lower().endswith("vbaproject.bin") for f in files
            ):
                raise ValueError("Use a plain XLSX workbook without encryption or macros.")
            rels = ET.fromstring(_xml(archive, "xl/_rels/workbook.xml.rels", 1_048_576))
            targets = {}
            for rel in rels:
                if not rel.get("Type", "").endswith("/worksheet"):
                    continue
                path = posixpath.normpath(posixpath.join("xl", rel.attrib["Target"])).lstrip("/")
                if rel.get("TargetMode", "Internal") != "Internal" or not path.startswith("xl/"):
                    raise ValueError("Only worksheets stored inside the workbook are supported.")
                targets[rel.attrib["Id"]] = path
            book = ET.fromstring(_xml(archive, "xl/workbook.xml", 1_048_576))
            rid = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
            sheets = {s.attrib["name"]: targets[s.get(rid)]
                      for s in book.iterfind("{*}sheets/{*}sheet") if s.get(rid) in targets}
            if not sheets:
                raise ValueError("No worksheets found. Export a CSV instead.")
            default = next((s for s in sheets if s.strip().casefold() == "all names"), next(iter(sheets)))
            sheet = requested or default
            if sheet not in sheets:
                raise ValueError("Select an existing worksheet.")
            return list(sheets), sheet, _collect(_excel_rows(archive, sheets[sheet]))
    except (BadZipFile, OSError, EOFError, ET.ParseError, LookupError, RuntimeError,
            UnicodeError, zlib.error):
        raise ValueError("Cannot read this workbook. Save it as XLSX or CSV and try again.") from None


def _collect(source):
    rows = []
    cells = characters = 0
    for number, values in source:
        cells += len(values)
        if cells > 500_000 or len(values) > MAX_COLUMNS:
            raise ValueError(f"Use up to {MAX_COLUMNS} columns and 500,000 cells.")
        characters += sum(map(len, values))
        if characters > MAX_EXPANDED or any(len(v) > 4096 for v in values):
            raise ValueError(f"Row {number}: too much text. Keep only name and count columns.")
        cleaned = [unicodedata.normalize("NFC", v.strip()) for v in values]
        if any(cleaned):
            rows.append((number, cleaned))
            if len(rows) > MAX_ROWS + 1:
                raise ValueError(f"Use up to {MAX_ROWS:,} data rows per file.")
    if not rows:
        raise ValueError("The selected file or sheet is empty.")
    return rows


def _column_label(index):
    label = ""
    while index >= 0:
        index, rem = divmod(index, 26)
        label = chr(65 + rem) + label
        index -= 1
    return "Column " + label


def _headers(rows, options):
    width = max(len(row) for _, row in rows)
    first = rows[0][1]
    labels = [re.sub(r"[\W_]", "", s.casefold()) for s in first]
    name = next((labels.index(x) for x in NAME_HEADERS if x in labels), None)
    count = next((labels.index(x) for x in COUNT_HEADERS if x in labels), None)
    header = options.get("header", name is not None or count is not None)
    if type(header) is not bool:
        raise ValueError("Choose whether the first row contains headers.")
    if not header:
        name = count = None
    columns = [
        first[i][:80] if header and i < len(first) and first[i] else _column_label(i)
        for i in range(width)
    ]
    # A bare two-column list can contain Name,Count or Count,Name. Look for
    # number-like entries even when one count is fractional or malformed.
    if width == 2 and count is None and (not header or name is None):
        for i in (1, 0):
            if any(i < len(r) and re.match(r"^[+-]?\d", r[i]) for _, r in rows[int(header):]):
                count = i
                break
    count = options.get("countColumn", count)
    if name is None:
        name = 1 if count == 0 and width > 1 else 0
    name = options.get("nameColumn", name)
    if type(name) is not int or not 0 <= name < width:
        raise ValueError("Choose a valid name column.")
    if count is not None and (type(count) is not int or not 0 <= count < width or name == count):
        raise ValueError("Choose a separate count column or count repeated rows.")
    return header, columns, name, count


def parse_upload(content: bytes, kind: str, options: dict) -> dict:
    """Return column selections, frequency counts and row-level validation issues."""
    if not isinstance(options, dict) or not isinstance(options.get("sheet", ""), str):
        raise ValueError("Check the import options and worksheet selection.")
    if kind == "xlsx":
        sheets, sheet, rows = _xlsx(content, options.get("sheet"))
    elif kind == "csv":
        sheets, sheet, rows = [], "", _collect(_csv_rows(content))
    else:
        raise ValueError("Use a CSV or XLSX file.")
    header, columns, name, count = _headers(rows, options)
    if header:
        rows = rows[1:]
    if not rows or len(rows) > MAX_ROWS:
        raise ValueError(f"Use between 1 and {MAX_ROWS:,} data rows.")

    counts, spellings, issues = {}, {}, []
    invalid = multi = total = 0
    for number, values in rows:
        tokens = values[name].split() if name < len(values) else []
        multi += len(tokens) > 1
        raw = "1" if count is None else (values[count] if count < len(values) else "")
        reason = None
        if not tokens:
            reason = "missing name."
        elif len(tokens) > 20 or any(len(t) > 64 or not t.isalpha() for t in tokens):
            reason = "use up to 20 names with 1–64 letters each."
        elif not re.fullmatch(r"[0-9]{1,16}", raw) or int(raw) < 1:
            reason = "the count must be a positive whole number."
        elif total + len(tokens) * int(raw) > MAX_TOTAL:
            reason = "the combined count is too large."
        if reason:
            invalid += 1
            if len(issues) < 10:
                issues.append(f"Row {number}: {reason}")
            continue
        weight = int(raw)
        for token in tokens:
            display = spellings.setdefault(token.casefold(), unicodedata.normalize("NFC", token.capitalize()))
            counts[display] = counts.get(display, 0) + weight
            total += weight
        if len(counts) > 50_000:
            raise ValueError("Split the file into batches of at most 50,000 distinct names.")

    return dict(sheets=sheets, sheet=sheet, header=header, columns=columns,
                nameColumn=name, countColumn=count, rows=len(rows), counts=counts,
                issues=issues, invalid=invalid, multi=multi)
