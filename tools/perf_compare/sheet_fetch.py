#!/usr/bin/env python3
"""Download the results sheet's public CSV into the committed snapshot the page is built from."""
from __future__ import annotations

import argparse
import csv
import io
from pathlib import Path
import re
import sys
import tomllib
import urllib.parse
import urllib.request

try:
    from .charts import device_id
    from .sheet_export import COLUMNS, OPTIONAL, RELEASE_KINDS
except ImportError:
    from charts import device_id
    from sheet_export import COLUMNS, OPTIONAL, RELEASE_KINDS

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT = ROOT / "docs/benchmarks/results.csv"
OWN_DEVICES = ROOT / "docs/benchmarks/own_devices.toml"
IN_APP_SUITE = "visr"  # the suite the app runs on its own
EXCLUDED_PORTS = ("opence-web",)  # the web build has no data and will not get any
SHEET_ID = "1tuTJpOxUTbqgzOSDSW-nSvWKL8HkZMVucvNRUIee0t4"


def export_url(sheet_id: str, gid: str) -> str:
    query = urllib.parse.urlencode({"format": "csv", "gid": gid})
    return f"https://docs.google.com/spreadsheets/d/{sheet_id}/export?{query}"


def load_own_devices(path: Path = OWN_DEVICES) -> dict:
    """The devices whose results the page may show, and the in-app reports that were run on them."""
    return tomllib.loads(path.read_text(encoding="utf-8"))


def is_in_app_report(row: dict) -> bool:
    """Whether a row comes from the app's own benchmark: its suite (whoever ran it) or a report it sends."""
    return row["suite"] == IN_APP_SUITE or any("in-app benchmark report" in row[column].lower() for column in ("method", "notes"))


def is_outside_report(row: dict, own: dict) -> bool:
    """Whether a row is an in-app report that is not known to be ours: its device is not on the list, or one of its report
    codes is not (a device we do not control can be the same model). Such reports are profile-tuning data and never page rows."""
    if not is_in_app_report(row):
        return False
    match = re.search(r"in-app benchmark reports? \(([A-Z0-9, ]+)", row["notes"])
    codes = re.findall(r"[A-Z0-9]+", match[1]) if match else []
    return device_id(row) not in own["devices"] or not codes or not set(codes) <= set(own["reports"])


def validate(text: str) -> str:
    """Return the CSV in canonical column order with LF line ends, or raise when it is not the results tab.

    Columns are read by header name, so the sheet may reorder or add columns; a missing column is an error, except the
    optional ones an older sheet lacks (read as empty).
    """
    text = text.lstrip("\ufeff")
    if text.lstrip().lower().startswith("<"):
        raise ValueError("the response is a web page, not CSV: is the sheet public and the gid the results tab?")
    table = list(csv.reader(io.StringIO(text)))
    if not table:
        raise ValueError("the response is empty")
    missing = [name for name in COLUMNS if name not in table[0] and name not in OPTIONAL]
    if missing:
        raise ValueError("the header lacks results columns: " + ", ".join(missing))
    position = {name: table[0].index(name) for name in COLUMNS if name in table[0]}
    body, outside, own = [], [], load_own_devices()
    for row in table[1:]:
        if not any(cell.strip() for cell in row):
            continue
        record = {name: row[position[name]] if name in position and position[name] < len(row) else "" for name in COLUMNS}
        if record["port"] in EXCLUDED_PORTS:
            continue
        if record["release_kind"] not in RELEASE_KINDS:
            continue  # the snapshot holds released builds only, whatever the sheet carries
        if is_outside_report(record, own):
            outside.append(f"{record['label']} ({record['host']}, {record['suite']}/{record['window']})")
            continue  # the sheet may hold reports from devices we do not control; the page does not
        # Sheets writes booleans as TRUE/FALSE; the snapshot keeps the export's lowercase spelling.
        if record["reference_box"].lower() in ("true", "false"):
            record["reference_box"] = record["reference_box"].lower()
        body.append(record)
    if outside:
        print(f"dropped {len(outside)} rows of in-app reports that are not known to be ours: " + "; ".join(outside), file=sys.stderr)
    if not body:
        raise ValueError("the results tab has no released-build rows")
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=list(COLUMNS), lineterminator="\n")
    writer.writeheader()
    writer.writerows(body)
    return out.getvalue()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gid", required=True, help="the results tab's gid (the number after gid= in its URL)")
    parser.add_argument("--sheet-id", default=SHEET_ID)
    parser.add_argument("--output", type=Path, default=SNAPSHOT)
    parser.add_argument("--from-file", type=Path, help="read this CSV instead of downloading (for tests)")
    args = parser.parse_args()
    if args.from_file:
        text = args.from_file.read_text(encoding="utf-8")
    else:
        with urllib.request.urlopen(export_url(args.sheet_id, args.gid), timeout=60) as response:
            text = response.read().decode("utf-8")
    args.output.write_text(validate(text), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
