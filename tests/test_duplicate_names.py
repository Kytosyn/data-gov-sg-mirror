"""Duplicate dataset names: the explorer's "duplicate name" badge.

The README claims the explorer flags duplicate dataset names, so these tests pin
the feature the way the page implements it (docs/ARCHITECTURE.md §6.3):

* the definition — group dataset rows by the dataset title trimmed, exact and
  case-sensitive; 2+ rows in a group is a duplicate name and every row in it is
  flagged — yields the docs/AUDIT.md §B figure, **54 names / 108 dataset rows**;
* the embedded payload the page groups is the committed catalogue;
* the template's badge markup, label and placement (dataset rows only, next to
  the `deprecated` badge, fixed markup so dataset text never reaches a class);
* the stat tile counts duplicate-name datasets in the current view.

The rendered result is exercised in real Chromium by the `full` and `fixture`
modes of ``tests/ui_browser_check.mjs`` (see ``tests/test_ui.py``).
"""
from __future__ import annotations

import re
import unittest

from tests import helpers

BADGE = '<span class="tag k-duplicate kyt-badge kyt-badge--warning">duplicate name</span>'
BLOODBANK = "Bloodbank locations"
BLOODBANK_IDS = ["d_7ebcb46ff488d37a315148a38b23f19f", "d_b5c426c38eee223a5a2299ce3dc61f77"]
UNIQUE_ID = "d_acde1106003906a75c3fa052592f2fcb"


class DuplicateNameGroups(unittest.TestCase):
    """The committed snapshot's duplicate-name groups (the badge's input)."""

    @classmethod
    def setUpClass(cls):
        cls.groups = helpers.duplicate_name_groups()
        cls.rows = sum(len(ids) for ids in cls.groups.values())

    def test_54_groups_and_108_dataset_rows(self):
        self.assertEqual(len(self.groups), 54)
        self.assertEqual(self.rows, 108)
        self.assertEqual(sorted(len(ids) for ids in self.groups.values()), [2] * 54)

    def test_definition_is_trimmed_exact_case_sensitive_title(self):
        catalogue = helpers.snapshot()["catalogue"]
        names: dict = {}
        for record in catalogue:
            names.setdefault((record.get("name") or "").strip(), []).append(record["datasetId"])
        expected = {name: ids for name, ids in names.items() if len(ids) > 1 and name}
        self.assertEqual(self.groups, expected)
        # A blank title is missing metadata, not a duplicate name.
        self.assertNotIn("", self.groups)
        # Case-sensitive: folding case would report 65 duplicate groups at this
        # snapshot instead of 54, so the definition does not fold case.
        folded: dict = {}
        for name, ids in names.items():
            folded.setdefault(name.lower(), []).extend(ids)
        self.assertEqual(len([1 for ids in folded.values() if len(ids) > 1]), 65)

    def test_bloodbank_locations_is_the_documented_duplicate_group(self):
        self.assertEqual(self.groups[BLOODBANK], BLOODBANK_IDS)

    def test_gebiz_procurement_has_a_unique_name(self):
        catalogue = helpers.snapshot()["catalogue"]
        name = next(r["name"] for r in catalogue if r["datasetId"] == UNIQUE_ID)
        self.assertEqual(name, "Government Procurement via GeBIZ")
        self.assertNotIn(name, self.groups)

    def test_payload_titles_the_page_groups_are_the_catalogue(self):
        """The browser groups payload `D` rows by title: same 54 groups / 108 rows."""
        payload = helpers.extract_payload(helpers.read_text(helpers.INDEX_PATH))
        self.assertEqual(len(payload["D"]), 5628)
        names: dict = {}
        for row in payload["D"]:
            names.setdefault((row[1] or "").strip(), []).append(row[0])
        from_payload = {name: ids for name, ids in names.items() if len(ids) > 1 and name}
        self.assertEqual(from_payload, self.groups)
        self.assertEqual(sum(len(ids) for ids in from_payload.values()), 108)


class DuplicateBadgeTemplate(unittest.TestCase):
    """The template (and the built page) carry the pinned badge."""

    @classmethod
    def setUpClass(cls):
        cls.template = helpers.read_text(helpers.TEMPLATE_PATH)
        cls.html = helpers.read_text(helpers.INDEX_PATH)
        cls.title_cell = cls.template.split("function titleCell(r) {", 1)[1].split("function catCell(r)", 1)[0]

    def test_badge_markup_and_label_are_pinned(self):
        self.assertIn(BADGE, self.template)
        self.assertIn('<span class="tag k-duplicate kyt-badge kyt-badge--warning">duplicate name</span>', self.html)
        self.assertIn('if (r.duplicateName) {', self.title_cell)

    def test_badge_is_appended_in_the_dataset_branch_after_deprecated(self):
        dataset_branch = self.title_cell.split('if (r.kind === "dataset") {', 1)[1].split("\n    }", 1)[0]
        self.assertIn("k-deprecated", dataset_branch)
        self.assertIn("k-duplicate", dataset_branch)
        self.assertLess(dataset_branch.index("k-deprecated"), dataset_branch.index("k-duplicate"))
        # record rows (contracts, tenders, budgets) never get the badge
        record_branch = self.title_cell.split("var bits = [];", 1)[1]
        self.assertNotIn("k-duplicate", record_branch)

    def test_badge_is_fixed_markup_never_dataset_text(self):
        # the badge carries a literal label and literal classes: no dataset string
        # is concatenated into the k-duplicate span
        self.assertNotRegex(self.template, r"k-duplicate[^\n]*\+\s*r\.")
        self.assertIn(BADGE, self.template)
        # the title itself is still escaped before the badge is appended
        self.assertIn("esc(r.title)", self.title_cell)

    def test_duplicate_definition_trims_the_title_and_nothing_else(self):
        self.assertIn('var name = String(r.title == null ? "" : r.title).trim();', self.template)
        self.assertIn('r.duplicateName = r.kind === "dataset" && !!name && NAME_COUNTS[name] > 1;',
                      self.template)
        block = self.template.split("var NAME_COUNTS = {};", 1)[1].split("// Selects", 1)[0]
        self.assertIn('if (r.kind !== "dataset") return;', block)
        self.assertNotIn("toLowerCase()", block)
        self.assertIn("if (name) NAME_COUNTS[name] = (NAME_COUNTS[name] || 0) + 1;", block)

    def test_stats_tile_counts_duplicate_name_datasets_in_the_view(self):
        stats_write = self.template.split('$("stats").innerHTML', 1)[1].split("if (out.length)", 1)[0]
        self.assertIn('"</b> duplicate-name datasets</span>"', stats_write)
        self.assertIn("dupNames.toLocaleString()", stats_write)
        self.assertIn("if (out[i].duplicateName) dupNames += 1;", self.template)
        # appended after the existing tiles, so their order is unchanged
        tiles = re.findall(r"</b> ([a-z -]+)</span>", stats_write)
        self.assertEqual(tiles, [
            "matching", "datasets", "contract awards", "tenders", "budget lines",
            "agencies", "records in archive", "duplicate-name datasets",
        ])


if __name__ == "__main__":
    unittest.main()
