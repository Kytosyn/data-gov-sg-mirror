"""Value unit filter (`#unit`): static contract tests plus committed-data counts.

The explorer's three money measures are not comparable — contract award totals
(`unit=SGD`), whole-of-government budget aggregates (`unit=SGD`) and SLA
state-property monthly rents (`unit=SGD/month`) all sit in the same `value`
column. These tests pin the unit filter that keeps value filters and value
sorts like-for-like:

* markup: `<select id="unit" class="kyt-select">` with a `<label for="unit">`
  reading "Value unit" and exactly three options (`` `` = Any unit, `SGD` =
  S$ amount, `SGD/month` = S$ per month (SLA rent));
* semantics: a selected unit matches only rows that carry a number in that
  unit (`value != null` and `unit` equal), applied before the `vmin` / `vmax`
  range check, so the value controls compare like-for-like rows only;
* the committed snapshot's counts: `unit=SGD` = 19,385 (17,825 contract awards
  + 1,560 budget lines), `unit=SGD/month` = 521 numeric SLA rents, largest
  contract award 1,814,961,863;
* the url-hash contract carries `unit` between `fresh` and `dfrom`, validated
  against the payload's `UNITS` vocabulary, omitted when empty;
* README.md and docs/ARCHITECTURE.md document the filter and the hash key.

The behavioural side (real Chromium: the (a)-(e) unit assertions and the hash
round trip) runs in ``tests/ui_browser_check.mjs`` via ``tests/test_ui.py``.
"""
from __future__ import annotations

import os
import re
import unittest

from tests import helpers

TEMPLATE = helpers.read_text(helpers.TEMPLATE_PATH)
README = helpers.read_text(os.path.join(helpers.ROOT, "README.md"))
ARCHITECTURE = helpers.read_text(os.path.join(helpers.ROOT, "docs", "ARCHITECTURE.md"))

UNIT_OPTIONS = [("", "Any unit"), ("SGD", "S$ amount"), ("SGD/month", "S$ per month (SLA rent)")]


def collapse(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def js_function(name: str, args: str = "") -> str:
    pattern = r"function %s\(%s\) \{(.*?)\n  \}" % (re.escape(name), re.escape(args))
    match = re.search(pattern, TEMPLATE, re.S)
    if not match:
        raise AssertionError("function %s(%s) not found in templates/explorer.html" % (name, args))
    return match.group(1)


def js_list(name: str) -> list:
    match = re.search(r"var %s = \[([^\]]*)\];" % re.escape(name), TEMPLATE)
    if not match:
        raise AssertionError("var %s = [...] not found in templates/explorer.html" % name)
    return re.findall(r'"([^"]+)"', match.group(1))


def unit_select_block() -> str:
    match = re.search(r'<select id="unit"[^>]*>(.*?)</select>', TEMPLATE, re.S)
    if not match:
        raise AssertionError('<select id="unit"> not found in templates/explorer.html')
    return match.group(0)


class UnitControlMarkupTests(unittest.TestCase):
    def test_unit_select_is_a_design_system_select_beside_the_other_selects(self):
        self.assertIn('<select id="unit" class="kyt-select">', TEMPLATE)
        self.assertIn('<label class="kyt-label" for="unit">Value unit</label>', TEMPLATE)
        # It sits in the filter row: after the freshness select, before the sort select.
        controls = re.search(r'<div class="sgd-controls">(.*?)</div>\s*<div class="stats"', TEMPLATE, re.S)
        self.assertIsNotNone(controls, "filter row not found")
        row = controls.group(1)
        self.assertLess(row.index('id="fresh"'), row.index('id="unit"'))
        self.assertLess(row.index('id="unit"'), row.index('id="sort"'))

    def test_unit_select_has_exactly_three_options(self):
        block = unit_select_block()
        options = re.findall(r'<option value="([^"]*)">([^<]*)</option>', block)
        self.assertEqual(options, UNIT_OPTIONS)

    def test_unit_select_has_no_inline_style_or_colour(self):
        block = unit_select_block()
        self.assertNotIn("style=", block)
        self.assertNotRegex(block, r"#[0-9a-fA-F]{3,8}\b")

    def test_unit_options_match_the_payload_vocabulary(self):
        payload = helpers.extract_payload(helpers.read_text(helpers.INDEX_PATH))
        self.assertEqual(payload["UNITS"], ["SGD", "SGD/month"])
        values = [v for v, _ in re.findall(r'<option value="([^"]*)">([^<]*)</option>', unit_select_block())]
        self.assertEqual([v for v in values if v], payload["UNITS"])


class UnitFilterSemanticsTests(unittest.TestCase):
    def test_filters_and_view_state_read_the_unit_control(self):
        self.assertIn('unit: $("unit").value', js_function("filters", ""))
        self.assertIn('unit: $("unit").value', js_function("viewState", ""))

    def test_rebuild_matches_only_numeric_rows_of_the_selected_unit(self):
        body = js_function("rebuild", "")
        rule = "if (f.unit && (r.value == null || r.unit !== f.unit)) continue;"
        self.assertIn(rule, body)
        # The unit rule runs before the value range, so vmin/vmax only ever see
        # rows of the selected unit.
        self.assertLess(body.index(rule), body.index("if (valActive) {"))
        self.assertIn('if (r.value == null) continue;', body)

    def test_unit_change_runs_through_apply_and_rewrites_the_hash(self):
        listener = re.search(
            r'\["q".*?\]\.forEach\(function \(id\) \{\n    \$\(id\)\.addEventListener\("input", apply\);',
            TEMPLATE, re.S)
        self.assertIsNotNone(listener, "filter control listener list not found")
        self.assertIn('"unit"', listener.group(0))

    def test_any_unit_leaves_the_default_view_unchanged(self):
        self.assertEqual(helpers.expected_filter()["total"], 26241)
        self.assertEqual(helpers.expected_filter(unit="")["total"], 26241)

    def test_unit_sgd_counts_contract_awards_and_budget_lines(self):
        units = helpers.unit_totals()
        total = helpers.expected_filter(unit="SGD")
        self.assertEqual(units["SGD"], 19385)
        self.assertEqual(total["total"], 19385)
        self.assertEqual(total["byKind"], {"dataset": 0, "contract": 17825, "tender": 0, "budget": 1560})
        self.assertEqual(helpers.expected_filter(unit="SGD", kind="contract")["total"], 17825)
        self.assertEqual(helpers.expected_filter(unit="SGD", kind="budget")["total"], 1560)

    def test_unit_sgd_month_counts_only_the_numeric_sla_rents(self):
        units = helpers.unit_totals()
        total = helpers.expected_filter(unit="SGD/month")
        self.assertEqual(units["SGD/month"], 521)
        self.assertEqual(total["total"], 521)
        self.assertEqual(total["byKind"], {"dataset": 0, "contract": 0, "tender": 521, "budget": 0})
        self.assertEqual(helpers.expected_filter(unit="SGD/month", kind="contract")["total"], 0)

    def test_unit_excludes_rows_without_a_number(self):
        # 639 no-award GeBIZ tenders and 68 valueless SLA rows carry a unit
        # label but no value, so neither unit selection returns them.
        records = helpers.snapshot()["records"]
        valueless = [r for r in records if r["value"] is None]
        self.assertEqual(len(valueless), 639 + 68)
        self.assertEqual(
            helpers.expected_filter(unit="SGD")["total"] + helpers.expected_filter(unit="SGD/month")["total"],
            19385 + 521)
        self.assertLess(19385 + 521, len(records))

    def test_value_range_compares_like_for_like_only_with_a_unit(self):
        # vmin=1,000,000 alone still reaches the S$1,065,678/month rent row ...
        any_unit = helpers.expected_filter(vmin="1000000")
        self.assertEqual(any_unit["total"], 5780)
        self.assertEqual(any_unit["byKind"]["tender"], 1)
        # ... unit=SGD drops it (5,779 contract/budget rows, no tenders) ...
        sgd = helpers.expected_filter(unit="SGD", vmin="1000000")
        self.assertEqual(sgd["total"], 5779)
        self.assertEqual(sgd["byKind"]["tender"], 0)
        self.assertEqual(sgd["byKind"], {"dataset": 0, "contract": 4476, "tender": 0, "budget": 1303})
        # ... and unit=SGD/month + vmin=1000000 is exactly the one rent row.
        rent = helpers.expected_filter(unit="SGD/month", vmin="1000000")
        self.assertEqual(rent["total"], 1)
        self.assertEqual(rent["rows"][0]["value"], 1065678)
        self.assertEqual(rent["rows"][0]["party"], "SH Cogent Logistics Pte Ltd")

    def test_largest_contract_award_is_pinned(self):
        units = helpers.unit_totals()
        top = units["largestContract"]
        self.assertEqual(top["value"], 1814961863)
        self.assertEqual(top["ref"], "HLTHQ0ETT24000046")
        self.assertEqual(top["party"], "OBAYASHI SINGAPORE PRIVATE LIMITED")
        self.assertIn("Ministry of Health", top["agency"])
        self.assertEqual(top["date"], "2025-05-13")

    def test_largest_monthly_rent_is_pinned(self):
        top = helpers.unit_totals()["topRent"]
        self.assertEqual(top["value"], 1065678)
        self.assertEqual(top["party"], "SH Cogent Logistics Pte Ltd")
        self.assertIn("Bukit Timah Turf Club", top["title"])

    def test_unit_composes_with_the_other_filters(self):
        # Category + unit + value range stay consistent with the plain filters.
        combo = helpers.expected_filter(unit="SGD/month", cat="State property")
        self.assertEqual(combo["total"], 521)
        combo_sgd = helpers.expected_filter(unit="SGD", cat="State property")
        self.assertEqual(combo_sgd["total"], 0)


class UnitHashContractTests(unittest.TestCase):
    def test_unit_is_a_hash_key_between_fresh_and_dfrom(self):
        keys = js_list("HASH_KEYS")
        self.assertEqual(keys, helpers.HASH_KEYS)
        self.assertEqual(keys.index("unit"), keys.index("fresh") + 1)
        self.assertEqual(keys.index("dfrom"), keys.index("unit") + 1)

    def test_hash_parsing_validates_the_unit_against_the_payload_vocabulary(self):
        body = js_function("decodeState", "raw")
        self.assertIn("if (pair.unit != null && UNITS.indexOf(pair.unit) !== -1) out.unit = pair.unit;", body)

    def test_apply_hash_restores_the_unit_control(self):
        self.assertIn('$("unit").value = st.unit || "";', js_function("applyHash", "raw"))

    def test_empty_unit_is_omitted_from_the_hash(self):
        # encodeState skips empty string values for every non-special key.
        body = js_function("encodeState", "st")
        self.assertIn('if (v === "") return;', body)
        self.assertNotIn('parts.push("unit="', body)

    def test_docs_list_unit_in_the_hash_order(self):
        for name, text in (("README.md", README), ("docs/ARCHITECTURE.md", ARCHITECTURE)):
            flat = collapse(text)
            self.assertRegex(flat, r"`q`, `kind`, `agency`, `cat`, `fresh`, `unit`, `dfrom`, `dto`", name)


class UnitDocumentationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.readme = collapse(README)
        cls.arch = collapse(ARCHITECTURE)

    def test_readme_filter_list_names_the_value_unit(self):
        self.assertIn("Filters: collection, agency", self.readme)
        self.assertIn("dataset freshness (5 age buckets), value unit", self.readme)
        self.assertIn("date from/to, minimum/maximum value", self.readme)

    def test_readme_says_value_controls_compare_like_for_like(self):
        self.assertIn("compare like-for-like rows only", self.readme)
        self.assertIn("`SGD` = 19,385 rows", self.readme)
        self.assertIn("`SGD/month` = 521 rows", self.readme)

    def test_readme_feature_table_lists_the_value_unit(self):
        row = re.search(r"\| Compare values like-for-like \|[^\n]*\|", README)
        self.assertIsNotNone(row, "README feature table has no value-unit row")
        self.assertIn("✅", row.group(0))
        self.assertIn("SGD/month", row.group(0))

    def test_architecture_documents_the_unit_filter(self):
        self.assertIn("Value unit (`#unit`)", self.arch)
        self.assertIn("unit=SGD` → 19,385 rows", self.arch)
        self.assertIn("`unit=SGD/month` → 521 rows", self.arch)
        self.assertIn("like-for-like rows only", self.arch)


if __name__ == "__main__":
    unittest.main()
