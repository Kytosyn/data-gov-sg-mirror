"""The Category filter groups two disjoint taxonomies in one dropdown.

Dataset rows carry the file format in `category` (CSV/GEOJSON/XLSX/API/PDF);
contract, tender and budget rows carry the procurement or expenditure category.
The dropdown therefore splits them into two <optgroup>s while the option value
stays the raw category string (URL hash, CSV export and r.cat === f.cat).
"""
from __future__ import annotations

import re
import unittest

from tests import helpers

RECORD_COUNTS = {
    "Others": 5804,
    "Construction & works": 3038,
    "Facilities & estate": 2348,
    "IT & digital": 2238,
    "Consultancy & professional": 1743,
    "Goods & equipment": 1716,
    "Health & medical": 730,
    "Manpower & training": 601,
    "State property": 589,
    "Social Development": 480,
    "Government Administration": 300,
    "Transport & logistics": 246,
    "Economic Development": 240,
    "Expenditure": 180,
    "Security and External Relations": 180,
    "Balance": 120,
    "Revenue": 60,
}

FORMAT_COUNTS = {
    "CSV": 4995,
    "GEOJSON": 579,
    "XLSX": 30,
    "API": 22,
    "PDF": 2,
}


class CategoryFilterTaxonomyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template = helpers.read_text(helpers.TEMPLATE_PATH)
        cls.groups = helpers.cat_groups()

    def test_payload_has_22_categories_split_17_records_5_formats(self):
        self.assertEqual(len(self.groups["recordCategories"]), 17)
        self.assertEqual(len(self.groups["datasetFormats"]), 5)
        self.assertEqual(len(self.groups["recordCategories"]) + len(self.groups["datasetFormats"]), 22)
        self.assertEqual(sorted(self.groups["recordCategories"]), sorted(RECORD_COUNTS))
        self.assertEqual(sorted(self.groups["datasetFormats"]), sorted(FORMAT_COUNTS))
        self.assertEqual(set(self.groups["recordCategories"]) & set(self.groups["datasetFormats"]), set())

    def test_counts_match_the_measured_snapshot(self):
        for name, count in RECORD_COUNTS.items():
            self.assertEqual(self.groups["counts"].get(name), count, name)
        for name, count in FORMAT_COUNTS.items():
            self.assertEqual(self.groups["counts"].get(name), count, name)

    def test_option_labels_carry_raw_value_and_count(self):
        self.assertIn("Others (5,804)", self.groups["recordLabels"])
        self.assertIn("IT & digital (2,238)", self.groups["recordLabels"])
        self.assertEqual(self.groups["datasetFormatLabels"],
                         ["API (22)", "CSV (4,995)", "GEOJSON (579)", "PDF (2)", "XLSX (30)"])

    def test_template_builds_two_optgroups_with_raw_option_values(self):
        self.assertIn('label: "Procurement categories", el: document.createElement("optgroup")',
                      self.template)
        self.assertIn('label: "Dataset formats", el: document.createElement("optgroup")',
                      self.template)
        self.assertIn("catGroups[catRecord[c] ? 0 : 1].el.appendChild(o);", self.template)
        self.assertIn("o.value = c;", self.template)
        self.assertIn('o.textContent = c + " (" + (catCounts[c] || 0).toLocaleString() + ")";',
                      self.template)
        # No value is rewritten with a "Format: " prefix — the hash keeps raw values.
        self.assertNotIn('o.value = "Format: "', self.template)
        self.assertRegex(self.template, r"o\.value = c;")

    def test_hash_validation_still_accepts_the_raw_category_string(self):
        self.assertIn('if (pair.cat != null && CAT.indexOf(pair.cat) !== -1) out.cat = pair.cat;',
                      self.template)

    def test_filter_semantics_unchanged(self):
        it = helpers.expected_filter(cat="IT & digital")
        self.assertEqual(it["total"], 2238)
        self.assertEqual(it["byKind"]["dataset"], 0)
        self.assertEqual(it["rows"], [r for r in it["rows"] if r["kind"] != "dataset"])
        csv = helpers.expected_filter(cat="CSV")
        self.assertEqual(csv["total"], 4995)
        self.assertEqual(csv["byKind"]["dataset"], 4995)
        self.assertEqual(csv["byKind"]["contract"], 0)
        self.assertEqual(csv["byKind"]["tender"], 0)
        self.assertEqual(csv["byKind"]["budget"], 0)
        self.assertTrue(all(r["kind"] == "dataset" for r in csv["rows"]))
        # The five format counts sum to all 5,628 dataset rows (kind=dataset).
        formats_total = sum(FORMAT_COUNTS.values())
        self.assertEqual(formats_total, 5628)
        self.assertEqual(helpers.expected_filter(kind="dataset")["total"], formats_total)
        for name in FORMAT_COUNTS:
            rows = helpers.expected_filter(cat=name)
            self.assertEqual(rows["total"], FORMAT_COUNTS[name], name)
            self.assertEqual(rows["byKind"]["dataset"], FORMAT_COUNTS[name], name)

    def test_catcell_format_badge_unchanged(self):
        block = self.template.split("function catCell(r) {", 1)[1].split("function ", 1)[0]
        self.assertIn("FMT_BADGE[r.cat]", block)
        self.assertRegex(block, r'esc\(r\.cat\)')


if __name__ == "__main__":
    unittest.main()
