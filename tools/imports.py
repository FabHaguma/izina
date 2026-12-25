"""Preview a single additive batch, then apply only the plan held by the local server."""

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from .dictionary import build, load_csv, load_imports, merge_imports, with_additions
from .parse_upload import parse_upload


class Conflict(Exception):
    pass


def revision(data):
    digest = hashlib.sha256()
    for name in ("names.csv", "additions.txt", "imports.json", "source.sha256"):
        path = data / name
        if path.exists():
            digest.update(name.encode())
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def duplicate(data, history, fingerprint):
    for record in history:
        if record["hash"] == fingerprint:
            return {"filename": record["filename"], "date": record["date"]}
    source = data / "source.sha256"
    if source.exists() and source.read_text(encoding="ascii").strip() == fingerprint:
        return {"filename": "the original workbook"}
    for name in ("names.csv", "izina.csv"):
        path = data / name
        if path.exists() and hashlib.sha256(path.read_bytes()).hexdigest() == fingerprint:
            return {"filename": "the existing dictionary"}
    return None


def preview(data, content, options):
    filename = options.pop("filename")
    kind = filename.rsplit(".", 1)[-1].lower()
    fingerprint = hashlib.sha256(content).hexdigest()
    version = revision(data)
    history = load_imports(data)
    found = duplicate(data, history, fingerprint)
    if found:
        return {"duplicate": found, "token": None, "changes": [], "invalid": 0,
                "newNames": 0, "updatedNames": 0, "occurrences": 0}
    parsed = parse_upload(content, kind, options)
    counts = parsed.pop("counts")
    base = with_additions(load_csv(data / "names.csv"), data / "additions.txt")
    current = {e.name.casefold(): e for e in merge_imports(base, history)}
    changes = []
    new = 0
    for name, amount in counts.items():
        old = current.get(name.casefold())
        before = old.observed if old else 0
        new += int(old is None)
        changes.append({"name": old.name if old else name, "before": before,
                        "add": amount, "after": before + amount, "new": old is None})
    changes.sort(key=lambda c: (-c["add"], c["name"]))
    summary = {"newNames": new, "updatedNames": len(changes) - new,
               "occurrences": sum(counts.values())}
    if len(changes) > 50000:
        raise ValueError("Split the file into batches of at most 50,000 distinct names.")
    if not changes and not parsed["invalid"]:
        raise ValueError("No names found. Check the worksheet and the selected column.")
    total = max(sum(e.observed for e in current.values()), sum(e.reported for e in current.values()))
    if total + summary["occurrences"] > 2**53 - 1:
        raise ValueError("The combined count is too large. Check the frequency column.")
    info = {**summary, "filename": filename, "hash": fingerprint, "sheet": parsed["sheet"],
            "rows": parsed["rows"], "weighted": parsed["countColumn"] is not None}
    # Re-saved files can differ byte-for-byte while containing the same frequencies.
    pairs = sorted((c["name"].casefold(), c["add"]) for c in changes)
    info["signature"] = hashlib.sha256(json.dumps(pairs).encode()).hexdigest()
    similar = next((r["filename"] for r in history if r.get("signature") == info["signature"]), None)
    if len(pairs) == len(current) and all(k in current and n == current[k].observed for k, n in pairs):
        found = {"filename": "the existing dictionary"}
    plan = None
    if changes and not parsed["invalid"] and not found:
        plan = {"revision": version, "record": info}
    return {**parsed, **summary, "changes": changes, "duplicate": found, "similar": similar,
            "plan": plan}


def confirm(data, plan):
    try:
        lock = (data / ".import.lock")
        lock.touch(exist_ok=False)
    except FileExistsError:
        raise Conflict("An import is already running. Wait for it to finish, then preview again.")
    try:
        if revision(data) != plan["revision"]:
            raise Conflict("The dictionary changed. Preview this file again before importing.")
        history = load_imports(data)
        record = plan["record"]
        if duplicate(data, history, record["hash"]):
            raise Conflict("This file has already been counted.")
        record["date"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        entries = build(load_csv(data / "names.csv"), data, imports=[*history, record])
        return {"size": len(entries), **public_info(record)}
    finally:
        lock.unlink()


def public_info(record):
    return {key: record[key] for key in ("date", "filename", "sheet", "rows", "weighted",
                                         "newNames", "updatedNames", "occurrences")}


def main():
    action, path = sys.argv[1:3]
    data = Path(path)
    if action == "history":
        return {"history": [public_info(item) for item in reversed(load_imports(data))]}
    if action == "preview":
        return preview(data, sys.stdin.buffer.read(), json.loads(sys.argv[3]))
    if action == "confirm":
        return confirm(data, json.load(sys.stdin))
    raise ValueError("Unrecognized import action.")


if __name__ == "__main__":
    try:
        result = main()
    except Conflict as error:
        result = {"status": 409, "error": str(error)}
    except ValueError as error:
        result = {"status": 400, "error": str(error)}
    except PermissionError:
        result = {"status": 500, "error": "Close any open dictionary exports in Excel and try again."}
    print(json.dumps(result, ensure_ascii=False))
