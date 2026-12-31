"""CSV export tests: the #export button, the 12-column schema and the download.

Two layers, both offline:

* ``TemplateExportTests`` pin the template (and the built ``index.html``) to the
  button markup, the exact column list, the filename pattern, the UTF-8 BOM,
  RFC 4180 quoting and the formula-injection hardening;
* ``BrowserCsvExportTests`` run the real page in headless Chromium (``csv``
  mode of ``tests/ui_browser_check.mjs``): the page's own ``#export`` click
  builds the Blob, the exported bytes are written out and parsed with the
  stdlib :mod:`csv` module — a real RFC 4180 parser — and every cell is
  compared against an independent Python reference computed from the payload.
  A real download is also captured through DevTools and compared byte for byte,
  so the object URL is proven to survive ``revokeObjectURL``.
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from tests import helpers
from tests.helpers import build

SCRIPT = os.path.join(helpers.TESTS_DIR, "ui_browser_check.mjs")

COLUMNS = ["title", "collection", "agency", "category", "date", "value", "unit",
           "party", "reference", "note", "dataset_id", "description"]
HEADER = ",".join(COLUMNS)
COLLECTION = {"dataset": "Datasets", "contract": "Contract awards",
              "tender": "Tenders", "budget": "Budget lines"}
TEXT_COLUMNS = {"title", "collection", "agency", "category", "unit", "party",
                "reference", "note", "dataset_id", "description"}
FORMULA_LEAD = ("=", "+", "-", "@")

EXPORT_BUTTON = ('<button id="export" type="button" '
                 'class="kyt-btn kyt-btn--secondary kyt-btn--sm">Export CSV</button>')
DOWNLOAD_LINE = ('a.download = "sg-gov-data-" + META.snapshot + "-" + rows.length + "rows.csv";')


def read(path: str) -> str:
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def read_bytes(path: str) -> bytes:
    with open(path, "rb") as fh:
        return fh.read()


def export_block(template: str) -> str:
    """The CSV export section of the template (from the CSV_COLUMNS marker on)."""
    start = template.index("var CSV_COLUMNS = [")
    end = template.index('$("export").addEventListener', start)
    return template[start:end]


# ---------------------------------------------------------------------------
# Independent reference implementation of the CSV row serialisation


def number_text(value) -> str:
    """The raw number as the page writes it: no symbol, no separators, blank if absent."""
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def csv_record(row: dict) -> list:
    """One CSV record (list of cell strings) for an explorer view row."""
    kind = row["kind"]
    cells = {
        "title": row["title"],
        "collection": COLLECTION[kind],
        "agency": row["agency"],
        "category": row["cat"],
        "date": row["date"],
        "value": number_text(row["value"]),
        "unit": row["unit"],
        "party": row["party"],
        "reference": "" if kind == "dataset" else row["ref"],
        "note": row["note"],
        "dataset_id": row["ref"] if kind == "dataset" else "",
        "description": row["desc"],
    }
    out = []
    for col in COLUMNS:
        value = cells[col]
        if col in TEXT_COLUMNS and value[:1] in FORMULA_LEAD:
            value = "'" + value
        out.append(value)
    return out


def sort_rows(rows: list, sort: str) -> list:
    """The explorer's sort order (stable, mirroring templates/explorer.html)."""
    if sort == "date-asc":
        return sorted(rows, key=lambda r: r["date"])
    if sort == "title-asc":
        return sorted(rows, key=lambda r: r["title"].lower())
    if sort == "agency-asc":
        return sorted(rows, key=lambda r: (r["agency"].lower(), r["title"].lower()))
    if sort == "value-desc":
        return sorted(rows, key=lambda r: (r["value"] is None, -(r["value"] or 0)))
    if sort == "value-asc":
        return sorted(rows, key=lambda r: (r["value"] is None, r["value"] or 0))
    return sorted(rows, key=lambda r: r["date"], reverse=True)


def view_rows_from_payload(payload: dict) -> list:
    """Mirror the template's ROWS construction from the embedded payload."""
    rows = []
    for d in payload["D"]:
        rows.append({
            "kind": "dataset", "title": d[1], "agency": payload["AG"][d[2]],
            "cat": payload["CAT"][d[3]], "date": (d[4] or "")[:10], "value": None,
            "unit": "", "party": "", "ref": d[0], "note": "", "desc": d[9] or "",
        })
    for r in payload["R"]:
        rows.append({
            "kind": payload["KINDS"][r[0]], "title": r[1], "agency": payload["AG"][r[2]],
            "cat": payload["CAT"][r[3]], "date": r[4] or "", "value": r[5],
            "unit": payload["UNITS"][r[6]], "party": r[7] or "", "ref": r[8] or "",
            "note": payload["NOTE"][r[9]] or "", "desc": "",
        })
    return rows


def expected_records(rows: list, sort: str = "date-desc") -> list:
    return [csv_record(r) for r in sort_rows(rows, sort)]


def parse_csv_bytes(raw: bytes) -> list:
    """Parse exported bytes with the stdlib RFC 4180 parser (BOM stripped)."""
    return list(csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline="")))


# ---------------------------------------------------------------------------
# Fixture with values that stress quoting and formula hardening

NASTY_TITLE = 'Widgets, "deluxe"\nmulti-line'
NASTY_DATASET = 'Dataset, "quoted"\nsecond line'
FORMULA_DATASET = "=SUM(A1:A9)"


def make_nasty_snapshot(base_dir: str) -> str:
    snap = os.path.join(base_dir, "2027-01-01")
    datasets = [
        helpers.dataset_record("d_nasty0001", NASTY_DATASET, agency='Agency, Inc. "Q"',
                               description='Desc with, comma "quote" and more',
                               updated="2026-06-01T00:00:00+08:00"),
        helpers.dataset_record("d_formula01", FORMULA_DATASET, agency="Agency Two",
                               description="plain description", updated="2026-05-01T00:00:00+08:00"),
    ]
    source_rows = {
        "gebiz_procurement": [
            {"tender_no": "REF,1", "tender_description": NASTY_TITLE, "agency": 'Agency <b>bold</b>',
             "award_date": "6/9/2021", "tender_detail_status": "Awarded",
             "supplier_name": "+Plus Supplier", "awarded_amt": "1234.5"},
            {"tender_no": "=1+1", "tender_description": "@cmd", "agency": 'Agency <b>bold</b>',
             "award_date": "7/9/2021", "tender_detail_status": "Awarded",
             "supplier_name": "-Dash Ltd", "awarded_amt": "2000"},
            {"tender_no": "NOAWARD1", "tender_description": "No award tender", "agency": 'Agency <b>bold</b>',
             "award_date": "8/9/2021", "tender_detail_status": "Awarded to No Suppliers",
             "supplier_name": "Unknown", "awarded_amt": "0"},
        ],
        "sla_tender_results": [
            {"year": "2004", "property_location": "-Loc", "tendered_uses": "Office",
             "award_date": "5/18/2004", "award_value_per_month_for_the_first_term_tenancy": "1000",
             "successful_bidder": "Bidder"},
        ],
        "government_total_expenditure": [
            {"financial_year": "2025", "actual_revised_estimated": "Actual", "sector": "=Evil",
             "ministry": "Min", "type": "Operating", "amount_in_millions": "10.5"},
        ],
        "government_fiscal_position": [
            {"year_of_balance": "2025", "actual_revised_estimated": "Revised", "category": "cat",
             "item": "item", "amount_in_millions": "-2"},
        ],
    }
    return helpers.make_fixture_snapshot(snap, datasets=datasets, source_rows=source_rows)


# ---------------------------------------------------------------------------
# Static pins on the template and the built page


class TemplateExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template = read(helpers.TEMPLATE_PATH)
        cls.html = read(helpers.INDEX_PATH)
        cls.block = export_block(cls.template)

    def test_export_button_sits_on_the_pager_row_beside_pinfo(self):
        for text, name in ((self.template, "template"), (self.html, "index.html")):
            self.assertEqual(text.count(EXPORT_BUTTON), 1, name)
            nav = re.search(r'<nav class="pager" aria-label="Result pages">(.*?)</nav>', text, re.S).group(1)
            self.assertIn('id="pinfo"', nav)
            self.assertIn('id="prev"', nav)
            self.assertIn('id="next"', nav)
            self.assertIn(EXPORT_BUTTON, nav, name)
            self.assertLess(nav.index('id="pinfo"'), nav.index('id="export"'), name)

    def test_button_uses_only_the_existing_kyt_classes_and_no_inline_style(self):
        self.assertIn(EXPORT_BUTTON, self.template)
        button = re.search(r'<button id="export"[^>]*>', self.template).group(0)
        classes = re.search(r'class="([^"]+)"', button).group(1).split()
        self.assertEqual(classes, ["kyt-btn", "kyt-btn--secondary", "kyt-btn--sm"])
        self.assertNotIn("style", button)
        self.assertNotIn("onclick", button)
        self.assertIn(">Export CSV</button>", self.template)

    def test_column_list_pinned_in_template_and_built_page(self):
        for text, name in ((self.template, "template"), (self.html, "index.html")):
            block = re.search(r"var CSV_COLUMNS = \[(.*?)\];", text, re.S).group(1)
            self.assertEqual(re.findall(r'"([a-z_]+)"', block), COLUMNS, name)
        self.assertEqual(HEADER, "title,collection,agency,category,date,value,unit,party,reference,note,dataset_id,description")
        self.assertIn('var lines = [CSV_COLUMNS.join(",")];', self.template)

    def test_filename_pattern_pinned(self):
        self.assertIn(DOWNLOAD_LINE, self.template)
        self.assertIn(DOWNLOAD_LINE, self.html)
        # sg-gov-data-<snapshot>-<rowcount>rows.csv
        self.assertRegex(self.template, r'sg-gov-data-" \+ META\.snapshot \+ "-" \+ rows\.length \+ "rows\.csv')

    def test_bom_is_written_at_the_start_of_the_csv(self):
        self.assertIn('return "\\uFEFF" + lines.join("\\n") + "\\n";', self.template)
        self.assertIn('return "\\uFEFF" + lines.join("\\n") + "\\n";', self.html)

    def test_rfc4180_quoting_and_lf_record_separator_pinned(self):
        self.assertIn('/[",\\r\\n]/.test(s) ? \'"\' + s.replace(/"/g, \'""\') + \'"\' : s;', self.template)
        self.assertIn('lines.join("\\n")', self.template)
        self.assertNotIn('join("\\r\\n")', self.template)
        self.assertNotIn('\\r\\n";', self.template)

    def test_formula_hardening_covers_the_ten_text_columns_only(self):
        self.assertIn('if (CSV_HARDEN[col] && /^[=+\\-@]/.test(s)) s = "\'" + s;', self.template)
        block = re.search(r"var CSV_HARDEN = \{(.*?)\};", self.template, re.S).group(1)
        self.assertEqual(re.findall(r"([a-z_]+): 1", block), [
            "title", "collection", "agency", "category", "unit", "party",
            "reference", "note", "dataset_id", "description"])
        keys = set(re.findall(r"([a-z_]+): 1", block))
        self.assertEqual(keys, TEXT_COLUMNS)
        self.assertNotIn("value", keys)
        self.assertNotIn("date", keys)

    def test_export_serialises_every_row_of_state_rows_not_the_rendered_page(self):
        self.assertIn("var rows = state.rows;", self.block)
        self.assertIn("for (var i = 0; i < rows.length; i++)", self.block)
        self.assertNotIn("PAGE_SIZE", self.block)
        self.assertNotIn(".slice(", self.block)

    def test_download_is_a_blob_with_a_temporary_anchor_and_the_url_is_revoked(self):
        self.assertIn('new Blob([buildCsv(rows)], { type: "text/csv;charset=utf-8" })', self.block)
        self.assertIn("URL.createObjectURL(blob)", self.block)
        self.assertIn("URL.revokeObjectURL(url)", self.block)
        self.assertIn('document.createElement("a")', self.block)
        self.assertIn("document.body.appendChild(a)", self.block)
        self.assertIn("document.body.removeChild(a)", self.block)
        self.assertLess(self.block.index("a.click()"), self.block.index("URL.revokeObjectURL(url)"))
        self.assertIn('$("export").addEventListener("click", exportCsv);', self.template)

    def test_button_is_disabled_when_no_rows_match(self):
        self.assertIn('$("export").disabled = out.length === 0;', self.template)
        self.assertIn('$("export").disabled = out.length === 0;', self.html)
        self.assertIn("if (!rows.length) return;", self.block)

    def test_export_keeps_the_escaping_model(self):
        # still exactly two innerHTML writes (rows + stats); the export never
        # touches the DOM markup — the CSV is built as a string and downloaded.
        self.assertEqual(len(re.findall(r"innerHTML\s*=", self.template)), 2)
        self.assertNotIn("innerHTML", self.block)
        self.assertNotIn("document.write", self.block)
        self.assertNotIn("insertAdjacentHTML", self.block)
        self.assertIn('return /[",\\r\\n]/.test(s) ?', self.block)


# ---------------------------------------------------------------------------
# Headless-Chromium: export the real page and parse it with the csv module


class BrowserCsvExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which("node")
        cls.chrome = helpers.find_chrome()
        cls.tmp = tempfile.mkdtemp(prefix="sg-gov-csvexport-")
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)

    def run_csv(self, html_path: str, expect: dict) -> dict:
        if not self.node:
            self.skipTest("node is not installed; cannot run the headless-browser CSV check")
        if not self.chrome:
            self.skipTest("no chromium/chrome binary found; cannot run the headless-browser CSV check")
        expect_path = os.path.join(self.tmp, "expect.json")
        with open(expect_path, "w", encoding="utf-8") as fh:
            json.dump(expect, fh)
        env = dict(os.environ)
        env["CHROME"] = self.chrome
        proc = subprocess.run(
            [self.node, SCRIPT, "csv", html_path, "--expect", expect_path],
            cwd=helpers.ROOT, capture_output=True, text=True, timeout=300, env=env,
        )
        if proc.returncode == 2:
            self.skipTest("browser unavailable: %s" % (proc.stdout.strip() or proc.stderr.strip()))
        lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
        if not lines:
            self.fail("csv browser check produced no output (rc=%s)\nstderr: %s"
                      % (proc.returncode, proc.stderr[-2000:]))
        try:
            result = json.loads(lines[-1])
        except json.JSONDecodeError:
            self.fail("csv browser check output was not JSON (rc=%s)\nstdout: %s\nstderr: %s"
                      % (proc.returncode, proc.stdout[-2000:], proc.stderr[-2000:]))
        if not result.get("ok"):
            failed = [c for c in result.get("checks", []) if not c.get("ok")]
            self.fail("headless CSV checks failed:\n%s%s" % (
                json.dumps(failed, indent=1)[:4000],
                ("\nerror: " + result["error"]) if result.get("error") else ""))
        return result

    def test_export_from_the_committed_page_exports_every_matching_row(self):
        snap = helpers.SNAPSHOT_NAME
        contracts = expected_records(helpers.expected_filter(kind="contract")["rows"], "date-desc")
        datasets = expected_records(helpers.expected_filter(kind="dataset")["rows"], "title-asc")
        cctv_rows = helpers.expected_filter(q="cctv")["rows"]
        cctv = expected_records(cctv_rows, "date-desc")
        self.assertEqual(len(contracts), 17825)          # > 100: more than one page
        self.assertEqual(len(contracts), helpers.expected_filter(kind="contract")["total"])
        self.assertEqual(len(datasets), 5628)
        self.assertEqual(len(cctv), 33)

        paths = {name: os.path.join(self.tmp, name + ".csv")
                 for name in ("contracts", "datasets", "cctv", "downloaded")}
        dl_dir = os.path.join(self.tmp, "downloads")
        expect = {
            "cases": [
                {"name": "contracts", "filters": {"kind": "contract", "sort": "date-desc"},
                 "out": paths["contracts"], "expectRows": len(contracts),
                 "expectFile": "sg-gov-data-%s-%drows.csv" % (snap, len(contracts))},
                {"name": "datasets", "filters": {"kind": "dataset", "sort": "title-asc"},
                 "out": paths["datasets"], "expectRows": len(datasets),
                 "expectFile": "sg-gov-data-%s-%drows.csv" % (snap, len(datasets))},
                {"name": "cctv", "filters": {"q": "cctv"}, "out": paths["cctv"],
                 "expectRows": len(cctv),
                 "expectFile": "sg-gov-data-%s-%drows.csv" % (snap, len(cctv))},
                {"name": "empty", "filters": {"q": "zzzz-no-such-record-xyz"}, "expectDisabled": True},
            ],
            "download": {
                "dir": dl_dir, "filters": {"q": "cctv"},
                "expectFile": "sg-gov-data-%s-%drows.csv" % (snap, len(cctv)),
                "out": paths["downloaded"], "compareTo": paths["cctv"],
            },
        }
        result = self.run_csv(helpers.INDEX_PATH, expect)
        obs = result["observations"]
        self.assertTrue(obs["cases"]["empty"]["disabled"])
        self.assertEqual(obs["cases"]["contracts"]["button"]["text"], "Export CSV")
        self.assertEqual(obs["cases"]["contracts"]["anchor"]["download"],
                         "sg-gov-data-%s-17825rows.csv" % snap)
        self.assertEqual(obs["download"]["files"], ["sg-gov-data-%s-33rows.csv" % snap])

        for name, expected in (("contracts", contracts), ("datasets", datasets), ("cctv", cctv)):
            raw = read_bytes(paths[name])
            self.assertTrue(raw.startswith(b"\xef\xbb\xbf"), name)        # (e) UTF-8 BOM
            self.assertNotIn(b"\r", raw, name)                           # LF record separator
            self.assertEqual(raw[3:].decode("utf-8").split("\n")[0], HEADER, name)
            records = parse_csv_bytes(raw)
            self.assertEqual(records[0], COLUMNS, name)                  # (a) exact header
            self.assertEqual(len(records) - 1, len(expected), name)      # (b) every matching row
            self.assertEqual(records[1:], expected, name)                # (b) rows + order + cells

        # the real download (DevTools download directory) is the same file
        self.assertEqual(read_bytes(paths["downloaded"]), read_bytes(paths["cctv"]))

    def test_nasty_values_round_trip_and_formulas_are_hardened(self):
        base = tempfile.mkdtemp(prefix="sg-gov-nasty-", dir=self.tmp)
        snap = make_nasty_snapshot(base)
        html = build.render_html(snap)
        html_path = os.path.join(base, "nasty.html")
        with open(html_path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(html)
        payload = helpers.extract_payload(html)
        rows = sort_rows(view_rows_from_payload(payload), "date-desc")
        expected = [csv_record(r) for r in rows]
        self.assertEqual(len(rows), 8)

        out = os.path.join(base, "nasty.csv")
        result = self.run_csv(html_path, {
            "cases": [{"name": "nasty", "filters": {}, "out": out, "expectRows": len(rows),
                       "expectFile": "sg-gov-data-2027-01-01-%drows.csv" % len(rows)}],
        })
        self.assertEqual(result["observations"]["cases"]["nasty"]["anchor"]["download"],
                         "sg-gov-data-2027-01-01-8rows.csv")
        raw = read_bytes(out)
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))                  # (e) BOM
        records = parse_csv_bytes(raw)
        self.assertEqual(records[0], COLUMNS)                             # (a) header
        self.assertEqual(records[1:], expected)                           # (c)/(d) every cell
        self.assertEqual(len(records) - 1, len(rows))                     # embedded LF kept inside one record

        text = raw.decode("utf-8-sig")
        by_title = {r[0]: r for r in records[1:]}
        # (c) comma, double quote and newline survive a real CSV parser unchanged
        self.assertIn(NASTY_TITLE, by_title)
        self.assertEqual(by_title[NASTY_TITLE][0], NASTY_TITLE)
        self.assertIn('"Widgets, ""deluxe""\nmulti-line"', text)
        self.assertIn(NASTY_DATASET, by_title)
        self.assertIn('"Dataset, ""quoted""\nsecond line"', text)
        # (d) text cells starting with a formula character are prefixed with '
        self.assertIn("'=SUM(A1:A9)", by_title)
        self.assertIn("'@cmd", by_title)
        self.assertIn("'+Plus Supplier", [r[7] for r in records[1:]])
        self.assertIn("'-Dash Ltd", [r[7] for r in records[1:]])
        self.assertIn("'-Loc — Office", by_title)
        self.assertIn("'=Evil", [r[3] for r in records[1:]])
        self.assertIn("'=1+1", [r[8] for r in records[1:]])
        # (d) the numeric value column is never prefixed: -2 S$M stays -2000000
        negative = by_title["item: cat, 2025 (Revised)"]
        self.assertEqual(negative[5], "-2000000")
        self.assertIn(",-2000000,", text)
        self.assertIn("1234.5", [r[5] for r in records[1:]])
        # no text cell in the export can start with a formula character
        for record in records[1:]:
            for idx, col in enumerate(COLUMNS):
                if col in TEXT_COLUMNS:
                    self.assertNotIn(record[idx][:1], FORMULA_LEAD, (col, record[idx]))
        # every row keeps 12 columns and blank fields stay blank
        for record in records[1:]:
            self.assertEqual(len(record), 12)
        dataset_row = by_title[NASTY_DATASET]
        self.assertEqual(dataset_row[1], "Datasets")
        self.assertEqual(dataset_row[5], "")
        self.assertEqual(dataset_row[6], "")
        self.assertEqual(dataset_row[8], "")
        self.assertEqual(dataset_row[10], "d_nasty0001")
        contract_row = next(r for r in records[1:] if r[8] == "REF,1")
        self.assertEqual(contract_row[10], "")
        self.assertEqual(contract_row[11], "")
        self.assertEqual(contract_row[6], "SGD")
        self.assertEqual(contract_row[5], "1234.5")
        tender_row = by_title["No award tender"]
        self.assertEqual(tender_row[5], "")
        self.assertEqual(tender_row[7], "")
        self.assertEqual(tender_row[9], "No award")
        sla_row = by_title["'-Loc — Office"]
        self.assertEqual(sla_row[6], "SGD/month")
        self.assertEqual(sla_row[5], "1000")


class ExportDocsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.readme = read(os.path.join(helpers.ROOT, "README.md"))
        cls.arch = read(os.path.join(helpers.ROOT, "docs", "ARCHITECTURE.md"))
        cls.flat_arch = re.sub(r"\s+", " ", cls.arch)

    def test_readme_feature_table_and_how_to_document_the_export(self):
        table = self.readme.split("## What's better than data.gov.sg", 1)[1].split("##", 1)[0]
        row = [ln for ln in table.splitlines() if "Export" in ln or "CSV export" in ln]
        self.assertTrue(row, "no CSV export row in the README feature table")
        self.assertIn("CSV", row[0])
        self.assertIn("## Export to CSV", self.readme)
        for phrase in ("Export CSV", "sg-gov-data-", "UTF-8 BOM", "RFC 4180", "every matching row"):
            self.assertIn(phrase.lower(), self.readme.lower(), phrase)
        for col in COLUMNS:
            self.assertIn("`%s`" % col, self.readme, col)
        self.assertIn("tests/test_export.py", self.readme)

    def test_architecture_documents_the_csv_export(self):
        low = self.arch.lower()
        for phrase in (
            "Export CSV", "sg-gov-data-<snapshot>-<rowcount>rows.csv", "UTF-8 BOM",
            "RFC 4180", "URL.createObjectURL", "URL.revokeObjectURL", "Blob",
            "state.rows", "formula", "apostrophe",
        ):
            self.assertIn(phrase.lower(), low, phrase)
        for col in COLUMNS:
            self.assertIn("`%s`" % col, self.flat_arch, col)
        for lead in ("`=`", "`+`", "`-`", "`@`"):
            self.assertIn(lead, self.arch, lead)
        self.assertIn("CSV export", self.flat_arch)


if __name__ == "__main__":
    unittest.main()
