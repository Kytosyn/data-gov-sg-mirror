"""Award trend tests: contract awards per calendar year for the current filter.

The explorer shows a "Contract awards by year" region below the pager: one row
per calendar year present in the filtered contract rows (ascending) with the
award count, the awarded total, the share of the filter's awarded total and a
relative bar, computed over every filtered row (``state.rows``) and never
across collections. These tests run offline:

* template pins: the labelled region, the scope label, the empty-state
  sentence, the contract-only rule, the excluded-collections sentence, the bar
  class, and a table built via DOM APIs with a caption and scoped headers (no
  extra markup-string writes);
* the Python reference implementation ``helpers.yearly_totals(rows)`` and the
  figures it produces for the committed snapshot, recomputed from the raw data;
* the headless-Chromium assertions in ``tests/ui_browser_check.mjs`` (``trend``
  mode) compare the rendered numbers to those expectations (see tests/test_ui.py).
"""
from __future__ import annotations

import os
import re
import unittest

from tests import helpers

ROOT = helpers.ROOT
TEMPLATE = helpers.read_text(helpers.TEMPLATE_PATH)
PRODUCT_CSS = helpers.read_text(os.path.join(ROOT, "templates", "explorer.css"))


class TrendTemplateTests(unittest.TestCase):
    def test_labelled_region_and_heading_exist(self):
        self.assertIn(
            '<section class="sgd-trend" id="trend" role="region" '
            'aria-label="Contract awards by year">', TEMPLATE)
        self.assertIn('<h2 class="kyt-h4 sgd-trend__title">Contract awards by year</h2>', TEMPLATE)
        self.assertIn('<div class="sgd-trend__body" id="trend-body"></div>', TEMPLATE)

    def test_region_sits_below_the_pager_inside_main(self):
        pager_end = TEMPLATE.index("</nav>")
        trend = TEMPLATE.index('id="trend"')
        main_end = TEMPLATE.index("</main>")
        self.assertLess(pager_end, trend)
        self.assertLess(trend, main_end)

    def test_scope_label_says_contract_awards_only_and_every_page(self):
        self.assertIn("Contract awards only", TEMPLATE)
        self.assertIn("not just the visible page", TEMPLATE)
        self.assertIn("never summed with contract awards", TEMPLATE)

    def test_empty_state_sentence_is_pinned(self):
        self.assertIn('var TREND_EMPTY_TEXT = "No contract awards match this filter.";', TEMPLATE)

    def test_only_contract_rows_are_summed_and_other_collections_are_reported(self):
        self.assertIn('if (r.kind !== "contract") {', TEMPLATE)
        self.assertIn('"Excluded from this trend: "', TEMPLATE)
        self.assertIn('var TREND_OTHER_LABEL = { dataset: "datasets", tender: "tenders", budget: "budget lines" };',
                      TEMPLATE)
        self.assertIn('var TREND_OTHER_ORDER = ["dataset", "tender", "budget"];', TEMPLATE)

    def test_year_comes_from_the_iso_date_and_rows_without_one_join_no_year(self):
        self.assertIn('var year = String(r.date == null ? "" : r.date).slice(0, 4);', TEMPLATE)
        self.assertIn('if (!/^\\d{4}$/.test(year)) continue;', TEMPLATE)
        self.assertIn("Object.keys(byYear).sort().forEach", TEMPLATE)

    def test_trend_reads_the_whole_filtered_set_not_the_rendered_page(self):
        self.assertIn("function yearlyTrend(rows) {", TEMPLATE)
        self.assertIn("renderTrend(out);", TEMPLATE)
        render_body = TEMPLATE.split("function render() {", 1)[1].split("renderTrend(out);", 1)[0]
        self.assertIn("var out = state.rows;", render_body)
        # the update runs after the pager state, so it also follows paging
        self.assertIn('$("next").disabled = state.page >= pages - 1;\n    renderTrend(out);', TEMPLATE)

    def test_table_is_built_with_caption_and_scoped_headers_and_no_markup_strings(self):
        self.assertIn('table.appendChild(trendEl("caption",', TEMPLATE)
        self.assertIn('th.setAttribute("scope", "col")', TEMPLATE)
        self.assertIn('"Contract awards by calendar year for the current filter"', TEMPLATE)
        self.assertIn('{ text: "Year" }, { text: "Awards", num: true }, { text: "Awarded total", num: true },',
                      TEMPLATE)
        self.assertIn('{ text: "Share of awarded total", num: true }, { text: "Relative to largest year" }',
                      TEMPLATE)
        # still exactly two markup-string writes in the template (rows + stats);
        # the trend block is built with DOM APIs and textContent only
        self.assertEqual(len(re.findall(r"innerHTML\s*=", TEMPLATE)), 2)
        trend_js = TEMPLATE.split("function yearlyTrend(rows) {", 1)[1].split("// ---- URL-hash state", 1)[0]
        self.assertNotIn("innerHTML", trend_js)
        self.assertIn("textContent", trend_js)

    def test_totals_use_the_existing_money_formatter_and_shares_are_one_decimal(self):
        self.assertIn("money(y.total)", TEMPLATE)
        self.assertIn("trendShareText(y.total, trend.total)", TEMPLATE)
        self.assertIn('return (total > 0 ? value / total * 100 : 0).toFixed(1) + "%";', TEMPLATE)
        # the exact awarded figure is on the cell's title, never a second unit
        self.assertIn('totalCell.title = "S$" + Math.round(y.total).toLocaleString("en-US");', TEMPLATE)

    def test_relative_bar_width_is_the_year_share_of_the_largest_year(self):
        self.assertIn('var bar = trendEl("div", "sgd-trend__bar");', TEMPLATE)
        self.assertIn('bar.style.width = (trend.max > 0 ? y.total / trend.max * 100 : 0).toFixed(1) + "%";',
                      TEMPLATE)
        self.assertIn('bar.setAttribute("aria-hidden", "true");', TEMPLATE)
        self.assertIn(".sgd-trend__bar {", PRODUCT_CSS)
        self.assertIn("background: var(--kyt-accent);", PRODUCT_CSS)

    def test_no_inline_styles_and_every_sgd_trend_class_is_defined(self):
        self.assertNotIn("style=", TEMPLATE)
        for cls in ("sgd-trend", "sgd-trend__title", "sgd-trend__scope", "sgd-trend__body",
                    "sgd-trend__excluded", "sgd-trend__empty", "sgd-trend__table",
                    "sgd-trend__caption", "sgd-trend__barcell", "sgd-trend__bar"):
            self.assertIn(".%s" % cls, PRODUCT_CSS, cls)

    def test_existing_stats_live_region_is_untouched(self):
        self.assertIn(
            '<div class="stats" id="stats" role="status" aria-live="polite" aria-atomic="true"></div>',
            TEMPLATE)
        # the trend region is not an aria-live region: it updates on every
        # keystroke and must not compete with the result-count announcement
        section = TEMPLATE.split('id="trend"', 1)[1].split("</section>", 1)[0]
        self.assertNotIn("aria-live", section)


def contract(value, date="2025-06-15", agency="Agency A", title="t"):
    return {"kind": "contract", "title": title, "agency": agency, "cat": "Others",
            "date": date, "value": value, "unit": "SGD", "party": "Alpha",
            "ref": "REF1", "note": "Awarded to Suppliers", "desc": "", "age": None, "fresh": ""}


def other(kind, value=999.0, date="2025-06-15", agency="Agency A"):
    return {"kind": kind, "title": "t", "agency": agency, "cat": "Others", "date": date,
            "value": value, "unit": "SGD", "party": "Alpha", "ref": "", "note": "", "desc": "",
            "age": None, "fresh": ""}


class YearlyTotalsRuleTests(unittest.TestCase):
    """The yearly_totals() rules, exercised on synthetic rows."""

    def test_groups_contract_rows_by_calendar_year_ascending(self):
        rows = [contract(100.0, "2026-01-04"), contract(50.5, "2021-04-01"),
                contract(200.0, "2025-12-31"), contract(10.0, "2021-11-11")]
        self.assertEqual(helpers.yearly_totals(rows),
                         {"2021": (2, 60.5), "2025": (1, 200.0), "2026": (1, 100.0)})
        self.assertEqual(list(helpers.yearly_totals(rows)), ["2021", "2025", "2026"])

    def test_other_collections_never_enter_any_year(self):
        rows = [contract(100.0, "2025-06-15"), other("tender", 5000.0, "2025-06-15"),
                other("budget", 1e9, "2025-06-15"), other("dataset", None, "2025-06-15")]
        self.assertEqual(helpers.yearly_totals(rows), {"2025": (1, 100.0)})
        self.assertEqual(helpers.trend_excluded_text(rows),
                         "Excluded from this trend: 1 datasets, 1 tenders, 1 budget lines.")

    def test_blank_value_counts_as_zero_and_an_undated_row_joins_no_year(self):
        rows = [contract(None, "2025-06-15"), contract(10.0, "2025-02-02"), contract(7.0, ""),
                contract(7.0, "not-a-date")]
        self.assertEqual(helpers.yearly_totals(rows), {"2025": (2, 10.0)})

    def test_empty_set_has_no_years(self):
        self.assertEqual(helpers.yearly_totals([]), {})
        self.assertEqual(helpers.yearly_totals([other("dataset")]), {})
        self.assertEqual(helpers.trend_excluded_text([]), "")


class TrendSnapshotTests(unittest.TestCase):
    """The numbers the committed snapshot produces, recomputed from the data."""

    @classmethod
    def setUpClass(cls):
        cls.records = helpers.snapshot()["records"]
        cls.contracts = [r for r in cls.records if r["kind"] == "contract"]

    def test_all_contract_awards_by_year(self):
        totals = helpers.yearly_totals(self.contracts)
        self.assertEqual({y: c for y, (c, _) in totals.items()},
                         {"2021": 2907, "2022": 3325, "2023": 3574,
                          "2024": 3407, "2025": 3830, "2026": 782})
        self.assertEqual({y: round(t) for y, (_, t) in totals.items()}, {
            "2021": 16939105220, "2022": 21412160494, "2023": 20570179922,
            "2024": 25827403408, "2025": 33648739613, "2026": 5424284114,
        })
        self.assertEqual(sum(c for c, _ in totals.values()), 17825)

    def test_hdb_contracts_by_year(self):
        hdb = [r for r in self.contracts if r["agency"] == "Housing and Development Board"]
        self.assertEqual(len(hdb), 1244)
        totals = helpers.yearly_totals(hdb)
        self.assertEqual({y: c for y, (c, _) in totals.items()},
                         {"2021": 134, "2022": 210, "2023": 312,
                          "2024": 242, "2025": 294, "2026": 52})
        self.assertEqual({y: round(t) for y, (_, t) in totals.items()}, {
            "2021": 4264539348, "2022": 4653049480, "2023": 7146673563,
            "2024": 6579872479, "2025": 9918286196, "2026": 807730489,
        })

    def test_every_contract_row_has_a_four_digit_year(self):
        self.assertEqual(sum(1 for r in self.contracts if not r["date"]), 0)
        self.assertEqual(sum(c for c, _ in helpers.yearly_totals(self.contracts).values()),
                         len(self.contracts))

    def test_shares_and_bars_are_rendered_from_the_yearly_totals(self):
        trend = helpers.expected_trend(kind="contract")
        self.assertEqual(trend["rows"][-1], {
            "year": "2026", "awards": "782", "total": "S$5.42B",
            "exact": "S$5,424,284,114", "share": "4.4%", "bar": "16.1%"})
        self.assertEqual([r["share"] for r in trend["rows"]],
                         ["13.7%", "17.3%", "16.6%", "20.9%", "27.2%", "4.4%"])
        self.assertEqual([r["bar"] for r in trend["rows"]],
                         ["50.3%", "63.6%", "61.1%", "76.8%", "100.0%", "16.1%"])
        # the shares add up to 100%, give or take one-decimal rounding per year
        self.assertAlmostEqual(sum(float(r["share"].rstrip("%")) for r in trend["rows"]), 100.0, delta=0.3)

    def test_unfiltered_view_reports_the_other_collections_it_excludes(self):
        trend = helpers.expected_trend()
        self.assertEqual(trend["count"], 17825)
        self.assertEqual(trend["excludedText"],
                         "Excluded from this trend: 5,628 datasets, 1,228 tenders, 1,560 budget lines.")

    def test_a_filter_without_contract_awards_is_empty(self):
        for filters in ({"kind": "budget"}, {"kind": "tender"}, {"kind": "dataset"},
                        {"q": "zzzz-no-such-record-xyz"}):
            trend = helpers.expected_trend(**filters)
            self.assertTrue(trend["empty"], filters)
            self.assertEqual(trend["rows"], [], filters)
            self.assertEqual(trend["emptyText"], "No contract awards match this filter.", filters)

    def test_sorting_does_not_change_the_yearly_totals(self):
        base = helpers.expected_trend(kind="contract")
        for sort in ("date-asc", "value-desc", "value-asc", "title-asc", "agency-asc"):
            self.assertEqual(helpers.expected_trend(kind="contract", sort=sort)["rows"],
                             base["rows"], sort)


if __name__ == "__main__":
    unittest.main()
