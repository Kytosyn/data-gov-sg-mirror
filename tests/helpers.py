"""Shared paths, fixtures and reference implementations for the test suite.

Everything here is stdlib only and offline: tests read the committed snapshot in
``data/2027-01-01`` and the recorded API fixtures in ``tests/fixtures/api``.
"""
from __future__ import annotations

import contextlib
import csv
import datetime as dt
import hashlib
import io
import json
import os
import re
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import build  # noqa: E402
import refresh  # noqa: E402
import sources  # noqa: E402

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
FIXTURE_DIR = os.path.join(TESTS_DIR, "fixtures", "api")
SNAPSHOT_NAME = "2027-01-01"
SNAPSHOT_DIR = os.path.join(ROOT, "data", SNAPSHOT_NAME)
INDEX_PATH = os.path.join(ROOT, "index.html")
TEMPLATE_PATH = os.path.join(ROOT, "templates", "explorer.html")

# CSV header of each public-money source, as published on data.gov.sg.
SOURCE_FIELDS = {
    "gebiz_procurement": [
        "tender_no", "tender_description", "agency", "award_date",
        "tender_detail_status", "supplier_name", "awarded_amt",
    ],
    "sla_tender_results": [
        "year", "property_location", "mode_of_allocation", "land_area", "gross_floor_area",
        "tendered_uses", "tenure", "closing_date", "award_date", "awarded_usage",
        "award_value_per_month_for_the_first_term_tenancy", "successful_bidder",
    ],
    "government_total_expenditure": [
        "financial_year", "actual_revised_estimated", "sector", "ministry", "type",
        "amount_in_millions", "percent_of_gdp",
    ],
    "government_fiscal_position": [
        "year_of_balance", "actual_revised_estimated", "category", "item",
        "amount_in_millions", "percent_of_GDP",
    ],
}

# Field names in the payload the UI filters on, in template order.
VIEW_KINDS = ["dataset", "contract", "tender", "budget"]


def read_bytes(path: str) -> bytes:
    with open(path, "rb") as fh:
        return fh.read()


def read_text(path: str) -> str:
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def read_fixture_bytes(name: str) -> bytes:
    return read_bytes(os.path.join(FIXTURE_DIR, name))


def read_fixture_json(name: str):
    return json.loads(read_fixture_bytes(name).decode("utf-8"))


def read_csv_fixture(name: str) -> list:
    """Read a recorded CSV fixture into a list of dicts."""
    text = read_fixture_bytes(name).decode("utf-8-sig")
    return list(csv.DictReader(io.StringIO(text)))


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def quiet(fn, *args, **kwargs):
    """Call fn with stdout suppressed so test output stays clean."""
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


def dataset_record(dataset_id: str, name: str, agency: str = "Agency One",
                   fmt: str = "CSV", updated: str = "2026-06-01T00:00:00+08:00", **extra):
    """A catalogue record in the shape the data.gov.sg listing API returns."""
    rec = {
        "datasetId": dataset_id,
        "name": name,
        "description": "fixture record",
        "format": fmt,
        "lastUpdatedAt": updated,
        "managedByAgencyName": agency,
        "createdAt": "2024-01-01T00:00:00+08:00",
        "status": "active",
        "isDeprecated": False,
    }
    rec.update(extra)
    return rec


def make_fixture_snapshot(dirpath: str, datasets=None, source_rows=None) -> str:
    """Write a minimal self-consistent snapshot into ``dirpath``.

    ``dirpath`` must end in a YYYY-MM-DD name (the builder reads the snapshot
    date from the directory name).
    """
    os.makedirs(os.path.join(dirpath, "sources"), exist_ok=True)
    if datasets is None:
        datasets = [dataset_record("d_00000000000000000000000000000001", "Sample Dataset One")]

    catalogue_bytes = json.dumps(datasets, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    with open(os.path.join(dirpath, "catalogue.json"), "wb") as fh:
        fh.write(catalogue_bytes)

    source_rows = source_rows or {}
    manifest_sources = {}
    for src in sources.SOURCES:
        key = src["key"]
        rows = source_rows.get(key, [])
        fields = SOURCE_FIELDS[key]
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({f: row.get(f, "") for f in fields})
        data = buf.getvalue().encode("utf-8")
        with open(os.path.join(dirpath, "sources", src["file"]), "wb") as fh:
            fh.write(data)
        manifest_sources[key] = {
            "datasetId": src["dataset_id"],
            "title": src["title"],
            "publisher": src["publisher"],
            "file": "sources/" + src["file"],
            "url": sources.DOWNLOAD_INITIATE_URL.format(dataset_id=src["dataset_id"]),
            "records": len(rows),
            "sha256": sha256(data),
        }

    manifest = {
        "snapshot": os.path.basename(os.path.normpath(dirpath)),
        "generatedBy": "refresh.py",
        "licence": "Singapore Open Data Licence version 1.0",
        "licenceUrl": "https://data.gov.sg/open-data-licence",
        "catalogue": {
            "url": sources.CATALOGUE_PAGE_URL,
            "pages": 1,
            "records": len(datasets),
            "file": "catalogue.json",
            "sha256": sha256(catalogue_bytes),
        },
        "sources": manifest_sources,
    }
    manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    with open(os.path.join(dirpath, "manifest.json"), "wb") as fh:
        fh.write(manifest_bytes)
    return dirpath


# Hostile strings for the escaping tests (rendered into a fixture page and
# loaded in a real headless browser by tests/test_ui.py).
HOSTILE_NAME = 'Bad <img src=x onerror="window.__xss=1"> & "quoted" </script><script>window.__xss=9</script>'
HOSTILE_AGENCY = 'Agency <b>bold</b> & "co"'
HOSTILE_DATE = '<img src=y onerror="window.__xss=2">'
HOSTILE_DESC = 'Description <img src=d onerror="window.__xss=4"> & "dq" glossarytoken </script><script>window.__xss=13</script>'
HOSTILE_FORMAT = '<b>fmt</b>'


def make_hostile_snapshot(base_dir: str) -> str:
    """Write a snapshot whose data strings try to break out of the DOM."""
    snap = os.path.join(base_dir, "2027-01-01")
    datasets = [
        dataset_record(
            "d_evil0001", HOSTILE_NAME, agency=HOSTILE_AGENCY, updated=HOSTILE_DATE,
            coverageStart='<svg onload="window.__xss=3">', coverageEnd="<b>end</b>",
            isDeprecated=True, description=HOSTILE_DESC, format=HOSTILE_FORMAT,
        ),
        dataset_record("<b id=z>", "Dataset With Hostile ID", agency=HOSTILE_AGENCY,
                       description="plain description for search"),
        dataset_record("d_00000000000000000000000000000003", "Sample Dataset Three",
                       description="third description"),
    ]
    source_rows = {
        "gebiz_procurement": [
            {"tender_no": "REF<script>window.__xss=5</script>", "tender_description": HOSTILE_NAME,
             "agency": HOSTILE_AGENCY, "award_date": "6/9/2021", "tender_detail_status": "<u>status</u>",
             "supplier_name": "<i>supplier</i>", "awarded_amt": "1234"},
            {"tender_no": "NOAWARD1", "tender_description": "Tender <img src=q>", "agency": HOSTILE_AGENCY,
             "award_date": "7/9/2021", "tender_detail_status": "Awarded to No Suppliers",
             "supplier_name": "Unknown", "awarded_amt": "0"},
        ],
        "sla_tender_results": [
            {"year": "2004", "property_location": "<x>loc</x>", "mode_of_allocation": "<b>mode</b>",
             "tendered_uses": HOSTILE_NAME, "award_date": "5/18/2004",
             "award_value_per_month_for_the_first_term_tenancy": "1000", "successful_bidder": "<i>bidder</i>"},
        ],
        "government_total_expenditure": [
            {"financial_year": "2025", "actual_revised_estimated": "Actual", "sector": "<svg onload=window.__xss=7>",
             "ministry": HOSTILE_AGENCY, "type": "<em>Operating</em>", "amount_in_millions": "10.5"},
        ],
        "government_fiscal_position": [
            {"year_of_balance": "2025", "actual_revised_estimated": "Revised", "category": "<b>cat</b>",
             "item": "<u>item</u>", "amount_in_millions": "-2"},
        ],
    }
    return make_fixture_snapshot(snap, datasets=datasets, source_rows=source_rows)


# ---------------------------------------------------------------------------
# Committed snapshot, normalised once per test process


_CACHE: dict = {}


def snapshot() -> dict:
    """Normalised view of the committed snapshot (cached for the process)."""
    if not _CACHE:
        catalogue = build.load_catalogue(SNAPSHOT_DIR)
        manifest = build.load_manifest(SNAPSHOT_DIR)
        snapshot_date = dt.date.fromisoformat(SNAPSHOT_NAME)
        datasets = build.normalise_datasets(catalogue, snapshot_date)
        records = build.normalise_records(SNAPSHOT_DIR)
        payload = build.encode_payload(datasets, records, manifest)
        _CACHE.update({
            "catalogue": catalogue,
            "manifest": manifest,
            "datasets": datasets,
            "records": records,
            "payload": payload,
            "snapshot_date": snapshot_date,
        })
    return _CACHE


def extract_payload(html: str) -> dict:
    """Parse the ``const NAME = ...;`` payload lines embedded in index.html."""
    out = {}
    for name in ("META", "AG", "CAT", "NOTE", "UNITS", "KINDS", "D", "R", "TENDER"):
        match = re.search(r"^const %s = (.*);$" % name, html, re.MULTILINE)
        if not match:
            raise AssertionError("payload line for %s not found in HTML" % name)
        out[name] = json.loads(match.group(1))
    return out


# ---------------------------------------------------------------------------
# Independent reference implementation of the explorer's search/filter rules.
# Mirrors templates/explorer.html (ROWS construction + apply()) so the browser
# test can compare real DOM output against numbers computed in Python.


def fresh_bucket(age) -> str:
    """Dataset freshness bucket, mirroring FRESH in templates/explorer.html."""
    if age is None:
        return ""
    if age <= 30:
        return "fresh"
    if age <= 90:
        return "recent"
    if age <= 365:
        return "aging"
    if age <= 730:
        return "old"
    return "stale"


def view_rows() -> list:
    snap = snapshot()
    rows = []
    for d in snap["datasets"]:
        rows.append({
            "kind": "dataset", "title": d["name"], "agency": d["agency"], "cat": d["category"],
            "date": (d["updated"] or "")[:10], "value": None, "unit": "", "party": "",
            "ref": d["id"], "note": "", "desc": d["description"], "age": d["age"],
            "fresh": fresh_bucket(d["age"]),
        })
    for r in snap["records"]:
        rows.append({
            "kind": r["kind"], "title": r["title"], "agency": r["agency"], "cat": r["category"],
            "date": r["date"], "value": r["value"], "unit": r["unit"], "party": r["party"],
            "ref": r["ref"], "note": r["note"], "desc": "", "age": None, "fresh": "",
        })
    for row in rows:
        row["hay"] = " ".join([
            row["title"], row["agency"], row["cat"], row["party"], row["ref"], row["note"], row["desc"],
        ]).lower()
    return rows


def expected_filter(q: str = "", kind: str = "", agency: str = "", cat: str = "",
                    fresh: str = "", dfrom: str = "", dto: str = "",
                    vmin: str = "", vmax: str = "") -> dict:
    """Counts the explorer should show for these filter values (no sorting)."""
    terms = [t for t in (q or "").lower().split() if t]
    vmin_f = float(vmin) if vmin not in ("", None) else None
    vmax_f = float(vmax) if vmax not in ("", None) else None
    out = []
    for r in view_rows():
        if kind and r["kind"] != kind:
            continue
        if fresh and r["fresh"] != fresh:
            continue
        if agency and r["agency"] != agency:
            continue
        if cat and r["cat"] != cat:
            continue
        if dfrom and r["date"] < dfrom:
            continue
        if dto and r["date"] > dto:
            continue
        if vmin_f is not None or vmax_f is not None:
            if r["value"] is None:
                continue
            if vmin_f is not None and r["value"] < vmin_f:
                continue
            if vmax_f is not None and r["value"] > vmax_f:
                continue
        if any(term not in r["hay"] for term in terms):
            continue
        out.append(r)
    return {
        "total": len(out),
        "byKind": {k: sum(1 for r in out if r["kind"] == k) for k in VIEW_KINDS},
        "agencies": len({r["agency"] for r in out}),
        "rows": out,
    }


# ---------------------------------------------------------------------------
# Headless-browser UI check: Chrome lookup and expectation object
#
# Shared by tests/test_ui.py (file:// page) and verify_deploy.py (the same page
# served over HTTP, locally or from a live deployment).


def find_chrome() -> str | None:
    """First usable Chromium/Chrome binary on this host, or None."""
    candidates = []
    if os.environ.get("CHROME"):
        candidates.append(os.environ["CHROME"])
    pw = os.path.expanduser("~/.cache/ms-playwright")
    if os.path.isdir(pw):
        for entry in sorted(os.listdir(pw), reverse=True):
            if entry.startswith("chromium-"):
                candidates.append(os.path.join(pw, entry, "chrome-linux64", "chrome"))
            if entry.startswith("chromium_headless_shell-"):
                candidates.append(os.path.join(pw, entry, "chrome-headless-shell-linux64", "chrome-headless-shell"))
    for name in ("chromium", "chromium-browser", "google-chrome", "chrome"):
        found = shutil.which(name)
        if found:
            candidates.append(found)
    return next((c for c in candidates if os.path.exists(c)), None)


# Queries the browser check runs, as (name, UI filter values) pairs.
UI_QUERIES = [
    ("search_cctv", {"q": "cctv"}),
    ("search_cctv_upper", {"q": "CCTV"}),
    ("search_multiword", {"q": "ministry budget"}),
    ("kind_contract", {"kind": "contract"}),
    ("kind_dataset", {"kind": "dataset"}),
    ("kind_tender", {"kind": "tender"}),
    ("kind_budget", {"kind": "budget"}),
    ("agency_contracts", {"kind": "contract", "agency": "Land Transport Authority"}),
    ("agency_datasets", {"kind": "dataset", "agency": "Singapore Department of Statistics"}),
    ("state_property_asc", {"cat": "State property", "sort": "value-asc"}),
    ("state_property_desc", {"cat": "State property", "sort": "value-desc"}),
    ("contracts_2026", {"kind": "contract", "dfrom": "2026-01-01"}),
    ("contracts_1m_10m", {"kind": "contract", "vmin": "1000000", "vmax": "10000000"}),
    ("budget_ge_1bn", {"kind": "budget", "vmin": "1000000000"}),
    ("date_range_budget", {"kind": "budget", "dfrom": "2020-01-01", "dto": "2025-12-31"}),
    ("search_and_filter", {"q": "singapore", "kind": "dataset", "cat": "CSV"}),
    # Description search: "glossary" matches 9 dataset descriptions and 0 rows
    # on the pre-Polish haystack (title/agency/category/party/ref/note).
    ("search_description_glossary", {"q": "glossary"}),
    ("search_description_glossary_datasets", {"q": "glossary", "kind": "dataset"}),
    ("fresh_fresh", {"fresh": "fresh"}),
    ("fresh_stale_datasets", {"kind": "dataset", "fresh": "stale"}),
    ("empty", {"q": "zzzz-no-such-record-xyz"}),
]


def full_ui_expectations() -> dict:
    """Expectation object for ``ui_browser_check.mjs full`` (``--expect`` JSON).

    Every count is recomputed from the committed snapshot with expected_filter(),
    so the browser test compares real DOM output against independent Python
    arithmetic. The sanity assertions here keep both the UI test and the deploy
    verification pinned to the committed data.
    """
    payload = snapshot()["payload"]
    meta = payload["META"]
    initial_matching = len(payload["D"]) + len(payload["R"])
    queries = []
    for name, filters in UI_QUERIES:
        expected = expected_filter(**{k: v for k, v in filters.items() if k != "sort"})
        if name != "empty":
            assert expected["total"] > 0, "query %s matches nothing" % name
        entry = {
            "name": name,
            "filters": filters,
            "total": expected["total"],
            "byKind": expected["byKind"],
            "agencies": expected["agencies"],
        }
        if name.startswith("state_property"):
            values = [r["value"] for r in expected["rows"]]
            entry["numeric"] = sum(1 for v in values if v is not None)
            entry["nulls"] = sum(1 for v in values if v is None)
        queries.append(entry)

    by_name = {q["name"]: q for q in queries}
    assert by_name["search_cctv"]["total"] == 33
    assert by_name["search_cctv"]["total"] == by_name["search_cctv_upper"]["total"]
    assert by_name["kind_contract"]["total"] == 17825
    assert by_name["kind_contract"]["total"] == meta["byKind"]["contract"]
    assert by_name["state_property_asc"]["total"] == 589
    assert by_name["state_property_asc"]["numeric"] == 521
    # Description search is real: the term only appears in dataset descriptions.
    assert by_name["search_description_glossary"]["total"] == 9
    assert by_name["search_description_glossary"]["total"] == \
        by_name["search_description_glossary_datasets"]["total"]
    # Freshness buckets (README age table): 449 / 2,769 / 719 / 342 / 1,349.
    assert by_name["fresh_fresh"]["total"] == 449
    assert by_name["fresh_stale_datasets"]["total"] == 1349
    assert by_name["empty"]["total"] == 0

    freshness = {key: expected_filter(fresh=key)["total"]
                 for key in ("fresh", "recent", "aging", "old", "stale")}
    assert sum(freshness.values()) == meta["datasets"]

    catalogue = snapshot()["catalogue"]
    dataset = next(r for r in catalogue if r.get("coverageStart") and r.get("coverageEnd")
                   and (r.get("description") or "").strip())
    assert expected_filter(q=dataset["datasetId"], kind="dataset")["total"] == 1
    deprecated = next(r for r in catalogue if r.get("isDeprecated"))
    assert expected_filter(q=deprecated["datasetId"], kind="dataset")["total"] == 1
    description = re.sub(r"\s+", " ", dataset.get("description") or "").strip()
    shown = description if len(description) <= 280 else description[:279] + "\u2026"

    return {
        "meta": meta,
        "agencies": payload["AG"],
        "categories": payload["CAT"],
        "initialMatching": initial_matching,
        "queries": queries,
        "freshness": freshness,
        "dataset": {
            "id": dataset["datasetId"], "name": dataset["name"],
            "covStart": dataset["coverageStart"], "covEnd": dataset["coverageEnd"],
            "format": dataset["format"],
            "description": shown, "descriptionFull": description,
        },
        "deprecated": {"id": deprecated["datasetId"], "name": deprecated["name"]},
    }


# ---------------------------------------------------------------------------
# Shareable deep links (URL hash): expectation object for the "hash" UI mode
#
# The view is encoded in location.hash as URL-encoded key=value pairs:
#   q, kind, agency, cat, fresh, dfrom, dto, vmin, vmax, sort, page
# Empty and default values are omitted (empty q/kind, sort=date-desc, page=0).
# ---------------------------------------------------------------------------

HASH_KEYS = ["q", "kind", "agency", "cat", "fresh", "dfrom", "dto", "vmin", "vmax", "sort", "page"]
HASH_DEFAULT_SORT = "date-desc"


def expected_value_desc(rows: list) -> list:
    """Rows ordered by value high→low with blanks last, ties in payload order.

    Mirrors the ``value-desc`` branch of ``compare()`` in ``templates/explorer.html``
    (a stable sort where a missing value counts as -Infinity).
    """
    return sorted(rows, key=lambda r: (0, -r["value"]) if r["value"] is not None else (1, 0))


def hash_ui_expectations() -> dict:
    """Expectation object for ``ui_browser_check.mjs hash``.

    Counts come from ``expected_filter()`` over the committed snapshot, so the
    browser assertions compare the URL-hash views against independent Python
    arithmetic.
    """
    payload = snapshot()["payload"]
    meta = payload["META"]
    total = len(payload["D"]) + len(payload["R"])
    pages_all = max(1, (total + 99) // 100)

    lta = expected_filter(q="lta", kind="contract")
    ordered = expected_value_desc(lta["rows"])
    assert lta["total"] == 3514, lta["total"]
    assert len(ordered) == 3514
    assert ordered[0]["value"] >= ordered[1]["value"]
    assert len(ordered) > 200

    agency = expected_filter(q="lta", kind="contract", agency="Land Transport Authority")
    assert agency["total"] == 697, agency["total"]

    vrange = expected_filter(kind="contract", vmin="100000000", vmax="200000000")
    drange = expected_filter(kind="contract", dfrom="2025-01-01", dto="2025-12-31")
    stale = expected_filter(kind="dataset", fresh="stale")
    cat = "Construction & works"
    cat_contracts = expected_filter(kind="contract", cat=cat)
    assert vrange["total"] == 142, vrange["total"]
    assert drange["total"] == 3830, drange["total"]
    assert stale["total"] == 1349, stale["total"]
    assert cat_contracts["total"] == 2939, cat_contracts["total"]

    return {
        "meta": meta,
        "initialMatching": total,
        "pagesAll": pages_all,
        "lastPageRows": total - (pages_all - 1) * 100,
        "ltaContract": lta["total"],
        "ltaContractPages": (lta["total"] + 99) // 100,
        "ltaAgency": agency["total"],
        "firstTitle": ordered[0]["title"],
        "page2FirstTitle": ordered[100]["title"],
        "vrange": vrange["total"],
        "drange": drange["total"],
        "stale": stale["total"],
        "cat": cat,
        "catContracts": cat_contracts["total"],
    }


# ---------------------------------------------------------------------------
# Tender-level rollup: expectation object for the "tender" UI mode
#
# One contract row is one GeBIZ award LINE; the tender is the unit a
# business-development user asks about. build.tender_rollup() sums the award
# lines per tender `ref` and embeds them as the payload const TENDER; the
# explorer mirrors that rollup in TENDER_TOTALS. Everything below recomputes
# the rollup and the sort orders from the committed snapshot, independently of
# build.py, so the browser assertions compare real DOM output against Python
# arithmetic.

TENDER_SORT = "tender-value-desc"
ALL_SORTS = ["date-desc", "date-asc", "value-desc", "value-asc", TENDER_SORT, "title-asc", "agency-asc"]


def money(v) -> str:
    """Python mirror of money() in templates/explorer.html (S$ B / M / whole)."""
    if v is None:
        return ""
    a = abs(v)
    if a >= 1e9:
        s = "S$%.2fB" % (a / 1e9)
    elif a >= 1e6:
        s = "S$%.2fM" % (a / 1e6)
    else:
        s = "S$" + format(int(round(a)), ",")
    return ("\u2212" if v < 0 else "") + s


def tender_rollup(rows: list | None = None) -> dict:
    """Per-tender rollup of awarded contract lines, keyed by tender ``ref``.

    Only ``kind == "contract"`` rows with ``unit == "SGD"`` and a non-empty
    ``ref`` participate, so an SLA ``SGD/month`` tender or a budget line never
    enters (or is ranked by) a tender total. Returns
    ``{ref: {"total", "lines", "suppliers" (set), "rows" (list)}}``.
    """
    out: dict = {}
    for r in (view_rows() if rows is None else rows):
        if r["kind"] != "contract" or r["unit"] != "SGD" or not r["ref"]:
            continue
        entry = out.setdefault(r["ref"], {"total": 0, "lines": 0, "suppliers": set(), "rows": []})
        entry["lines"] += 1
        entry["rows"].append(r)
        if r["value"] is not None:
            entry["total"] += r["value"]
        if r["party"]:
            entry["suppliers"].add(r["party"])
    return out


def expected_sort_rows(sort: str) -> list:
    """Rows in the order the explorer's compare() puts them for ``sort``.

    Stable sorts whose ties keep the payload order, matching Array.sort in V8.
    """
    rows = view_rows()
    if sort == "date-desc":
        return sorted(rows, key=lambda r: r["date"], reverse=True)
    if sort == "date-asc":
        return sorted(rows, key=lambda r: r["date"])
    if sort == "value-desc":
        return sorted(rows, key=lambda r: (0, -r["value"]) if r["value"] is not None else (1, 0))
    if sort == "value-asc":
        return sorted(rows, key=lambda r: (0, r["value"]) if r["value"] is not None else (1, 0))
    if sort == "title-asc":
        return sorted(rows, key=lambda r: r["title"].lower())
    if sort == "agency-asc":
        return sorted(rows, key=lambda r: (r["agency"].lower(), r["title"].lower()))
    if sort != TENDER_SORT:
        raise AssertionError("unknown sort %r" % sort)
    roll = tender_rollup(rows)
    contracts = [r for r in rows if r["kind"] == "contract" and r["unit"] == "SGD"]
    others = [r for r in rows if not (r["kind"] == "contract" and r["unit"] == "SGD")]

    def key(r):
        entry = roll[r["ref"]]
        total = entry["total"] if entry["lines"] > 1 else r["value"]
        return (
            -total if total is not None else float("inf"),  # tender total high→low
            r["ref"],                                        # ties by ref A–Z
            -r["value"] if r["value"] is not None else float("inf"),  # lines high→low
            r["title"].lower(),
        )
    ordered_contracts = sorted(contracts, key=key)
    return ordered_contracts + sorted(others, key=lambda r: r["date"], reverse=True)


def tender_ui_expectations() -> dict:
    """Expectation object for ``ui_browser_check.mjs tender``.

    Pins the snapshot's tender-level figures and hands the browser the exact
    expected row order (ref + title) for every sort.
    """
    payload = snapshot()["payload"]
    meta = payload["META"]
    rows = view_rows()
    roll = tender_rollup(rows)
    multi = {ref: e for ref, e in roll.items() if e["lines"] > 1}
    assert len(roll) == 11413, len(roll)
    assert len(multi) == 1669, len(multi)
    assert sum(e["lines"] for e in multi.values()) == 8081
    assert max(e["lines"] for e in roll.values()) == 135

    top_ref, top_entry = sorted(multi.items(), key=lambda kv: (-kv[1]["total"], kv[0]))[0]
    assert top_ref == "HLTHQ0ETT25000104"
    assert top_entry["total"] == 2460920581
    assert top_entry["lines"] == 2 and len(top_entry["suppliers"]) == 2

    # Every tender's total: the rollup for 2+ lines, the line's own value for 1.
    overall = []
    for ref, entry in roll.items():
        total = entry["total"] if entry["lines"] > 1 else entry["rows"][0]["value"]
        overall.append((ref, total, entry))
    overall.sort(key=lambda item: (-item[1], item[0]))
    assert overall[0][0] == "HLTHQ0ETT25000104"
    assert overall[1][0] == "HLTHQ0ETT24000046"
    assert overall[1][1] == 1814961863 and overall[1][2]["lines"] == 1
    top_single_line = max((t for t in overall if t[2]["lines"] == 1), key=lambda item: item[1])
    assert top_single_line[0] == "HLTHQ0ETT24000046"

    contract_rows = [r for r in rows if r["kind"] == "contract"]
    assert len(contract_rows) == 17825
    assert len(rows) == meta["records"] + meta["datasets"] == 26241

    tender_order = expected_sort_rows(TENDER_SORT)
    first_contracts = tender_order[:4]
    assert [r["ref"] for r in first_contracts] == [
        "HLTHQ0ETT25000104", "HLTHQ0ETT25000104", "HLTHQ0ETT24000046", "LTA000ETT21000084",
    ], [r["ref"] for r in first_contracts]
    assert [r["value"] for r in first_contracts[:2]] == [1713308799, 747611782]

    # The last contract row is followed by the other collections in default order.
    first_other = tender_order[len(contract_rows)]

    sorts = {}
    for sort in ALL_SORTS:
        ordered = expected_sort_rows(sort)
        sorts[sort] = [{"ref": r["ref"], "title": r["title"]} for r in ordered[:4]]
    assert sorts["date-desc"][0]["ref"] != sorts[TENDER_SORT][0]["ref"]
    # The old value sort ranks award LINES (budget lines and grants can sit
    # above them): the biggest single contract line is HLTHQ0ETT24000046.
    value_desc_contracts = [r for r in expected_sort_rows("value-desc") if r["kind"] == "contract"]
    assert value_desc_contracts[0]["ref"] == "HLTHQ0ETT24000046"
    assert sorts[TENDER_SORT][0]["ref"] == "HLTHQ0ETT25000104"  # biggest CONTRACT

    line1, line2 = first_contracts[0], first_contracts[1]
    return {
        "meta": meta,
        "initialMatching": len(rows),
        "contracts": len(contract_rows),
        "pagesAll": max(1, (len(rows) + 99) // 100),
        "pagesContracts": max(1, (len(contract_rows) + 99) // 100),
        "sorts": ALL_SORTS,
        "sortLabels": {
            "date-desc": "Newest first", "date-asc": "Oldest first", "value-desc": "Value high→low",
            "value-asc": "Value low→high", TENDER_SORT: "Tender value high→low",
            "title-asc": "Title A–Z", "agency-asc": "Agency A–Z",
        },
        "tenderSort": TENDER_SORT,
        "refs": len(roll),
        "multiLineRefs": len(multi),
        "maxLines": 135,
        "multiLineRows": sum(e["lines"] for e in multi.values()),
        "top": {
            "ref": top_ref,
            "total": top_entry["total"],
            "money": money(top_entry["total"]),
            "lines": top_entry["lines"],
            "suppliers": len(top_entry["suppliers"]),
            "subline": "Tender total " + money(top_entry["total"]) + " · 2 lines",
        },
        "line1": {"ref": line1["ref"], "title": line1["title"], "party": line1["party"],
                  "value": money(line1["value"])},
        "line2": {"ref": line2["ref"], "title": line2["title"], "party": line2["party"],
                  "value": money(line2["value"])},
        "second": {"ref": overall[1][0], "title": overall[1][2]["rows"][0]["title"],
                   "value": money(overall[1][1])},
        "firstRows": [{"ref": r["ref"], "title": r["title"]} for r in tender_order[:300]],
        "page2": [{"ref": r["ref"], "title": r["title"]} for r in tender_order[100:103]],
        "firstOther": {"ref": first_other["ref"], "title": first_other["title"], "kind": first_other["kind"]},
        "sortsFirstRows": sorts,
    }

