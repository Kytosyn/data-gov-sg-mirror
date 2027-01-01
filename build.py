#!/usr/bin/env python3
"""Build the offline explorer (index.html) from a dated snapshot.

The build is deterministic: the same snapshot directory always produces the
same index.html bytes (no wall-clock time is read, ordering is fixed and the
JSON is emitted with fixed separators).

Usage:
    python3 build.py                   build from the latest data/<date> snapshot
    python3 build.py data/2027-01-01   build from a specific snapshot
    python3 build.py --check           exit 1 if index.html != a fresh build
"""
from __future__ import annotations

import base64
import csv
import datetime as dt
import html as html_lib
import json
import os
import re
import sys
import urllib.parse

import sources

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(ROOT, "data")
TEMPLATE_PATH = os.path.join(ROOT, "templates", "explorer.html")
PRODUCT_CSS_PATH = os.path.join(ROOT, "templates", "explorer.css")
OUTPUT_PATH = os.path.join(ROOT, "index.html")

# Kytosyn design system copies (build inputs, written by sync_design.py).
DESIGN_DIR = os.path.join(ROOT, "templates", "kytosyn")
TOKENS_CSS_PATH = os.path.join(DESIGN_DIR, "tokens.css")
COMPONENTS_CSS_PATH = os.path.join(DESIGN_DIR, "kytosyn-components.css")
FONT_DIR = os.path.join(DESIGN_DIR, "fonts")
FONT_URL_RE = re.compile(r'url\("(\./brand/fonts/([^"]+))"\)')

# Inline SVG favicon: a gold list/table mark on the #0c0f12 base (not a
# government emblem and not the Kytosyn monogram — see docs/ARCHITECTURE.md).
FAVICON_SVG = (
    "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'>"
    "<rect width='32' height='32' rx='7' fill='#0c0f12'/>"
    "<g fill='#D4AF37'>"
    "<rect x='7' y='7' width='18' height='3' rx='1.5'/>"
    "<rect x='7' y='14' width='18' height='3' rx='1.5'/>"
    "<rect x='7' y='21' width='11' height='3' rx='1.5'/>"
    "</g></svg>"
)

KINDS = ["dataset", "contract", "tender", "budget"]
UNITS = ["SGD", "SGD/month"]

# ---------------------------------------------------------------------------
# Procurement category classifier.
#
# Derived, not official: the source only carries the free-text tender
# description, so a record's category is the first keyword group that matches
# its description (case-insensitive, whole words). Records that match no group
# are "Others". The rules are deliberately simple and stable so that the same
# input always receives the same category.
CATEGORY_RULES = [
    ("IT & digital", r"\b(SOFTWARE|APPLICATION|APPLICATIONS|APP|ICT|IT|DIGITAL|DATABASE|ANALYTICS|PLATFORM|NETWORK|CYBER|CLOUD|HARDWARE|COMPUTER|SERVER|WEBSITE|PORTAL|ERP|SAAS|LICENC|LICENS|TELECOM|TELEPHONE|MOBILE|HOSTING|DATA)\b"),
    ("Facilities & estate", r"\b(CLEANING|CONSERVANCY|PEST|SECURITY|FACILITY|FACILITIES|LANDSCAP|HORTICULT|WASTE|LIFT|ESCALATOR|CATERING|HOUSEKEEPING|MAINTENANCE)\b"),
    ("Construction & works", r"\b(CONSTRUCTION|RENOVATION|BUILDING|CIVIL|DEMOLITION|PAINTING|ROOF|ELECTRICAL|MECHANICAL|ADDITION|ALTERATION|UPGRADING|REPAIR|REPLACEMENT|INSTALLATION|WORKS|FLOORING|AIRCON)\b"),
    ("Consultancy & professional", r"\b(CONSULTAN|CONSULTING|ADVISORY|AUDIT|LEGAL|SURVEY|RESEARCH|STUDY|STUDIES|DESIGN|PLANNING|VALUATION|ACTUARIAL|ACCOUNTING|RECRUITMENT)\b"),
    ("Manpower & training", r"\b(TRAINING|COURSE|COURSES|MANPOWER|TEMPORARY|OUTSOURC|STAFF|WORKSHOP|SEMINAR|TUITION)\b"),
    ("Health & medical", r"\b(MEDICAL|HEALTH|CLINIC|HOSPITAL|LABORATORY|PHARMACEUTICAL|DENTAL|NURSING|DRUGS)\b"),
    ("Transport & logistics", r"\b(TRANSPORT|LOGISTIC|FREIGHT|SHUTTLE|COURIER|MOVING|BUS|FERRY|SHIPPING|VEHICLE)\b"),
    ("Goods & equipment", r"\b(SUPPLY|SUPPLIES|SUPPLIER|PURCHASE|DELIVERY OF|GOODS|EQUIPMENT|FURNITURE|UNIFORM|INSTRUMENT)\b"),
]
_CATEGORY_PATTERNS = [(name, re.compile(pattern, re.IGNORECASE)) for name, pattern in CATEGORY_RULES]
OTHER_CATEGORY = "Others"
SLA_CATEGORY = "State property"


def classify_procurement(text: str) -> str:
    """First matching keyword group, else 'Others' (see CATEGORY_RULES)."""
    for name, pattern in _CATEGORY_PATTERNS:
        if pattern.search(text or ""):
            return name
    return OTHER_CATEGORY


# ---------------------------------------------------------------------------
# Procurement agency roll-up ("parent agency").
#
# GeBIZ publishes the agency as one free-text string that mixes a parent body
# with its own sub-units: "Ministry of Finance - Vital",
# "Ministry of Finance-Ministry Headquarter", "Ministry of Finance - Singapore
# Customs", "Judiciary-State Courts", "Prime Minister's Office-Elections
# Department", ... A flat Agency dropdown therefore hides the ministry-level
# question ("what does the Ministry of Finance buy?").
#
# Every GeBIZ procurement row receives a derived `parent` agency. The mapping
# is explicit and deterministic:
#
#   1. AGENCY_PARENT_MAP is the documented table of the 35 sub-unit strings in
#      the 2027-01-01 snapshot and the parent each one rolls up to. It is the
#      single source of truth for the strings actually present in the data.
#   2. The rule "<Parent> - <Sub-unit>" / "<Parent>-<Sub-unit>" covers any
#      other string whose head (before the first " - " or "-") is one of the
#      canonical parent agencies in PARENT_AGENCIES.
#   3. Every other string stands alone: `parent` is the raw string itself
#      (e.g. "Attorney-General's Chambers", "ISEAS - Yusof Ishak Institute" —
#      the latter is a single institution name, not a sub-unit, and "Anglo-
#      Chinese School (Independent)" has a hyphen inside its name).
#
# The raw agency string is never rewritten: `agency` keeps the published value
# (trimmed) and the explorer shows it under the parent in the row subline.
# The catalogue's 74 `managedByAgencyName` values are untouched, and datasets /
# SLA tenders / MOF budget lines carry no parent.
PARENT_AGENCIES = (
    "Info-communications Media Development Authority",
    "Judiciary",
    "Ministry of Culture, Community and Youth",
    "Ministry of Education",
    "Ministry of Finance",
    "Ministry of Health",
    "Ministry of Home Affairs",
    "Ministry of Law",
    "Ministry of Manpower",
    "Ministry of National Development",
    "Ministry of Social and Family Development",
    "Ministry of Trade & Industry",
    "Ministry of Transport",
    "National Environment Agency",
    "Prime Minister's Office",
    "Singapore Sports Council (Sport Singapore)",
)

AGENCY_PARENT_MAP = {
    "Info-communications Media Development Authority - MDA": "Info-communications Media Development Authority",
    "Judiciary-State Courts": "Judiciary",
    "Judiciary-Supreme Court": "Judiciary",
    "Ministry of Culture, Community and Youth - Ministry Headquarter": "Ministry of Culture, Community and Youth",
    "Ministry of Culture, Community and Youth - National Youth Council": "Ministry of Culture, Community and Youth",
    "Ministry of Education - Schools": "Ministry of Education",
    "Ministry of Finance - Singapore Customs": "Ministry of Finance",
    "Ministry of Finance - Vital": "Ministry of Finance",
    "Ministry of Finance-Accountant-General's Department": "Ministry of Finance",
    "Ministry of Finance-Ministry Headquarter": "Ministry of Finance",
    "Ministry of Health-Ministry Headquarter": "Ministry of Health",
    "Ministry of Home Affairs - Ministry Headquarter 1": "Ministry of Home Affairs",
    "Ministry of Home Affairs-Ministry Headquarter": "Ministry of Home Affairs",
    "Ministry of Law-Ministry Headquarter": "Ministry of Law",
    "Ministry of Manpower - Foreign Manpower Management Division": "Ministry of Manpower",
    "Ministry of Manpower - Occupational Safety & Health Division": "Ministry of Manpower",
    "Ministry of Manpower - Work Pass Division": "Ministry of Manpower",
    "Ministry of Manpower-Information Systems & Technology Department": "Ministry of Manpower",
    "Ministry of Manpower-Ministry Headquarter": "Ministry of Manpower",
    "Ministry of National Development-Ministry Headquarter": "Ministry of National Development",
    "Ministry of Social and Family Development - Ministry Headquarter": "Ministry of Social and Family Development",
    "Ministry of Trade & Industry-Department of Statistics": "Ministry of Trade & Industry",
    "Ministry of Trade & Industry-Ministry Headquarter": "Ministry of Trade & Industry",
    "Ministry of Transport - Ministry Headquarter": "Ministry of Transport",
    "National Environment Agency - ENV19": "National Environment Agency",
    "Prime Minister's Office - National Research Foundation": "Prime Minister's Office",
    "Prime Minister's Office - National Security Co-ordination Secretariat": "Prime Minister's Office",
    "Prime Minister's Office - Public Sector Science & Technology Policy & Plans Office": "Prime Minister's Office",
    "Prime Minister's Office - Smart Nation and Digital Government Office": "Prime Minister's Office",
    "Prime Minister's Office - Strategy Group": "Prime Minister's Office",
    "Prime Minister's Office-Corrupt Practices Investigation Bureau": "Prime Minister's Office",
    "Prime Minister's Office-Elections Department": "Prime Minister's Office",
    "Prime Minister's Office-Ministry Headquarter": "Prime Minister's Office",
    "Prime Minister's Office-Public Service Division": "Prime Minister's Office",
    "Singapore Sports Council (Sport Singapore) - SPC": "Singapore Sports Council (Sport Singapore)",
}


def parent_agency(raw: str) -> str:
    """Roll a GeBIZ agency string up to its parent agency (see above).

    Trims first; the explicit table wins, then the "<Parent> - <Sub-unit>" /
    "<Parent>-<Sub-unit>" rule for a head in PARENT_AGENCIES, else the raw
    string stands alone as its own parent.
    """
    name = (raw or "").strip()
    if not name:
        return ""
    if name in AGENCY_PARENT_MAP:
        return AGENCY_PARENT_MAP[name]
    for sep in (" - ", "-"):
        head, found, _tail = name.partition(sep)
        if found and head.strip() in PARENT_AGENCIES:
            return head.strip()
    return name


# ---------------------------------------------------------------------------
# Snapshot discovery and date parsing helpers


def snapshot_dirs(data_dir: str = DATA_DIR) -> list:
    if not os.path.isdir(data_dir):
        return []
    return sorted(
        d for d in os.listdir(data_dir)
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) and os.path.isdir(os.path.join(data_dir, d))
    )


def latest_snapshot(data_dir: str = DATA_DIR) -> str:
    dirs = snapshot_dirs(data_dir)
    if not dirs:
        raise SystemExit(f"no data/<YYYY-MM-DD> snapshot under {data_dir}; run refresh.py first")
    return os.path.join(data_dir, dirs[-1])


def _iso(year: int, month: int, day: int) -> str:
    return dt.date(year, month, day).isoformat()


def parse_dmy(value: str) -> str:
    """GeBIZ award_date is d/m/yyyy (day first). Returns ISO date or ''."""
    value = (value or "").strip()
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", value)
    if not m:
        return ""
    day, month, year = (int(g) for g in m.groups())
    try:
        return _iso(year, month, day)
    except ValueError:
        return ""


def parse_sla_date(value: str) -> str:
    """SLA dates come in three shapes: m/d/yyyy (US, proven month first),
    d m yyyy and d m yy (day first). Returns ISO date or ''."""
    value = (value or "").strip()
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", value)
    if m:
        month, day, year = (int(g) for g in m.groups())
        try:
            return _iso(year, month, day)
        except ValueError:
            return ""
    m = re.fullmatch(r"(\d{1,2}) (\d{1,2}) (\d{4})", value)
    if m:
        day, month, year = (int(g) for g in m.groups())
        try:
            return _iso(year, month, day)
        except ValueError:
            return ""
    m = re.fullmatch(r"(\d{1,2}) (\d{1,2}) (\d{2})", value)
    if m:
        day, month, yy = (int(g) for g in m.groups())
        try:
            return _iso(2000 + yy, month, day)
        except ValueError:
            return ""
    return ""


def _number(value: str):
    """Parse a numeric string to int (when integral) or float; None on failure."""
    value = (value or "").strip().replace(",", "")
    if not value:
        return None
    try:
        num = float(value)
    except ValueError:
        return None
    return int(num) if num.is_integer() else round(num, 2)


# ---------------------------------------------------------------------------
# Snapshot loading and normalisation


def load_catalogue(snapshot_dir: str) -> list:
    path = os.path.join(snapshot_dir, "catalogue.json")
    with open(path, encoding="utf-8") as fh:
        rows = json.load(fh)
    if not isinstance(rows, list):
        raise SystemExit(f"{path}: expected a JSON list of dataset records")
    return rows


def load_manifest(snapshot_dir: str) -> dict:
    path = os.path.join(snapshot_dir, "manifest.json")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def read_csv_rows(path: str) -> tuple:
    """Read a source CSV the way the build does (utf-8-sig, DictReader).

    Returns ``(fieldnames, rows)``: the header names and a list of row dicts in
    file order. Shared with ``diff_snapshots.py`` so there is one CSV decoder.
    """
    with open(path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        rows = list(reader)
        fieldnames = list(reader.fieldnames or [])
    return fieldnames, rows


def _read_csv(snapshot_dir: str, key: str):
    path = os.path.join(snapshot_dir, "sources", sources.BY_KEY[key]["file"])
    return read_csv_rows(path)[1]


def normalise_datasets(rows: list, snapshot_date: dt.date) -> list:
    out = []
    for r in rows:
        updated = r.get("lastUpdatedAt") or ""
        age = None
        if updated:
            try:
                age = (snapshot_date - dt.date.fromisoformat(updated[:10])).days
            except ValueError:
                age = None
        out.append({
            "id": r.get("datasetId") or "",
            "name": r.get("name") or "",
            "agency": (r.get("managedByAgencyName") or "").strip(),
            "category": (r.get("format") or "").strip(),
            "updated": updated,
            "age": age,
            "covStart": r.get("coverageStart") or "",
            "covEnd": r.get("coverageEnd") or "",
            "deprecated": bool(r.get("isDeprecated")),
            # Whitespace-normalised copy for the embedded search/display view;
            # the verbatim text stays in catalogue.json.
            "description": re.sub(r"\s+", " ", r.get("description") or "").strip(),
        })
    out.sort(key=lambda d: (d["name"].casefold(), d["id"]))
    return out


def normalise_gebiz(rows: list) -> list:
    out = []
    for r in rows:
        description = (r.get("tender_description") or "").strip()
        status = (r.get("tender_detail_status") or "").strip()
        awarded = status != "Awarded to No Suppliers"
        # Leading/trailing whitespace (including the trailing TAB on 40
        # "Anglo-Chinese School (Independent)\t" rows) is trimmed here, so the
        # dropdown label and payload never carry invisible whitespace.
        agency = (r.get("agency") or "").strip()
        out.append({
            "kind": "contract" if awarded else "tender",
            "title": description,
            "agency": agency,
            "category": classify_procurement(description),
            "date": parse_dmy(r.get("award_date") or ""),
            "value": _number(r.get("awarded_amt")) if awarded else None,
            "unit": "SGD",
            "party": (r.get("supplier_name") or "").strip() if awarded else "",
            "ref": (r.get("tender_no") or "").strip(),
            "note": status if awarded else "No award",
            "parent": parent_agency(agency),
        })
    return out


def normalise_sla(rows: list) -> list:
    out = []
    for r in rows:
        location = (r.get("property_location") or "").strip()
        uses = (r.get("tendered_uses") or "").strip()
        date = (parse_sla_date(r.get("award_date") or "")
                or parse_sla_date(r.get("closing_date") or ""))
        year = (r.get("year") or "").strip()
        if not date and re.fullmatch(r"\d{4}", year):
            date = f"{year}-01-01"
        bidder = (r.get("successful_bidder") or "").strip()
        if bidder.lower() in {"na", "n.a.", "no award", "no bidders", "-"}:
            bidder = ""
        out.append({
            "kind": "tender",
            "title": f"{location} — {uses}" if uses else location,
            "agency": sources.BY_KEY["sla_tender_results"]["publisher"],
            "category": SLA_CATEGORY,
            "date": date,
            "value": _number(r.get("award_value_per_month_for_the_first_term_tenancy") or ""),
            "unit": "SGD/month",
            "party": bidder,
            "ref": "",
            "note": (r.get("mode_of_allocation") or "").strip(),
            "parent": "",
        })
    return out


def normalise_expenditure(rows: list) -> list:
    out = []
    for r in rows:
        fy = (r.get("financial_year") or "").strip()
        basis = (r.get("actual_revised_estimated") or "").strip()
        ministry = (r.get("ministry") or "").strip()
        kind = (r.get("type") or "").strip()
        millions = _number(r.get("amount_in_millions"))
        out.append({
            "kind": "budget",
            "title": f"{ministry}: {kind} expenditure, FY{fy} ({basis})",
            "agency": sources.BY_KEY["government_total_expenditure"]["publisher"],
            "category": (r.get("sector") or "").strip(),
            "date": f"{fy}-04-01" if re.fullmatch(r"\d{4}", fy) else "",
            "value": None if millions is None else _number(str(millions * 1_000_000)),
            "unit": "SGD",
            "party": "",
            "ref": "",
            "note": f"FY{fy} {basis}".strip(),
            "parent": "",
        })
    return out


def normalise_fiscal(rows: list) -> list:
    out = []
    for r in rows:
        year = (r.get("year_of_balance") or "").strip()
        basis = (r.get("actual_revised_estimated") or "").strip()
        category = (r.get("category") or "").strip()
        item = (r.get("item") or "").strip()
        millions = _number(r.get("amount_in_millions"))
        out.append({
            "kind": "budget",
            "title": f"{item}: {category}, {year} ({basis})",
            "agency": sources.BY_KEY["government_fiscal_position"]["publisher"],
            "category": category,
            "date": f"{year}-01-01" if re.fullmatch(r"\d{4}", year) else "",
            "value": None if millions is None else _number(str(millions * 1_000_000)),
            "unit": "SGD",
            "party": "",
            "ref": "",
            "note": f"{year} {basis}".strip(),
            "parent": "",
        })
    return out


def normalise_records(snapshot_dir: str) -> list:
    records = []
    records += normalise_gebiz(_read_csv(snapshot_dir, "gebiz_procurement"))
    records += normalise_sla(_read_csv(snapshot_dir, "sla_tender_results"))
    records += normalise_expenditure(_read_csv(snapshot_dir, "government_total_expenditure"))
    records += normalise_fiscal(_read_csv(snapshot_dir, "government_fiscal_position"))
    records.sort(key=lambda r: (KINDS.index(r["kind"]), r["date"], r["ref"], r["title"], r["value"] or 0))
    return records


# ---------------------------------------------------------------------------
# Encoding into the compact shape embedded in index.html


def encode_payload(datasets: list, records: list, manifest: dict) -> dict:
    agencies = sorted({d["agency"] for d in datasets} | {r["agency"] for r in records})
    categories = sorted({d["category"] for d in datasets} | {r["category"] for r in records})
    notes = sorted({r["note"] for r in records})
    parents = sorted({(r.get("parent") or "") for r in records} - {""})
    agency_idx = {a: i for i, a in enumerate(agencies)}
    category_idx = {c: i for i, c in enumerate(categories)}
    note_idx = {n: i for i, n in enumerate(notes)}
    parent_idx = {p: i for i, p in enumerate(parents)}
    kind_idx = {k: i for i, k in enumerate(KINDS)}
    unit_idx = {u: i for i, u in enumerate(UNITS)}

    # dataset row: [id, name, agency, format, updated, age, covStart, covEnd, deprecated, description]
    dataset_rows = [
        [d["id"], d["name"], agency_idx[d["agency"]], category_idx[d["category"]],
         d["updated"], d["age"], d["covStart"], d["covEnd"], d["deprecated"], d["description"]]
        for d in datasets
    ]
    # record row: [kind, title, agency, category, date, value, unit, party, ref, note, parent]
    # parent is an index into PARENTS, or -1 when the row has no parent agency
    # (catalogue datasets, SLA tenders and MOF budget lines).
    record_rows = [
        [kind_idx[r["kind"]], r["title"], agency_idx[r["agency"]], category_idx[r["category"]],
         r["date"], r["value"], unit_idx[r["unit"]], r["party"], r["ref"], note_idx[r["note"]],
         parent_idx.get(r.get("parent") or "", -1)]
        for r in records
    ]

    by_kind = {k: 0 for k in KINDS}
    by_kind["dataset"] = len(dataset_rows)
    for r in records:
        by_kind[r["kind"]] = by_kind.get(r["kind"], 0) + 1

    snapshot = manifest.get("snapshot") or ""
    meta = {
        "snapshot": snapshot,
        "licence": manifest.get("licence", "Singapore Open Data Licence version 1.0"),
        "licenceUrl": "https://data.gov.sg/open-data-licence",
        "datasets": len(dataset_rows),
        "records": len(record_rows),
        "byKind": by_kind,
        "agencies": len(agencies),
        "parents": len(parents),
        "categories": len(categories),
        "catalogueSha256": manifest.get("catalogue", {}).get("sha256", ""),
        "sources": [
            {
                "key": s["key"],
                "title": s["title"],
                "publisher": s["publisher"],
                "datasetId": s["dataset_id"],
                "pageUrl": sources.DATASET_PAGE_URL.format(dataset_id=s["dataset_id"]),
                "records": ((manifest.get("sources") or {}).get(s["key"]) or {}).get("records", 0),
            }
            for s in sources.SOURCES
        ],
    }
    return {
        "META": meta,
        "AG": agencies,
        "PARENTS": parents,
        "CAT": categories,
        "NOTE": notes,
        "UNITS": UNITS,
        "KINDS": KINDS,
        "D": dataset_rows,
        "R": record_rows,
    }


def js_json(obj) -> str:
    """JSON that is safe to inline inside a <script> element."""
    text = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return (text.replace("</", "<\\/")
                .replace("\u2028", "\\u2028")
                .replace("\u2029", "\\u2029"))


def _fmt_count(n: int) -> str:
    return f"{n:,}"


def _read_css(path: str) -> str:
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def _inline_fonts(css: str) -> str:
    """Replace the tokens.css @font-face url("./brand/fonts/X.woff2") with WOFF2 data URIs.

    The explorer is one self-contained offline file, so the shared WOFF2 subset
    travels inside the page instead of as sibling files.
    """
    def repl(match: re.Match) -> str:
        name = match.group(2)
        path = os.path.join(FONT_DIR, name)
        if not os.path.isfile(path):
            raise SystemExit(
                "font referenced by tokens.css is missing from templates/kytosyn/fonts/: "
                "%s; run sync_design.py" % name)
        with open(path, "rb") as fh:
            data = base64.b64encode(fh.read()).decode("ascii")
        return 'url("data:font/woff2;base64,%s")' % data
    return FONT_URL_RE.sub(repl, css)


def build_style() -> str:
    """The page's single <style> block: design tokens (fonts embedded), shared
    components, then the product-layer stylesheet."""
    tokens = _inline_fonts(_read_css(TOKENS_CSS_PATH))
    components = _read_css(COMPONENTS_CSS_PATH)
    product = _read_css(PRODUCT_CSS_PATH)
    return "\n".join([
        "/* ---- Kytosyn design tokens (templates/kytosyn/tokens.css); @font-face srcs embedded as WOFF2 data URIs ---- */",
        tokens.strip(),
        "",
        "/* ---- Kytosyn shared components (templates/kytosyn/kytosyn-components.css) ---- */",
        components.strip(),
        "",
        "/* ---- Product layer (templates/explorer.css): page furniture only, no colour literals ---- */",
        product.strip(),
        "",
    ])


def favicon_data_uri() -> str:
    return "data:image/svg+xml," + urllib.parse.quote(FAVICON_SVG, safe="")


# ---------------------------------------------------------------------------
# Rendering


def render_html(snapshot_dir: str) -> str:
    snapshot_date = dt.date.fromisoformat(os.path.basename(os.path.normpath(snapshot_dir)))
    manifest = load_manifest(snapshot_dir)
    datasets = normalise_datasets(load_catalogue(snapshot_dir), snapshot_date)
    records = normalise_records(snapshot_dir)
    payload = encode_payload(datasets, records, manifest)

    with open(TEMPLATE_PATH, encoding="utf-8") as fh:
        template = fh.read()

    esc = html_lib.escape
    meta = payload["META"]
    kinds = meta["byKind"]
    title = (
        f"SG Government Data Archive — {_fmt_count(meta['datasets'])} datasets, "
        f"{_fmt_count(kinds['contract'])} contract awards, {_fmt_count(kinds['tender'])} tenders, "
        f"{_fmt_count(kinds['budget'])} budget lines · snapshot {meta['snapshot']}"
    )
    og_title = (
        f"SG Government Data Archive — {_fmt_count(meta['datasets'])} datasets · "
        f"snapshot {meta['snapshot']}"
    )
    subtitle = (
        f"{_fmt_count(meta['datasets'])} datasets · {_fmt_count(kinds['contract'])} contract awards · "
        f"{_fmt_count(kinds['tender'])} tenders · {_fmt_count(kinds['budget'])} budget lines · "
        f"snapshot {esc(meta['snapshot'])} · source "
        f'<a href="https://data.gov.sg">data.gov.sg</a> under the '
        f'<a href="https://data.gov.sg/open-data-licence">Singapore Open Data Licence</a>'
    )
    source_list = "".join(
        f'<li><a href="{esc(s["pageUrl"])}">{esc(s["title"])}</a> — {esc(s["publisher"])}'
        f' ({_fmt_count(s["records"])} records in this snapshot)</li>'
        for s in meta["sources"]
    )

    block = "\n".join(
        f"const {name} = {js_json(payload[name])};"
        for name in ("META", "AG", "PARENTS", "CAT", "NOTE", "UNITS", "KINDS", "D", "R")
    )

    html = (template
            .replace("__TITLE__", esc(title))
            .replace("__OG_TITLE__", esc(og_title))
            .replace("__SUBTITLE__", subtitle)
            .replace("__SOURCE_LIST__", source_list)
            .replace("__SNAPSHOT__", esc(meta["snapshot"]))
            .replace("__FAVICON__", favicon_data_uri())
            .replace("__STYLE__", build_style())
            .replace("__PAYLOAD__", block))
    return html


# ---------------------------------------------------------------------------
# CLI


def main(argv: list) -> int:
    if "-h" in argv or "--help" in argv:
        print("usage: build.py [SNAPSHOT_DIR] [--check]\n")
        print(__doc__.strip())
        return 0
    args = [a for a in argv if not a.startswith("--")]
    check = "--check" in argv
    snapshot_dir = args[0] if args else latest_snapshot()
    if not os.path.isabs(snapshot_dir):
        snapshot_dir = os.path.join(ROOT, snapshot_dir)
    html = render_html(snapshot_dir)
    if check:
        existing = ""
        if os.path.exists(OUTPUT_PATH):
            with open(OUTPUT_PATH, encoding="utf-8") as fh:
                existing = fh.read()
        if existing == html:
            print(f"index.html is up to date with {os.path.basename(snapshot_dir)} ({len(html):,} bytes)")
            return 0
        print(f"index.html is STALE against {os.path.basename(snapshot_dir)}; run build.py")
        return 1
    with open(OUTPUT_PATH, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(html)
    print(f"built index.html from {os.path.basename(snapshot_dir)}: {len(html):,} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
