"""Tender-level rollup — one contract row is one award LINE, a tender is one contract.

GeBIZ publishes one row per award line, so a tender awarded over several lines
(multi-supplier awards) is invisible as a contract when rows are ranked by
value. ``build.tender_rollup`` sums the award lines of each tender ``ref`` into
the payload const ``TENDER`` (``[ref, total, lines, suppliers]``, sorted by
ref, tenders with 2+ lines only); the explorer shows the tender total in the
subline of every line of such a tender and offers a ``tender-value-desc`` sort
that ranks contract rows by the tender total.

The pins below are derived from ``data/2027-01-01/``: the raw GeBIZ CSV is
rolled up independently of ``build.py`` and compared with the builder's output
and the embedded payload. Only ``unit === "SGD"`` contract rows may ever enter a
tender total — SLA ``SGD/month`` tenders and budget lines are excluded.
"""
from __future__ import annotations

import csv
import json
import os
import re
import unittest

from tests import helpers
from tests.helpers import build

TEMPLATE = helpers.read_text(helpers.TEMPLATE_PATH)
README = helpers.read_text(os.path.join(helpers.ROOT, "README.md"))
ARCHITECTURE = helpers.read_text(os.path.join(helpers.ROOT, "docs", "ARCHITECTURE.md"))

SORTS = ["date-desc", "date-asc", "value-desc", "value-asc", "tender-value-desc", "title-asc", "agency-asc"]
TENDER_SORT = "tender-value-desc"


def collapse(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def js_list(name: str) -> list:
    match = re.search(r"var %s = \[([^\]]*)\];" % re.escape(name), TEMPLATE)
    if not match:
        raise AssertionError("var %s = [...] not found in templates/explorer.html" % name)
    return re.findall(r'"([^"]+)"', match.group(1))


def csv_rollup() -> dict:
    """Independent per-tender rollup straight from the raw GeBIZ CSV."""
    path = os.path.join(helpers.SNAPSHOT_DIR, "sources", "gebiz_procurement.csv")
    with open(path, newline="", encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    out: dict = {}
    for r in rows:
        if (r.get("tender_detail_status") or "").strip() == "Awarded to No Suppliers":
            continue
        ref = (r.get("tender_no") or "").strip()
        if not ref:
            continue
        amount = (r.get("awarded_amt") or "").strip().replace(",", "")
        value = None
        if amount:
            number = float(amount)
            value = int(number) if number.is_integer() else round(number, 2)
        entry = out.setdefault(ref, {"total": 0, "lines": 0, "suppliers": set()})
        entry["lines"] += 1
        if value is not None:
            entry["total"] += value
        supplier = (r.get("supplier_name") or "").strip()
        if supplier:
            entry["suppliers"].add(supplier)
    return out


def record(kind: str, unit: str, ref: str, value, party: str) -> dict:
    return {
        "kind": kind, "title": "t", "agency": "Agency", "category": "Others",
        "date": "2026-01-01", "value": value, "unit": unit, "party": party,
        "ref": ref, "note": "Awarded to Suppliers",
    }


class SnapshotTenderPinsTests(unittest.TestCase):
    """Tender-level figures pinned from data/2027-01-01/."""

    @classmethod
    def setUpClass(cls):
        cls.records = helpers.snapshot()["records"]
        cls.contracts = [r for r in cls.records if r["kind"] == "contract"]
        cls.rollup = csv_rollup()
        cls.multi = {ref: e for ref, e in cls.rollup.items() if e["lines"] > 1}

    def test_distinct_contract_refs_and_multi_line_tenders(self):
        self.assertEqual(len(self.contracts), 17825)
        self.assertEqual(len(self.rollup), 11413)
        self.assertEqual(len(self.multi), 1669)
        multi_rows = sum(e["lines"] for e in self.multi.values())
        self.assertEqual(multi_rows, 8081)
        self.assertEqual(round(multi_rows / len(self.contracts) * 100, 1), 45.3)
        total_value = sum(r["value"] for r in self.contracts)
        multi_value = sum(e["total"] for e in self.multi.values())
        self.assertEqual(round(multi_value / total_value * 100, 1), 13.1)
        self.assertEqual(max(e["lines"] for e in self.rollup.values()), 135)
        largest = [ref for ref, e in self.rollup.items() if e["lines"] == 135]
        self.assertEqual(largest, ["FINVITETT25000004"])

    def test_largest_contract_is_two_award_lines(self):
        top = self.rollup["HLTHQ0ETT25000104"]
        self.assertEqual(top["total"], 2460920581)
        self.assertEqual(top["lines"], 2)
        self.assertEqual(len(top["suppliers"]), 2)
        self.assertEqual(top["suppliers"], {"RICH CONSTRUCTION COMPANY PTE. LTD.", "SHIMIZU CORPORATION"})
        lines = sorted(r["value"] for r in self.contracts if r["ref"] == "HLTHQ0ETT25000104")
        self.assertEqual(lines, [747611782, 1713308799])
        # The biggest single award LINE is a different tender — the point of the rollup.
        top_line = max(self.contracts, key=lambda r: r["value"])
        self.assertEqual(top_line["ref"], "HLTHQ0ETT24000046")
        self.assertEqual(top_line["value"], 1814961863)

    def test_top_tender_and_top_single_line_by_tender_total(self):
        order = helpers.expected_sort_rows(TENDER_SORT)
        self.assertEqual([r["ref"] for r in order[:3]],
                         ["HLTHQ0ETT25000104", "HLTHQ0ETT25000104", "HLTHQ0ETT24000046"])
        # The old value sort ranks lines: its biggest contract line is the
        # single-line HLTHQ0ETT24000046, and the two-line top contract is
        # invisible as a contract there.
        by_value = helpers.expected_sort_rows("value-desc")
        first_contract = next(r for r in by_value if r["kind"] == "contract")
        self.assertEqual(first_contract["ref"], "HLTHQ0ETT24000046")

    def test_csv_and_normalised_rollups_agree(self):
        records = helpers.snapshot()["records"]
        built = build.tender_rollup(records)
        self.assertEqual(len(built), len(self.multi))
        self.assertEqual([r[0] for r in built], sorted(self.multi))
        for ref, total, lines, suppliers in built:
            entry = self.multi[ref]
            self.assertEqual(lines, entry["lines"], ref)
            self.assertEqual(suppliers, len(entry["suppliers"]), ref)
            self.assertAlmostEqual(total, entry["total"], places=2, msg=ref)


class BuildRollupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records = helpers.snapshot()["records"]
        cls.payload = helpers.snapshot()["payload"]
        cls.contracts = [r for r in cls.records if r["kind"] == "contract"]

    def test_rollup_only_embeds_multi_line_tenders_sorted_by_ref(self):
        roll = build.tender_rollup(self.records)
        self.assertEqual(len(roll), 1669)
        refs = [row[0] for row in roll]
        self.assertEqual(refs, sorted(refs))
        self.assertEqual(len(set(refs)), len(refs))
        for row in roll:
            self.assertEqual(len(row), 4, row)
            ref, total, lines, suppliers = row
            self.assertTrue(ref)
            self.assertGreaterEqual(lines, 2, ref)
            self.assertGreaterEqual(suppliers, 1, ref)
            self.assertIsInstance(total, (int, float))
            self.assertEqual(round(total, 2), total, ref)
        # Single-line tenders need no entry: their total is the line's own value.
        single = {r["ref"] for r in self.contracts} - set(refs)
        self.assertEqual(len(single), 11413 - 1669)

    def test_payload_tender_const_is_the_build_rollup(self):
        self.assertEqual(self.payload["TENDER"], build.tender_rollup(self.records))
        self.assertEqual(helpers.extract_payload(helpers.read_text(helpers.INDEX_PATH))["TENDER"],
                         self.payload["TENDER"])

    def test_rollup_totals_add_up_to_the_awarded_value(self):
        roll = build.tender_rollup(self.records)
        multi_rows = sum(row[2] for row in roll)
        self.assertEqual(multi_rows, 8081)
        multi_value = sum(row[1] for row in roll)
        single_value = sum(r["value"] for r in self.contracts
                           if r["ref"] not in {row[0] for row in roll})
        self.assertAlmostEqual(multi_value + single_value,
                               sum(r["value"] for r in self.contracts), places=2)

    def test_units_and_collections_never_mix_into_a_tender_total(self):
        records = [
            record("contract", "SGD", "T1", 100, "Supplier A"),
            record("contract", "SGD", "T1", 50, "Supplier A"),      # same supplier again
            record("contract", "SGD", "T1", None, "Supplier B"),    # blank amount is still a line
            record("tender", "SGD/month", "T1", 9999, ""),          # SLA monthly rent: never summed
            record("budget", "SGD", "T1", 100000, ""),              # budget line: never summed
            record("contract", "SGD/month", "T2", 100, "Supplier A"),
            record("contract", "SGD/month", "T2", 100, "Supplier A"),  # wrong unit: no tender total
            record("contract", "SGD", "", 100, "Supplier A"),       # no ref: not a tender
            record("contract", "SGD", "T3", 500, "Supplier A"),     # single line: not embedded
        ]
        self.assertEqual(build.tender_rollup(records), [["T1", 150, 3, 2]])

    def test_rollup_is_deterministic(self):
        first = build.tender_rollup(self.records)
        second = build.tender_rollup(list(reversed(self.records)))
        self.assertEqual(first, second)
        self.assertEqual(json.dumps(first, separators=(",", ":")),
                         json.dumps(second, separators=(",", ":")))


class TenderTemplateTests(unittest.TestCase):
    """The explorer template: the new sort option and the tender-total subline."""

    def test_sort_option_added_and_the_six_existing_sorts_kept(self):
        block = re.search(r'<select id="sort"[^>]*>(.*?)</select>', TEMPLATE, re.S).group(1)
        options = re.findall(r'<option value="([a-z-]+)">([^<]+)</option>', block)
        self.assertEqual([value for value, _ in options], SORTS)
        self.assertEqual(dict(options)[TENDER_SORT], "Tender value high\u2192low")
        self.assertEqual(js_list("SORTS"), SORTS)
        self.assertIn('var DEFAULT_SORT = "date-desc";', TEMPLATE)

    def test_rollup_lookup_is_gated_on_sgd_contracts(self):
        self.assertIn("var TENDER_TOTALS = Object.create(null);", TEMPLATE)
        self.assertIn("TENDER_TOTALS[t[0]] = { total: t[1], lines: t[2], suppliers: t[3] };", TEMPLATE)
        self.assertIn('r.tender = (r.kind === "contract" && r.unit === "SGD" && r.ref) ? TENDER_TOTALS[r.ref] || null : null;',
                      TEMPLATE)

    def test_subline_shows_the_tender_total_and_line_count(self):
        self.assertIn('"Tender total " + money(r.tender.total)', TEMPLATE)
        self.assertIn('r.tender.lines.toLocaleString() + " lines"', TEMPLATE)
        # still joined into the escaped subline (no new innerHTML write)
        self.assertIn('bits.map(esc).join(" · ")', TEMPLATE)
        self.assertEqual(len(re.findall(r"innerHTML\s*=", TEMPLATE)), 2)

    def test_tender_value_sort_ranks_contracts_by_tender_total(self):
        self.assertIn('case "tender-value-desc": {', TEMPLATE)
        self.assertIn("function tenderValue(r) {", TEMPLATE)
        self.assertIn("if (r.tender) return r.tender.total;", TEMPLATE)
        self.assertIn("return r.value == null ? -Infinity : r.value;", TEMPLATE)
        for line in (
            'var ac = a.kind === "contract" && a.unit === "SGD";',
            'var bc = b.kind === "contract" && b.unit === "SGD";',
            "if (ac !== bc) return ac ? -1 : 1;",
            "if (!ac) return compare(a, b, DEFAULT_SORT);",
            "if (at !== bt) return bt - at;",
            "if (a.ref !== b.ref) return a.ref < b.ref ? -1 : 1;",
        ):
            self.assertIn(line, TEMPLATE, line)


class TenderDocsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.readme = collapse(README)
        cls.arch = collapse(ARCHITECTURE)

    def test_readme_sort_list_and_feature_table(self):
        self.assertIn("Sorts: newest, oldest, value high\u2192low, value low\u2192high, "
                      "tender value high\u2192low, title, agency.", self.readme)
        row = re.search(r"\|[^|\n]*tender total[^|\n]*\|[^\n]*\|[^\n]*\|", README, re.I)
        self.assertIsNotNone(row, "README feature table has no tender-total row")
        self.assertIn("\u2705", row.group(0))
        self.assertIn(TENDER_SORT, row.group(0))

    def test_readme_data_dictionary_contract_line_note(self):
        self.assertIn("A contract row is one GeBIZ **award line**", self.readme)
        self.assertIn("tender total is the sum of its award lines", self.readme)
        self.assertIn("`TENDER`", self.readme)

    def test_readme_tender_figures_match_the_snapshot(self):
        for phrase in ("11,413 distinct tenders", "**1,669** tenders have 2+ award lines",
                       "8,081 rows", "45.3%", "13.1%", "135 lines",
                       "HLTHQ0ETT25000104", "HLTHQ0ETT24000046"):
            self.assertIn(phrase, self.readme, phrase)

    def test_architecture_documents_the_sort_and_the_rollup(self):
        self.assertIn("`%s`" % TENDER_SORT, self.arch)
        self.assertIn("Tender rollup", ARCHITECTURE)
        self.assertIn("tender total", self.arch)
        self.assertIn("SGD/month", self.arch)


if __name__ == "__main__":
    unittest.main()
