"""BD insights panel tests: contract-award rollup over the filtered set.

The explorer shows an "Insights for this filter" region above the results
table: awarded total, row count, the top 5 suppliers (with share of the
awarded total) and the top 5 agencies, computed over every filtered row
(``state.rows``), never across collections. These tests run offline:

* template pins: the labelled region, the "Contract awards only" scope label,
  the empty-state sentence, the ``(not stated)`` bucket rule, tables built via
  DOM APIs with a caption and scoped headers (no extra markup-string writes);
* the Python reference implementation in ``tests/helpers.py`` (rollup rules:
  ties, the ``(not stated)`` bucket, other collections never summed) and its
  numbers for the committed snapshot, recomputed from the raw records;
* the headless-Chromium assertions in ``tests/ui_browser_check.mjs`` compare
  the rendered numbers to those expectations (see tests/test_ui.py).
"""
from __future__ import annotations

import os
import re
import unittest

from tests import helpers

ROOT = helpers.ROOT
TEMPLATE = helpers.read_text(helpers.TEMPLATE_PATH)
PRODUCT_CSS = helpers.read_text(os.path.join(ROOT, "templates", "explorer.css"))


class InsightsTemplateTests(unittest.TestCase):
    def test_labelled_region_and_heading_exist(self):
        self.assertIn(
            '<section class="sgd-insights" id="insights" role="region" '
            'aria-label="Insights for this filter">', TEMPLATE)
        self.assertRegex(TEMPLATE, r'<h2 class="kyt-h4 sgd-insights__title">[^<]+</h2>')
        self.assertIn('<div class="sgd-insights__body" id="insights-body"></div>', TEMPLATE)

    def test_scope_label_says_contract_awards_only(self):
        self.assertIn("Contract awards only", TEMPLATE)
        self.assertIn("never summed with contract awards", TEMPLATE)

    def test_empty_state_sentence_is_pinned(self):
        self.assertIn('"No contract awards match this filter."', TEMPLATE)

    def test_not_stated_bucket_and_top_five_rule_are_pinned(self):
        self.assertIn('var NOT_STATED = "(not stated)";', TEMPLATE)
        self.assertIn("if (unstated && named.length < 5)", TEMPLATE)
        self.assertIn("named.slice(0, 5)", TEMPLATE)
        # ties break deterministically: value desc, then name A-Z
        self.assertIn("if (a.value !== b.value) return b.value - a.value;", TEMPLATE)
        self.assertIn("return a.name < b.name ? -1 : a.name > b.name ? 1 : 0;", TEMPLATE)

    def test_only_contract_rows_are_summed_and_other_collections_are_reported(self):
        self.assertIn('if (r.kind !== "contract") {', TEMPLATE)
        self.assertIn('"Excluded from this rollup: "', TEMPLATE)
        self.assertIn('var OTHER_KIND_LABEL = { dataset: "datasets", tender: "tenders", budget: "budget lines" };',
                      TEMPLATE)

    def test_rollup_reads_the_whole_filtered_set_not_the_rendered_page(self):
        self.assertIn("function contractRollup(rows) {", TEMPLATE)
        self.assertIn("renderInsights(out);", TEMPLATE)
        render_body = TEMPLATE.split("function render() {", 1)[1].split("renderInsights(out);", 1)[0]
        self.assertIn("var out = state.rows;", render_body)

    def test_tables_are_built_with_caption_and_scoped_headers_and_no_markup_strings(self):
        self.assertIn('table.appendChild(insightEl("caption",', TEMPLATE)
        self.assertIn('th.setAttribute("scope", "col")', TEMPLATE)
        self.assertIn('"Top 5 suppliers by awarded value"', TEMPLATE)
        self.assertIn('"Top 5 agencies by awarded value"', TEMPLATE)
        self.assertIn('"Share of total"', TEMPLATE)
        # still exactly two markup-string writes in the template (rows + stats);
        # insights is built with DOM APIs and textContent only
        self.assertEqual(len(re.findall(r"innerHTML\s*=", TEMPLATE)), 2)
        insights_js = TEMPLATE.split("function contractRollup(rows) {", 1)[1].split("var state = {", 1)[0]
        self.assertNotIn("innerHTML", insights_js)
        self.assertIn("textContent", insights_js)

    def test_totals_use_the_existing_money_formatter_and_shares_are_one_decimal(self):
        self.assertIn("money(roll.total)", TEMPLATE)
        self.assertIn("shareText(s.value, roll.total)", TEMPLATE)
        self.assertIn('return (total > 0 ? value / total * 100 : 0).toFixed(1) + "%";', TEMPLATE)

    def test_no_inline_styles_and_every_sgd_insights_class_is_defined(self):
        self.assertNotIn("style=", TEMPLATE)
        for cls in ("sgd-insights", "sgd-insights__title", "sgd-insights__scope", "sgd-insights__body",
                    "sgd-insights__summary", "sgd-insights__excluded", "sgd-insights__empty",
                    "sgd-insights__total", "sgd-insights__panel", "sgd-insights__table",
                    "sgd-insights__caption"):
            self.assertIn(".%s" % cls, PRODUCT_CSS, cls)

    def test_existing_stats_live_region_is_untouched(self):
        self.assertIn(
            '<div class="stats" id="stats" role="status" aria-live="polite" aria-atomic="true"></div>',
            TEMPLATE)
        # the insights region is not an aria-live region: it updates on every
        # keystroke and must not compete with the result-count announcement
        section = TEMPLATE.split('id="insights"', 1)[1].split("</section>", 1)[0]
        self.assertNotIn("aria-live", section)


def contract(value, party, agency="Agency A", title="t"):
    return {"kind": "contract", "title": title, "agency": agency, "cat": "Others",
            "date": "2025-01-01", "value": value, "unit": "SGD", "party": party,
            "ref": "REF1", "note": "Awarded to Suppliers", "desc": "", "age": None, "fresh": ""}


def other(kind, value=999.0, agency="Agency A", party="Alpha"):
    return {"kind": kind, "title": "t", "agency": agency, "cat": "Others", "date": "2025-01-01",
            "value": value, "unit": "SGD", "party": party, "ref": "", "note": "", "desc": "",
            "age": None, "fresh": ""}


class RollupRuleTests(unittest.TestCase):
    """The rollup rules, exercised on synthetic rows."""

    def test_ties_break_by_value_desc_then_name_az(self):
        rows = [contract(100.0, "Beta"), contract(100.0, "Alpha"), contract(50.0, "Gamma")]
        roll = helpers.rollup_rows(rows)
        self.assertEqual([s["name"] for s in roll["suppliers"]], ["Alpha", "Beta", "Gamma"])
        self.assertEqual([s["value"] for s in roll["suppliers"]], [100.0, 100.0, 50.0])
        self.assertEqual(roll["count"], 3)
        self.assertEqual(roll["total"], 250.0)

    def test_agency_ties_break_by_value_desc_then_name_az(self):
        rows = [contract(10.0, "S1", agency="B Agency"), contract(10.0, "S2", agency="A Agency"),
                contract(30.0, "S3", agency="C Agency")]
        roll = helpers.rollup_rows(rows)
        self.assertEqual([a["name"] for a in roll["agencies"]], ["C Agency", "A Agency", "B Agency"])
        self.assertEqual([a["rows"] for a in roll["agencies"]], [1, 1, 1])

    def test_top_five_only(self):
        rows = [contract(float(100 - i), "Supplier %02d" % i) for i in range(8)]
        roll = helpers.rollup_rows(rows)
        self.assertEqual(len(roll["suppliers"]), 5)
        self.assertEqual(len(roll["agencies"]), 1)
        self.assertEqual([s["value"] for s in roll["suppliers"]], [100.0, 99.0, 98.0, 97.0, 96.0])
        self.assertEqual(roll["total"], sum(100 - i for i in range(8)))

    def test_blank_party_is_excluded_when_five_named_suppliers_exist(self):
        rows = ([contract(10.0, "Supplier %d" % i) for i in range(5)]
                + [contract(999.0, ""), contract(500.0, "  ")])
        roll = helpers.rollup_rows(rows)
        names = [s["name"] for s in roll["suppliers"]]
        self.assertEqual(len(names), 5)
        self.assertNotIn("(not stated)", names)
        # blank-party rows still count in the awarded total and row count
        self.assertEqual(roll["count"], 7)
        self.assertEqual(roll["total"], 10.0 * 5 + 999.0 + 500.0)

    def test_blank_party_is_one_not_stated_line_when_fewer_than_five_named(self):
        rows = [contract(10.0, "Alpha"), contract(20.0, "Beta"),
                contract(15.0, ""), contract(5.0, "   ")]
        roll = helpers.rollup_rows(rows)
        # equal value 20.0: "(not stated)" sorts before "Beta" by name A–Z
        self.assertEqual([(s["name"], s["value"], s["rows"]) for s in roll["suppliers"]],
                         [("(not stated)", 20.0, 2), ("Beta", 20.0, 1), ("Alpha", 10.0, 1)])

    def test_other_collections_are_counted_and_never_summed(self):
        rows = [contract(100.0, "Alpha"),
                other("tender", 99999.0), other("budget", 88888.0), other("dataset", None)]
        roll = helpers.rollup_rows(rows)
        self.assertEqual(roll["count"], 1)
        self.assertEqual(roll["total"], 100.0)
        self.assertEqual(roll["other"], {"dataset": 1, "tender": 1, "budget": 1})
        exp = helpers.expected_insights(kind="contract")
        self.assertEqual(exp["totalText"], "S$123.82B")


class MoneyFormatterTests(unittest.TestCase):
    def test_money_sg_mirrors_the_explorer_formatter(self):
        # Same branches as money() in templates/explorer.html.
        self.assertEqual(helpers.money_sg(0), "S$0")
        self.assertEqual(helpers.money_sg(196960), "S$196,960")
        self.assertEqual(helpers.money_sg(1_000_000), "S$1.00M")
        self.assertEqual(helpers.money_sg(5_207_347_054.3), "S$5.21B")
        self.assertEqual(helpers.money_sg(123_821_872_771.73), "S$123.82B")
        self.assertEqual(helpers.money_sg(-2_000_000), "\u2212S$2.00M")


class CommittedSnapshotInsightsTests(unittest.TestCase):
    """Numbers recomputed straight from the raw records in data/2027-01-01."""

    @classmethod
    def setUpClass(cls):
        cls.records = helpers.snapshot()["records"]
        cls.contracts = [r for r in cls.records if r["kind"] == "contract"]

    def test_hdb_contract_award_rollup(self):
        agency = "Housing and Development Board"
        rows = [r for r in self.contracts if r["agency"] == agency]
        total = sum(r["value"] for r in rows)
        by_sup: dict = {}
        for r in rows:
            party = (r["party"] or "").strip() or helpers.NOT_STATED_LABEL
            agg = by_sup.setdefault(party, [0.0, 0])
            agg[0] += r["value"]
            agg[1] += 1
        top = sorted(by_sup.items(), key=lambda kv: (-kv[1][0], kv[0]))[:5]

        exp = helpers.expected_insights(kind="contract", agency=agency)
        self.assertEqual(exp["count"], len(rows))
        self.assertEqual(len(rows), 1244)
        self.assertAlmostEqual(exp["total"], total, places=6)
        self.assertEqual(exp["totalText"], "S$33.37B")
        self.assertEqual(exp["countText"], "1,244")
        self.assertEqual([(s["name"], s["rows"], s["valueText"]) for s in exp["suppliers"]],
                         [(n, cnt, helpers.money_sg(v)) for n, (v, cnt) in top])
        self.assertEqual([s["shareText"] for s in exp["suppliers"]],
                         ["%.1f%%" % (v / total * 100) for _, (v, _c) in top])
        self.assertEqual(exp["suppliers"][0]["name"], "NEWCON BUILDERS PTE. LTD.")
        self.assertEqual(exp["suppliers"][0]["shareText"], "5.1%")
        self.assertEqual([(a["name"], a["rows"]) for a in exp["agencies"]],
                         [(agency, len(rows))])
        # every non-contract kind is absent, so there is no excluded line
        self.assertEqual(exp["excludedText"], "")

    def test_it_and_digital_top_agencies(self):
        rows = [r for r in self.contracts if r["category"] == "IT & digital"]
        by_ag: dict = {}
        for r in rows:
            agg = by_ag.setdefault(r["agency"], [0.0, 0])
            agg[0] += r["value"]
            agg[1] += 1
        top = sorted(by_ag.items(), key=lambda kv: (-kv[1][0], kv[0]))[:5]
        exp = helpers.expected_insights(kind="contract", cat="IT & digital")
        self.assertEqual(exp["count"], len(rows))
        self.assertEqual(exp["count"], 2144)
        self.assertEqual(exp["totalText"], "S$5.21B")
        self.assertEqual([(a["name"], a["rows"], a["valueText"]) for a in exp["agencies"]],
                         [(n, cnt, helpers.money_sg(v)) for n, (v, cnt) in top])
        self.assertEqual([a["name"] for a in exp["agencies"]][:2],
                         ["Land Transport Authority", "Ministry of Education"])
        self.assertEqual(exp["suppliers"][0]["name"], "NCS PTE. LTD.")
        self.assertEqual(exp["suppliers"][0]["shareText"], "17.3%")

    def test_all_collections_reports_other_collections_as_excluded(self):
        exp = helpers.expected_insights()
        self.assertEqual(exp["count"], len(self.contracts))
        self.assertEqual(exp["totalText"], "S$123.82B")
        self.assertEqual(exp["excluded"],
                         {"dataset": 5628, "tender": 1228, "budget": 1560})
        self.assertEqual(exp["excludedText"],
                         "Excluded from this rollup: 5,628 datasets, 1,228 tenders, 1,560 budget lines.")
        self.assertEqual([s["name"] for s in exp["suppliers"]][:5],
                         ["RICH CONSTRUCTION COMPANY PTE. LTD.",
                          "KTC CIVIL ENGINEERING & CONSTRUCTION PTE LTD",
                          "WOH HUP (PRIVATE) LIMITED",
                          "OBAYASHI SINGAPORE PRIVATE LIMITED",
                          "TEAMBUILD ENGINEERING & CONSTRUCTION PTE. LTD."])
        self.assertEqual([a["name"] for a in exp["agencies"]][:3],
                         ["Land Transport Authority", "Housing and Development Board",
                          "Ministry of Health-Ministry Headquarter"])

    def test_empty_result_uses_the_empty_sentence(self):
        # The catalogue's "Housing & Development Board" (102 datasets) is a
        # different label from the GeBIZ contract agency "Housing and Development
        # Board" (1,244 contracts), so this filter matches no contract awards.
        amp = helpers.expected_insights(kind="contract", agency="Housing & Development Board")
        self.assertTrue(amp["empty"])
        self.assertEqual(amp["count"], 0)
        self.assertEqual(amp["emptyText"], "No contract awards match this filter.")
        self.assertEqual(amp["suppliers"], [])
        self.assertEqual(amp["agencies"], [])
        missing = helpers.expected_insights(q="zzzz-no-such-record-xyz")
        self.assertTrue(missing["empty"])
        self.assertNotIn("NaN", amp["totalText"] + missing["totalText"])

    def test_supplier_search_narrows_the_rollup(self):
        hdb = helpers.expected_insights(kind="contract", agency="Housing and Development Board")
        top = hdb["suppliers"][0]["name"]
        narrowed = helpers.expected_insights(q=top, kind="contract", agency="Housing and Development Board")
        self.assertGreater(narrowed["count"], 0)
        self.assertLess(narrowed["count"], hdb["count"])
        self.assertLessEqual(narrowed["total"], hdb["total"])
        self.assertEqual([s["name"] for s in narrowed["suppliers"]], [top])

    def test_sorting_does_not_change_the_rollup(self):
        # expected_insights ignores the sort key by construction; the browser
        # check asserts the same against the live DOM.
        args = dict(kind="contract", agency="Housing and Development Board")
        base = helpers.expected_insights(**args)
        for sort in ("date-asc", "value-desc", "value-asc", "title-asc", "agency-asc"):
            self.assertEqual(helpers.expected_insights(sort=sort, **args), base, sort)


if __name__ == "__main__":
    unittest.main()
