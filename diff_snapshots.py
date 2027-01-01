#!/usr/bin/env python3
"""Change history between two dated snapshots of the archive.

    python3 diff_snapshots.py                           the two newest snapshots under data/
    python3 diff_snapshots.py 2026-12-01 2027-01-01     snapshot dates under data/
    python3 diff_snapshots.py data/A data/B             snapshot directory paths
    python3 diff_snapshots.py FROM TO --json out.json   also write the result as JSON

What it compares
  * Catalogue — datasets keyed by ``datasetId`` from ``<snapshot>/catalogue.json``:
    added and removed datasets (id, name, agency, format), changed datasets with
    the field-level old -> new values for the fields that differ out of
    ``name``, ``managedByAgencyName``, ``format``, ``lastUpdatedAt``,
    ``isDeprecated``, ``coverageStart``, ``coverageEnd`` and ``description``,
    and a per-agency breakdown of the added and removed datasets.
  * Sources — every source key listed in both snapshots' ``manifest.json``
    ``sources`` (the CSV path comes from the manifest, never hard-coded). Data
    rows are compared as tuples: the tuple column order is the sorted union of
    both snapshots' CSV header names, a column missing from one side reads as
    "", and the difference is a multiset difference (Counter subtraction), so
    duplicate rows are counted rather than collapsed. ``added`` = only in TO,
    ``removed`` = only in FROM. For added ``gebiz_procurement`` rows the awards
    are normalised with ``build.normalise_gebiz`` — the same rules the explorer
    is built with, no second parser — and counted, totalled in SGD and ranked
    (top 5 by value). A source present in only one snapshot is reported as a
    whole-source add/remove, never as a row diff.

Ordering (deterministic; no wall-clock time is read, so repeated runs are
byte-identical)
  * added / removed / changed datasets: datasetId ascending; changed fields in
    the field order listed above;
  * per-agency breakdown: count descending, then agency A-Z;
  * source keys: A-Z; added / removed row tuples: lexicographic ascending with
    duplicates repeated; top new awards: value descending, then award date,
    description, agency, supplier and tender reference ascending;
  * the markdown report goes to stdout and ends with a newline; ``--json``
    writes ``json.dumps(..., sort_keys=True, indent=2)`` plus a newline.

Exit status: 0 on success; 2 when fewer than two snapshots exist, when a
snapshot path is missing or has no ``catalogue.json``, or when a manifest
source file is missing. Standard library only, offline.
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import re
import sys

import build

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(ROOT, "data")

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# Catalogue fields compared dataset by dataset, in report order.
CATALOGUE_FIELDS = (
    "name",
    "managedByAgencyName",
    "format",
    "lastUpdatedAt",
    "isDeprecated",
    "coverageStart",
    "coverageEnd",
    "description",
)
BOOL_FIELDS = {"isDeprecated"}

GEBIZ_KEY = "gebiz_procurement"
TOP_AWARDS = 5
ROWS_SHOWN = 5
EXIT_USAGE = 2

ORDERING_NOTE = (
    "Ordering: datasets by dataset id; changed fields in the order "
    "name, managedByAgencyName, format, lastUpdatedAt, isDeprecated, coverageStart, "
    "coverageEnd, description; agency breakdown by count descending then agency A-Z; "
    "source keys A-Z; row tuples use the sorted union of CSV column names and are "
    "listed lexicographically with duplicates repeated; top awards by value descending "
    "then date, description, agency, supplier and reference ascending. No timestamp is "
    "read, so repeated runs are byte-identical."
)


class DiffError(Exception):
    """The two snapshots cannot be compared; the CLI reports it and exits 2."""


# ---------------------------------------------------------------------------
# Snapshot resolution and loading


def resolve_snapshot(arg: str, data_dir: str) -> str:
    """A snapshot date under ``data_dir`` (``2026-11-06``) or a directory path."""
    if DATE_RE.match(arg):
        path = os.path.join(data_dir, arg)
        if not os.path.isdir(path):
            raise DiffError(f"snapshot not found: {path} (no dated directory under {data_dir})")
    elif os.path.isdir(arg):
        path = arg
    elif os.path.isdir(os.path.join(ROOT, arg)):
        path = os.path.join(ROOT, arg)
    else:
        raise DiffError(f"snapshot not found: {arg} (expected a date under data/ or a snapshot directory)")
    path = os.path.normpath(path)
    if not os.path.isfile(os.path.join(path, "catalogue.json")):
        raise DiffError(f"{path}: no catalogue.json — not a snapshot directory")
    return path


def default_snapshots(data_dir: str) -> tuple:
    """The two most recent dated snapshot directories under ``data_dir``."""
    names = build.snapshot_dirs(data_dir)
    if len(names) < 2:
        found = ", ".join(names) if names else "none"
        raise DiffError(
            f"need two dated snapshots under {data_dir} (found {len(names)}: {found}); "
            "take another snapshot with refresh.py, or pass two snapshot dates or paths")
    return os.path.join(data_dir, names[-2]), os.path.join(data_dir, names[-1])


def label_for(snapshot_dir: str) -> str:
    return os.path.basename(os.path.normpath(snapshot_dir))


def load_catalogue(snapshot_dir: str) -> list:
    path = os.path.join(snapshot_dir, "catalogue.json")
    try:
        with open(path, encoding="utf-8") as fh:
            rows = json.load(fh)
    except (OSError, ValueError) as exc:
        raise DiffError(f"{path}: {exc}") from exc
    if not isinstance(rows, list):
        raise DiffError(f"{path}: expected a JSON list of dataset records")
    return rows


def load_manifest(snapshot_dir: str) -> dict:
    path = os.path.join(snapshot_dir, "manifest.json")
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding="utf-8") as fh:
            manifest = json.load(fh)
    except (OSError, ValueError) as exc:
        raise DiffError(f"{path}: {exc}") from exc
    if not isinstance(manifest, dict):
        raise DiffError(f"{path}: expected a JSON object")
    return manifest


# ---------------------------------------------------------------------------
# Catalogue diff


def _catalogue_value(record: dict, field: str):
    if field in BOOL_FIELDS:
        return bool(record.get(field))
    value = record.get(field)
    return value if isinstance(value, str) else ("" if value is None else str(value))


def _agency(record: dict) -> str:
    return (record.get("managedByAgencyName") or "").strip()


def _dataset_brief(record: dict) -> dict:
    return {
        "datasetId": record.get("datasetId") or "",
        "name": record.get("name") or "",
        "agency": _agency(record),
        "format": (record.get("format") or "").strip(),
    }


def _agency_breakdown(entries: list) -> list:
    counts = collections.Counter(entry["agency"] for entry in entries)
    ordered = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return [{"agency": agency, "count": count} for agency, count in ordered]


def diff_catalogue(from_rows: list, to_rows: list) -> dict:
    from_by_id = {r.get("datasetId") or "": r for r in from_rows}
    to_by_id = {r.get("datasetId") or "": r for r in to_rows}
    added_ids = sorted(set(to_by_id) - set(from_by_id))
    removed_ids = sorted(set(from_by_id) - set(to_by_id))
    shared_ids = sorted(set(from_by_id) & set(to_by_id))

    added = [_dataset_brief(to_by_id[i]) for i in added_ids]
    removed = [_dataset_brief(from_by_id[i]) for i in removed_ids]

    changed = []
    for dataset_id in shared_ids:
        old, new = from_by_id[dataset_id], to_by_id[dataset_id]
        fields = {}
        for field in CATALOGUE_FIELDS:
            old_value, new_value = _catalogue_value(old, field), _catalogue_value(new, field)
            if old_value != new_value:
                fields[field] = {"from": old_value, "to": new_value}
        if fields:
            entry = _dataset_brief(new)
            entry["changes"] = fields
            changed.append(entry)

    return {
        "added": added,
        "removed": removed,
        "changed": changed,
        "counts": {"added": len(added), "removed": len(removed), "changed": len(changed)},
        "byAgency": {"added": _agency_breakdown(added), "removed": _agency_breakdown(removed)},
    }


# ---------------------------------------------------------------------------
# Source row diff


def _read_source_rows(snapshot_dir: str, key: str, info: dict) -> tuple:
    """Read the CSV a manifest entry points at with the build's CSV reader."""
    rel = info.get("file") or ""
    if not rel:
        raise DiffError(f"{snapshot_dir}: manifest source {key!r} has no file path")
    path = os.path.join(snapshot_dir, rel)
    if not os.path.isfile(path):
        raise DiffError(f"{snapshot_dir}: manifest lists {rel} for source {key!r} but the file is missing")
    try:
        fieldnames, rows = build.read_csv_rows(path)
    except OSError as exc:
        raise DiffError(f"{path}: {exc}") from exc
    return rel, fieldnames, rows


def _row_tuple(row: dict, columns: list) -> tuple:
    return tuple(row.get(column) or "" for column in columns)


def _award_rank(award: dict) -> tuple:
    value = award["value"]
    rank_value = value if isinstance(value, (int, float)) else float("-inf")
    return (-rank_value, award["date"], award["title"], award["agency"], award["party"], award["ref"])


def _normalise_total(total):
    if isinstance(total, float) and total.is_integer():
        return int(total)
    return total


def diff_source(key: str, from_dir: str, from_info: dict, to_dir: str, to_info: dict) -> dict:
    from_rel, from_fields, from_rows = _read_source_rows(from_dir, key, from_info)
    to_rel, to_fields, to_rows = _read_source_rows(to_dir, key, to_info)

    columns = sorted(set(from_fields) | set(to_fields))
    from_counter = collections.Counter(_row_tuple(row, columns) for row in from_rows)
    to_counter = collections.Counter(_row_tuple(row, columns) for row in to_rows)
    # Multiset difference: a row present twice in FROM and once in TO is one
    # removed row; a row duplicated in both snapshots changes nothing.
    added_tuples = sorted((to_counter - from_counter).elements())
    removed_tuples = sorted((from_counter - to_counter).elements())
    added = [dict(zip(columns, values)) for values in added_tuples]
    removed = [dict(zip(columns, values)) for values in removed_tuples]

    result = {
        "status": "both",
        "title": to_info.get("title") or from_info.get("title") or "",
        "publisher": to_info.get("publisher") or from_info.get("publisher") or "",
        "file": to_rel,
        "columns": columns,
        "columnsChanged": from_fields != to_fields,
        "rows": {"from": len(from_rows), "to": len(to_rows)},
        "addedRows": len(added),
        "removedRows": len(removed),
        "added": added,
        "removed": removed,
    }

    if key == GEBIZ_KEY:
        normalised = build.normalise_gebiz(added)
        awards = [record for record in normalised if record["kind"] == "contract"]
        valued = [record for record in awards if isinstance(record["value"], (int, float))]
        total = _normalise_total(sum(record["value"] for record in valued))
        top = sorted(awards, key=_award_rank)[:TOP_AWARDS]
        result["awards"] = {
            "unit": "SGD",
            "count": len(awards),
            "total": total,
            "withoutValue": len(awards) - len(valued),
            "top": [
                {
                    "description": record["title"],
                    "agency": record["agency"],
                    "supplier": record["party"],
                    "date": record["date"],
                    "value": record["value"],
                }
                for record in top
            ],
        }
    return result


def whole_source(key: str, info: dict, snapshot_dir: str, status: str) -> dict:
    """A source present in only one snapshot: reported as a whole add/remove."""
    rel, fieldnames, rows = _read_source_rows(snapshot_dir, key, info)
    listed = len(rows)
    return {
        "status": status,
        "title": info.get("title") or "",
        "publisher": info.get("publisher") or "",
        "file": rel,
        "columns": sorted(fieldnames),
        "columnsChanged": False,
        "rows": {"from": listed, "to": 0} if status == "removed" else {"from": 0, "to": listed},
        "addedRows": listed if status == "added" else 0,
        "removedRows": listed if status == "removed" else 0,
        "added": [],
        "removed": [],
    }


def diff_sources(from_dir: str, to_dir: str, from_manifest: dict, to_manifest: dict) -> dict:
    from_sources = from_manifest.get("sources") or {}
    to_sources = to_manifest.get("sources") or {}
    out = {}
    for key in sorted(set(from_sources) | set(to_sources)):
        if key in from_sources and key in to_sources:
            out[key] = diff_source(key, from_dir, from_sources[key], to_dir, to_sources[key])
        elif key in to_sources:
            out[key] = whole_source(key, to_sources[key], to_dir, "added")
        else:
            out[key] = whole_source(key, from_sources[key], from_dir, "removed")
    return out


# ---------------------------------------------------------------------------
# Whole result


def build_summary(catalogue: dict, sources_diff: dict) -> dict:
    awards = (sources_diff.get(GEBIZ_KEY) or {}).get("awards") or {"count": 0, "total": 0}
    return {
        "datasetsAdded": catalogue["counts"]["added"],
        "datasetsRemoved": catalogue["counts"]["removed"],
        "datasetsChanged": catalogue["counts"]["changed"],
        "newContractAwards": awards["count"],
        "newContractAwardsValue": awards["total"],
        "newContractAwardsCurrency": "SGD",
    }


def diff_snapshots(from_dir: str, to_dir: str) -> dict:
    """Compare two snapshot directories and return the machine-readable result."""
    from_catalogue = load_catalogue(from_dir)
    to_catalogue = load_catalogue(to_dir)
    catalogue = diff_catalogue(from_catalogue, to_catalogue)
    sources_diff = diff_sources(from_dir, to_dir, load_manifest(from_dir), load_manifest(to_dir))
    return {
        "from": label_for(from_dir),
        "to": label_for(to_dir),
        "catalogue": catalogue,
        "sources": sources_diff,
        "summary": build_summary(catalogue, sources_diff),
    }


# ---------------------------------------------------------------------------
# Markdown report


def _one_line(text) -> str:
    return re.sub(r"\s+", " ", "" if text is None else str(text)).strip()


def _cell(text) -> str:
    text = _one_line(text)
    return text.replace("|", "\\|") if text else "—"


def _code(text, limit: int = 200) -> str:
    text = _one_line(text).replace("`", "'")
    if not text:
        return "_(empty)_"
    if len(text) > limit:
        text = text[:limit - 1].rstrip() + "\u2026"
    return "`" + text + "`"


def _fmt_sgd(value) -> str:
    value = 0 if value is None else value
    if isinstance(value, float) and not value.is_integer():
        body = f"{abs(value):,.2f}"
    else:
        body = f"{abs(int(value)):,}"
    return ("-S$" if value < 0 else "S$") + body


def _fmt_number(value) -> str:
    if value is None:
        return "—"
    if isinstance(value, float) and not value.is_integer():
        return f"{value:,.2f}"
    return f"{int(value):,}"


def summary_line(result: dict) -> str:
    summary = result["summary"]
    return (
        f"{summary['datasetsAdded']} datasets added, {summary['datasetsRemoved']} removed, "
        f"{summary['datasetsChanged']} changed; {summary['newContractAwards']} new contract awards "
        f"worth {_fmt_sgd(summary['newContractAwardsValue'])}"
    )


def _table(header: list, rows: list) -> list:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines.extend("| " + " | ".join(cells) + " |" for cells in rows)
    return lines


def _row_table(columns: list, rows: list, shown: int) -> list:
    lines = _table(["#"] + [_cell(column) for column in columns], [
        [str(index)] + [_cell(row.get(column, "")) for column in columns]
        for index, row in enumerate(rows[:shown], 1)
    ])
    if len(rows) > shown:
        lines.append("")
        lines.append(f"_{len(rows) - shown} more row(s) in the JSON output._")
    return lines


def _render_catalogue(result: dict) -> list:
    catalogue = result["catalogue"]
    counts = catalogue["counts"]
    lines = ["## Catalogue", ""]
    lines.append(f"- Datasets added: {counts['added']}")
    lines.append(f"- Datasets removed: {counts['removed']}")
    lines.append(f"- Datasets changed: {counts['changed']}")

    lines += ["", f"### Added datasets ({counts['added']})", ""]
    if catalogue["added"]:
        for entry in catalogue["added"]:
            lines.append(
                f"- `{_one_line(entry['datasetId'])}` — {_cell(entry['name'])} · "
                f"{_cell(entry['agency'])} · {_cell(entry['format'])}")
    else:
        lines.append("_none_")

    lines += ["", f"### Removed datasets ({counts['removed']})", ""]
    if catalogue["removed"]:
        for entry in catalogue["removed"]:
            lines.append(
                f"- `{_one_line(entry['datasetId'])}` — {_cell(entry['name'])} · "
                f"{_cell(entry['agency'])} · {_cell(entry['format'])}")
    else:
        lines.append("_none_")

    lines += ["", f"### Changed datasets ({counts['changed']})", ""]
    if catalogue["changed"]:
        for entry in catalogue["changed"]:
            lines.append(
                f"- `{_one_line(entry['datasetId'])}` — {_cell(entry['name'])} ({_cell(entry['agency'])})")
            for field in CATALOGUE_FIELDS:
                if field not in entry["changes"]:
                    continue
                change = entry["changes"][field]
                lines.append(f"  - `{field}`: {_code(change['from'])} → {_code(change['to'])}")
    else:
        lines.append("_none_")

    lines += ["", "### Added by agency", ""]
    breakdown = catalogue["byAgency"]["added"]
    if breakdown:
        lines += _table(["Agency", "Datasets added"],
                        [[_cell(entry["agency"]), str(entry["count"])] for entry in breakdown])
    else:
        lines.append("_none_")

    lines += ["", "### Removed by agency", ""]
    breakdown = catalogue["byAgency"]["removed"]
    if breakdown:
        lines += _table(["Agency", "Datasets removed"],
                        [[_cell(entry["agency"]), str(entry["count"])] for entry in breakdown])
    else:
        lines.append("_none_")
    return lines


def _render_source(key: str, info: dict, result: dict) -> list:
    heading = key
    if info["title"]:
        heading += f" — {_cell(info['title'])}"
    if info["publisher"]:
        heading += f" ({_cell(info['publisher'])})"
    lines = [f"### {heading}", ""]

    if info["status"] == "added":
        lines.append(f"- Whole source added in {result['to']}: {info['rows']['to']:,} rows, "
                     f"`{_one_line(info['file'])}`")
        return lines
    if info["status"] == "removed":
        lines.append(f"- Whole source removed in {result['to']} (present in {result['from']} only): "
                     f"{info['rows']['from']:,} rows, `{_one_line(info['file'])}`")
        return lines

    lines.append(
        f"- Rows: {info['rows']['from']:,} in {result['from']} → {info['rows']['to']:,} in {result['to']} "
        f"({info['addedRows']:,} added, {info['removedRows']:,} removed)")
    if info["columnsChanged"]:
        lines.append("- CSV header changed between snapshots; rows compare on the union of both headers")

    awards = info.get("awards")
    if awards is not None:
        lines.append(
            f"- New contract awards: {awards['count']:,}, worth {_fmt_sgd(awards['total'])}")
        if awards["withoutValue"]:
            lines.append(f"- New contract awards without a numeric amount: {awards['withoutValue']:,}")
        if awards["top"]:
            lines += ["", "Top new contract awards by value:", ""]
            lines += _table(
                ["#", "Description", "Agency", "Supplier", "Award date", "Value (SGD)"],
                [[str(index), _cell(award["description"]), _cell(award["agency"]),
                  _cell(award["supplier"]), _cell(award["date"]), _fmt_number(award["value"])]
                 for index, award in enumerate(awards["top"], 1)])

    if info["addedRows"]:
        lines += ["", f"Added rows ({info['addedRows']:,}):", ""]
        lines += _row_table(info["columns"], info["added"], ROWS_SHOWN)
    if info["removedRows"]:
        lines += ["", f"Removed rows ({info['removedRows']:,}):", ""]
        lines += _row_table(info["columns"], info["removed"], ROWS_SHOWN)
    if not info["addedRows"] and not info["removedRows"]:
        lines.append("- Row changes: none")
    return lines


def _render_sources(result: dict) -> list:
    lines = ["## Contracts and other sources", ""]
    if not result["sources"]:
        lines.append("_no sources recorded in either manifest_")
        return lines
    for index, key in enumerate(sorted(result["sources"])):
        if index:
            lines.append("")
        lines += _render_source(key, result["sources"][key], result)
    return lines


def render_markdown(result: dict) -> str:
    lines = [
        f"# Snapshot diff: {result['from']} → {result['to']}",
        "",
        summary_line(result),
        "",
    ]
    lines += _render_catalogue(result)
    lines.append("")
    lines += _render_sources(result)
    lines += ["", "---", "", ORDERING_NOTE]
    return "\n".join(lines) + "\n"


def render_json(result: dict) -> str:
    return json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2) + "\n"


# ---------------------------------------------------------------------------
# CLI


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="diff_snapshots.py",
        description="Change history between two dated snapshots: catalogue and source row diff.",
        epilog="usage: python3 diff_snapshots.py [FROM] [TO] [--json PATH] — FROM and TO are "
               "snapshot dates under data/ (e.g. 2026-11-06) or snapshot directory paths; "
               "with no arguments the two most recent snapshot dirs under data/ are used.",
    )
    parser.add_argument("snapshots", nargs="*", metavar="SNAPSHOT",
                        help="FROM and TO snapshot dates under data/ or directory paths "
                             "(default: the two most recent snapshots under data/)")
    parser.add_argument("--json", dest="json_path", metavar="PATH",
                        help="also write the machine-readable result as JSON to PATH")
    return parser


def main(argv=None, data_dir=None) -> int:
    args = _parser().parse_args(argv)
    data_dir = data_dir or DATA_DIR
    try:
        if len(args.snapshots) == 0:
            from_dir, to_dir = default_snapshots(data_dir)
        elif len(args.snapshots) == 2:
            from_dir = resolve_snapshot(args.snapshots[0], data_dir)
            to_dir = resolve_snapshot(args.snapshots[1], data_dir)
        else:
            raise DiffError(
                "give no snapshot arguments (the two most recent snapshots under data/) "
                "or exactly two: FROM and TO")
        result = diff_snapshots(from_dir, to_dir)
    except DiffError as exc:
        print(f"diff_snapshots.py: error: {exc}", file=sys.stderr)
        return EXIT_USAGE

    report = render_markdown(result)
    sys.stdout.write(report)
    if args.json_path:
        try:
            with open(args.json_path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(render_json(result))
        except OSError as exc:
            print(f"diff_snapshots.py: error: cannot write {args.json_path}: {exc}", file=sys.stderr)
            return EXIT_USAGE
        print(f"wrote {args.json_path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
