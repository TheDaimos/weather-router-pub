"""Reproduce the tested 333-entry compatibility table from ecCodes 2.10.0."""
import hashlib
import json
from pathlib import Path
import sys

ELEMENT_BLOB = "8581083514e0a06ea81b00bde491c06cea3aa257"

def reproduce(source, output):
    raw = Path(source).read_bytes()
    assert hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest() == ELEMENT_BLOB
    entries = {}
    for line in raw.decode("utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        code, _, kind, name, unit, scale, reference, width = line.split("|")[:8]
        if code in {"024213", "024214"}:
            continue
        if kind in {"table", "flag"}:
            unit = "CODE TABLE"
        assert code not in entries
        entries[code] = [name, unit, int(scale), int(reference), int(width), None, None, None]
    assert len(entries) == 333
    target = Path(output)
    target.mkdir(parents=True, exist_ok=True)
    (target / "TableB.json").write_bytes(json.dumps(entries).encode("utf-8"))
    (target / "TableD.json").write_bytes(b"{}")

if __name__ == "__main__":
    reproduce(*sys.argv[1:])
