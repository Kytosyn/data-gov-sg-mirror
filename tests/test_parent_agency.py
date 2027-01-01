"""Agency roll-up tests: trimming, the parent map and the parent payload.

The 113 GeBIZ agency strings mix ministries with their own sub-units
("Ministry of Finance - Vital", "Ministry of Finance - Singapore Customs",
"Judiciary-State Courts", ...). `build.parent_agency` rolls every GeBIZ
procurement row up to a parent agency with an explicit table
(`build.AGENCY_PARENT_MAP`) plus the "<Parent> - <Sub-unit>" /
"<Parent>-<Sub-unit>" rule (`build.PARENT_AGENCIES`); every other string stands
alone. These tests pin the mapping, the roll-up counts and the hygiene fix
(leading/trailing whitespace, including the trailing TAB on 40
"Anglo-Chinese School (Independent)\\t" rows, is trimmed in normalisation).
"""
from __future__ import annotations

import collections
import os
import unittest

from tests import helpers
from tests.helpers import build

ROOT = helpers.ROOT


class ParentRuleTests(unittest.TestCase):
    def test_table_entries_roll_up_to_a_canonical_parent(self):
        self.assertTrue(build.AGENCY_PARENT_MAP)
        for raw, parent in build.AGENCY_PARENT_MAP.items():
            self.assertIn(parent, build.PARENT_AGENCIES, raw)
            self.assertNotEqual(raw, parent, raw)
            self.assertEqual(build.parent_agency(raw), parent, raw)
            # every tabled sub-unit starts with its parent name
            self.assertTrue(raw.startswith(parent), (raw, parent))

    def test_rule_resolves_new_sub_units_of_a_known_parent(self):
        # strings that are NOT in the table still resolve through the rule
        self.assertEqual(build.parent_agency("Ministry of Finance - New Unit"), "Ministry of Finance")
        self.assertEqual(build.parent_agency("Ministry of Home Affairs-New Unit"), "Ministry of Home Affairs")
        self.assertEqual(build.parent_agency("  Judiciary-New Court "), "Judiciary")
        self.assertEqual(build.parent_agency("National Environment Agency - ENV99"),
                         "National Environment Agency")
        # a head that is not one of the canonical parents stands alone
        self.assertEqual(build.parent_agency("ISEAS - Yusof Ishak Institute"),
                         "ISEAS - Yusof Ishak Institute")
        self.assertEqual(build.parent_agency("Attorney-General's Chambers"),
                         "Attorney-General's Chambers")

    def test_hyphenated_institution_names_stand_alone(self):
        # hyphen inside a name is not a sub-unit boundary
        for name in ("Anglo-Chinese School (Independent)", "Attorney-General's Chambers",
                     "Auditor-General's Office", "Info-communications Media Development Authority",
                     "ISEAS - Yusof Ishak Institute"):
            self.assertEqual(build.parent_agency(name), name)
            self.assertNotIn(name, build.AGENCY_PARENT_MAP)

    def test_empty_and_whitespace_inputs(self):
        self.assertEqual(build.parent_agency(""), "")
        self.assertEqual(build.parent_agency("   "), "")
        self.assertEqual(build.parent_agency(" Ministry of Finance - Vital\t"), "Ministry of Finance")

    def test_table_and_rule_agree_on_the_snapshot(self):
        # The documented table is complete for the snapshot: every GeBIZ agency
        # string resolves to the same parent through the table and the rule.
        raw = sorted({r["agency"] for r in helpers.snapshot()["records"] if r["parent"]})
        self.assertEqual(len(raw), 113)
        for name in raw:
            head = None
            for sep in (" - ", "-"):
                candidate, found, _tail = name.partition(sep)
                if found and candidate.strip() in build.PARENT_AGENCIES:
                    head = candidate.strip()
                    break
            self.assertEqual(build.parent_agency(name), head or name, name)
            expected = build.AGENCY_PARENT_MAP.get(name, head or name)
            self.assertEqual(build.parent_agency(name), expected, name)


class RollupSnapshotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.snap = helpers.snapshot()
        cls.records = cls.snap["records"]
        cls.payload = cls.snap["payload"]
        cls.gebiz = [r for r in cls.records
                     if r["kind"] == "contract"
                     or (r["kind"] == "tender" and r["category"] != build.SLA_CATEGORY)]

    def rollup(self) -> dict:
        counts = collections.defaultdict(lambda: {"rows": 0, "strings": set()})
        for r in self.gebiz:
            entry = counts[r["parent"]]
            entry["rows"] += 1
            entry["strings"].add(r["agency"])
        return counts

    def test_total_rows_stays_18464(self):
        self.assertEqual(len(self.gebiz), 18464)
        self.assertEqual(len(self.records), 20613)
        self.assertEqual(sum(r["rows"] for r in self.rollup().values()), 18464)

    def test_113_raw_strings_roll_up_to_90_parent_agencies(self):
        raw_strings = {r["agency"] for r in self.gebiz}
        self.assertEqual(len(raw_strings), 113)
        rollup = self.rollup()
        self.assertEqual(len(rollup), 90)
        self.assertEqual(self.payload["PARENTS"], sorted(rollup))
        self.assertEqual(self.payload["META"]["parents"], 90)
        # 35 strings carry a sub-unit suffix (3,049 rows); the other 78 stand alone.
        rolled = {r["agency"] for r in self.gebiz if r["parent"] != r["agency"]}
        self.assertEqual(len(rolled), 35)
        self.assertEqual(sum(1 for r in self.gebiz if r["parent"] != r["agency"]), 3049)
        self.assertEqual(len(raw_strings - rolled), 78)

    def test_ministry_of_finance_is_771_rows_over_4_strings(self):
        entry = self.rollup()["Ministry of Finance"]
        self.assertEqual(entry["rows"], 771)
        self.assertEqual(entry["strings"], {
            "Ministry of Finance - Vital",
            "Ministry of Finance - Singapore Customs",
            "Ministry of Finance-Ministry Headquarter",
            "Ministry of Finance-Accountant-General's Department",
        })

    def test_ministry_of_home_affairs_is_706_rows_over_2_strings(self):
        entry = self.rollup()["Ministry of Home Affairs"]
        self.assertEqual(entry["rows"], 706)
        self.assertEqual(entry["strings"], {
            "Ministry of Home Affairs - Ministry Headquarter 1",
            "Ministry of Home Affairs-Ministry Headquarter",
        })

    def test_education_health_and_pmo_roll_up(self):
        rollup = self.rollup()
        self.assertEqual(rollup["Ministry of Education"]["rows"], 782)
        self.assertEqual(len(rollup["Ministry of Education"]["strings"]), 2)
        self.assertEqual(rollup["Ministry of Health"]["rows"], 444)
        self.assertEqual(len(rollup["Ministry of Health"]["strings"]), 1)
        self.assertEqual(rollup["Prime Minister's Office"]["rows"], 157)
        self.assertEqual(len(rollup["Prime Minister's Office"]["strings"]), 9)
        self.assertEqual(rollup["Judiciary"]["rows"], 51)
        self.assertEqual(rollup["National Environment Agency"]["rows"], 475)
        self.assertEqual(rollup["Info-communications Media Development Authority"]["rows"], 266)
        self.assertEqual(rollup["Singapore Sports Council (Sport Singapore)"]["rows"], 318)

    def test_no_row_loses_its_agency(self):
        ag = set(self.payload["AG"])
        for r in self.records:
            self.assertTrue(r["agency"], r["title"])
            self.assertEqual(r["agency"], r["agency"].strip(), r["agency"])
            self.assertIn(r["agency"], ag, r["agency"])
            self.assertTrue(r["parent"] or r["kind"] == "budget" or r["category"] == build.SLA_CATEGORY)
        # the catalogue's 74 managedByAgencyName values are never rewritten
        catalogue_agencies = {(c.get("managedByAgencyName") or "").strip()
                              for c in self.snap["catalogue"]}
        self.assertEqual(len(catalogue_agencies), 74)
        self.assertTrue(catalogue_agencies <= ag)
        # datasets / SLA / budget rows carry no parent
        for d in self.snap["datasets"]:
            self.assertIn("agency", d)
            self.assertNotIn("parent", d)
        for r in self.records:
            if r["kind"] == "budget" or r["category"] == build.SLA_CATEGORY:
                self.assertEqual(r["parent"], "")

    def test_rows_without_a_parent_encode_as_minus_one(self):
        r_rows = self.payload["R"]
        self.assertEqual(sum(1 for row in r_rows if row[10] == -1), 1560 + 589)
        self.assertEqual(sum(1 for row in r_rows if row[10] >= 0), 18464)
        for row in r_rows:
            self.assertTrue(row[10] == -1 or 0 <= row[10] < len(self.payload["PARENTS"]))


class WhitespaceHygieneTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.snap = helpers.snapshot()
        cls.payload = cls.snap["payload"]
        cls.html = helpers.read_text(helpers.INDEX_PATH)

    def test_trailing_tab_string_collapses_to_its_clean_name(self):
        clean = "Anglo-Chinese School (Independent)"
        tabbed = clean + "\t"
        self.assertIn(clean, self.payload["AG"])
        self.assertIn(clean, self.payload["PARENTS"])
        self.assertNotIn(tabbed, self.payload["AG"])
        self.assertNotIn(tabbed, self.payload["PARENTS"])
        self.assertNotIn(tabbed, self.html)
        self.assertEqual(sum(1 for r in self.snap["records"] if r["agency"] == clean), 40)
        self.assertEqual(sum(1 for r in self.snap["records"] if r["parent"] == clean), 40)

    def test_no_option_label_or_payload_agency_has_leading_or_trailing_whitespace(self):
        for name in list(self.payload["AG"]) + list(self.payload["PARENTS"]):
            self.assertEqual(name, name.strip(), repr(name))
            self.assertFalse(name != name.strip())
        # the payload block embedded in the page carries no tab at all
        payload_block = self.html.split("<script>", 1)[1].split("(function () {", 1)[0]
        self.assertNotIn("\t", payload_block)

    def test_supplier_names_are_trimmed(self):
        for r in self.snap["records"]:
            self.assertEqual(r["party"], r["party"].strip(), repr(r["party"]))
        # the one raw supplier with stray whitespace ("TANJUNG P TRADING ") is clean
        self.assertTrue(any(r["party"] == "TANJUNG P TRADING" for r in self.snap["records"]))
        self.assertNotIn("TANJUNG P TRADING ", [r["party"] for r in self.snap["records"]])

    def test_normalisation_trims_agency_and_supplier(self):
        rows = [
            {"agency": "Anglo-Chinese School (Independent)\t", "supplier_name": " TANJUNG P TRADING ",
             "tender_description": "SUPPLY OF GOODS", "award_date": "1/2/2025",
             "tender_detail_status": "Awarded to Suppliers", "awarded_amt": "100", "tender_no": " R1 "},
            {"agency": "  Ministry of Finance - Vital  ", "supplier_name": " ACME Pte Ltd ",
             "tender_description": "CONSULTANCY SERVICES", "award_date": "2/2/2025",
             "tender_detail_status": "Awarded to Suppliers", "awarded_amt": "5", "tender_no": "R2"},
        ]
        out = build.normalise_gebiz(rows)
        self.assertEqual(out[0]["agency"], "Anglo-Chinese School (Independent)")
        self.assertEqual(out[0]["parent"], "Anglo-Chinese School (Independent)")
        self.assertEqual(out[0]["party"], "TANJUNG P TRADING")
        self.assertEqual(out[0]["ref"], "R1")
        self.assertEqual(out[1]["agency"], "Ministry of Finance - Vital")
        self.assertEqual(out[1]["parent"], "Ministry of Finance")
        self.assertEqual(out[1]["party"], "ACME Pte Ltd")


class ParentDocsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.readme = helpers.read_text(os.path.join(ROOT, "README.md"))
        cls.arch = helpers.read_text(os.path.join(ROOT, "docs", "ARCHITECTURE.md"))

    def test_readme_documents_the_parent_rule(self):
        for phrase in ("Parent agency", "AGENCY_PARENT_MAP", "PARENT_AGENCIES",
                       "`parent`", "113", "90 parent"):
            self.assertIn(phrase, self.readme, phrase)

    def test_architecture_documents_the_parent_rule(self):
        for phrase in ("parent agency", "AGENCY_PARENT_MAP", "PARENT_AGENCIES",
                       "`parent`", "90"):
            self.assertIn(phrase, self.arch, phrase)


if __name__ == "__main__":
    unittest.main()
