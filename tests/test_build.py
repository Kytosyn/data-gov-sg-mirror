"""Unit tests for build.py: parsing, normalisation, encoding and HTML escaping."""
from __future__ import annotations

import collections
import datetime as dt
import json
import os
import shutil
import tempfile
import unittest

from tests import helpers
from tests.helpers import build, refresh, sources


class ParseDmyTests(unittest.TestCase):
    def test_day_first_dates(self):
        self.assertEqual(build.parse_dmy("6/9/2021"), "2021-09-06")
        self.assertEqual(build.parse_dmy("31/12/2026"), "2026-12-31")
        self.assertEqual(build.parse_dmy(" 1/1/2025 "), "2025-01-01")

    def test_invalid_dates_are_blank(self):
        for bad in ("", None, "2021-09-06", "31/2/2021", "6/9/21", "x", "0/1/2021", "1/13/2021"):
            self.assertEqual(build.parse_dmy(bad), "", repr(bad))


class ParseSlaDateTests(unittest.TestCase):
    def test_month_first_slash_form(self):
        self.assertEqual(build.parse_sla_date("5/18/2004"), "2004-05-18")
        self.assertEqual(build.parse_sla_date("12/1/2025"), "2025-12-01")

    def test_day_first_space_forms(self):
        self.assertEqual(build.parse_sla_date("3 09 2004"), "2004-09-03")
        self.assertEqual(build.parse_sla_date("13 06 2004"), "2004-06-13")
        self.assertEqual(build.parse_sla_date("8 3 04"), "2004-03-08")

    def test_invalid_dates_are_blank(self):
        for bad in ("", None, "2004", "13/6/2004", "2/30/2004", "31 2 2004", "not a date"):
            self.assertEqual(build.parse_sla_date(bad), "", repr(bad))


class NumberTests(unittest.TestCase):
    def test_parses_numbers(self):
        self.assertEqual(build._number("1234"), 1234)
        self.assertEqual(build._number("1,234"), 1234)
        self.assertEqual(build._number("123.0"), 123)
        self.assertEqual(build._number("12.5"), 12.5)
        self.assertEqual(build._number("0"), 0)
        self.assertEqual(build._number(" -5 "), -5)
        self.assertEqual(build._number("123.456"), 123.46)

    def test_non_numbers_are_none(self):
        for bad in ("", None, "abc", "N/A", "-"):
            self.assertIsNone(build._number(bad), repr(bad))


class ClassifyTests(unittest.TestCase):
    def test_keyword_groups(self):
        cases = [
            ("SOFTWARE LICENCE RENEWAL", "IT & digital"),
            ("Cleaning of offices", "Facilities & estate"),
            ("CONSTRUCTION OF ACCESS ROAD", "Construction & works"),
            ("CONSULTANCY SERVICES FOR MASTER PLAN STUDY", "Consultancy & professional"),
            ("TRAINING COURSE FOR STAFF", "Manpower & training"),
            ("MEDICAL LABORATORY EQUIPMENT", "Health & medical"),
            ("FERRY TRANSPORT SERVICES", "Transport & logistics"),
            ("SUPPLY OF FURNITURE", "Goods & equipment"),
            ("GENERAL MISCELLANEOUS SERVICES", "Others"),
            ("", "Others"),
        ]
        for text, expected in cases:
            self.assertEqual(build.classify_procurement(text), expected, text)

    def test_first_rule_wins(self):
        # matches IT (DATA) and Construction (CONSTRUCTION); IT & digital is first
        self.assertEqual(build.classify_procurement("CONSTRUCTION OF A DATA CENTRE"), "IT & digital")

    def test_whole_word_matching(self):
        # "CRITICAL" contains IT but not as a whole word
        self.assertEqual(build.classify_procurement("CRITICAL REVIEW OF ACCOUNTS"), "Others")
        self.assertEqual(build.classify_procurement("it support services"), "IT & digital")


class NormaliseTests(unittest.TestCase):
    def test_gebiz_award_and_no_award(self):
        rows = helpers.read_csv_fixture("source_gebiz_procurement.csv")
        records = build.normalise_gebiz(rows)
        self.assertEqual(len(records), 3)
        awarded, by_items, no_award = records
        self.assertEqual(awarded["kind"], "contract")
        self.assertEqual(awarded["value"], 2321600)
        self.assertEqual(awarded["unit"], "SGD")
        self.assertEqual(awarded["date"], "2021-09-06")
        self.assertEqual(awarded["ref"], "ACR000ETT21000001")
        self.assertTrue(awarded["party"].startswith("ALPHA ZETTA"))
        self.assertEqual(awarded["note"], "Awarded to Suppliers")
        self.assertEqual(awarded["category"], "IT & digital")

        self.assertEqual(by_items["kind"], "contract")
        self.assertEqual(by_items["note"], "Awarded by Items")

        self.assertEqual(no_award["kind"], "tender")
        self.assertIsNone(no_award["value"])
        self.assertEqual(no_award["party"], "")  # placeholder supplier dropped
        self.assertEqual(no_award["note"], "No award")
        self.assertEqual(no_award["ref"], "AGC000ETT23000006")

    def test_sla_rows(self):
        rows = [
            {"property_location": "Site A", "tendered_uses": "Office", "award_date": "5/18/2004",
             "closing_date": "4/30/2004", "award_value_per_month_for_the_first_term_tenancy": "28288",
             "successful_bidder": "ACME Pte Ltd", "mode_of_allocation": "Tender", "year": "2004"},
            {"property_location": "Site B", "tendered_uses": "", "award_date": "",
             "closing_date": "13 06 2004", "award_value_per_month_for_the_first_term_tenancy": "",
             "successful_bidder": "NA", "mode_of_allocation": "Rent Direct", "year": "2004"},
            {"property_location": "Site C", "tendered_uses": "Retail", "award_date": "",
             "closing_date": "", "award_value_per_month_for_the_first_term_tenancy": "No Award",
             "successful_bidder": "No Bidders", "mode_of_allocation": "Tender", "year": "2010"},
        ]
        records = build.normalise_sla(rows)
        self.assertEqual(records[0]["title"], "Site A — Office")
        self.assertEqual(records[0]["date"], "2004-05-18")  # award_date wins
        self.assertEqual(records[0]["value"], 28288)
        self.assertEqual(records[0]["unit"], "SGD/month")
        self.assertEqual(records[0]["party"], "ACME Pte Ltd")
        self.assertEqual(records[0]["category"], "State property")
        self.assertEqual(records[0]["agency"], "Singapore Land Authority")
        self.assertEqual(records[0]["kind"], "tender")

        self.assertEqual(records[1]["title"], "Site B")
        self.assertEqual(records[1]["date"], "2004-06-13")  # closing_date fallback
        self.assertIsNone(records[1]["value"])
        self.assertEqual(records[1]["party"], "")  # "NA" cleared

        self.assertEqual(records[2]["date"], "2010-01-01")  # year fallback
        self.assertEqual(records[2]["party"], "")

    def test_expenditure_rows(self):
        rows = [{"financial_year": "2025", "actual_revised_estimated": "Revised",
                 "sector": "Social Development", "ministry": "Ministry of Health",
                 "type": "Operating", "amount_in_millions": "1234.5"}]
        records = build.normalise_expenditure(rows)
        rec = records[0]
        self.assertEqual(rec["kind"], "budget")
        self.assertEqual(rec["title"], "Ministry of Health: Operating expenditure, FY2025 (Revised)")
        self.assertEqual(rec["category"], "Social Development")
        self.assertEqual(rec["date"], "2025-04-01")
        self.assertEqual(rec["value"], 1_234_500_000)
        self.assertEqual(rec["unit"], "SGD")
        self.assertEqual(rec["agency"], "Ministry of Finance")
        self.assertEqual(rec["note"], "FY2025 Revised")

    def test_fiscal_rows(self):
        rows = [{"year_of_balance": "2001", "actual_revised_estimated": "Actual",
                 "category": "Balance", "item": "Overall Fiscal Position",
                 "amount_in_millions": "-2698", "percent_of_GDP": "0.1"}]
        records = build.normalise_fiscal(rows)
        rec = records[0]
        self.assertEqual(rec["kind"], "budget")
        self.assertEqual(rec["title"], "Overall Fiscal Position: Balance, 2001 (Actual)")
        self.assertEqual(rec["date"], "2001-01-01")
        self.assertEqual(rec["value"], -2_698_000_000)
        self.assertEqual(rec["note"], "2001 Actual")
        self.assertEqual(rec["category"], "Balance")

    def test_non_year_values_leave_dates_blank(self):
        exp = build.normalise_expenditure([{"financial_year": "FY25", "amount_in_millions": "1"}])[0]
        self.assertEqual(exp["date"], "")
        fis = build.normalise_fiscal([{"year_of_balance": "", "amount_in_millions": "x"}])[0]
        self.assertEqual(fis["date"], "")
        self.assertIsNone(fis["value"])

    def test_records_are_sorted(self):
        snap = helpers.snapshot()
        records = snap["records"]
        keys = [(build.KINDS.index(r["kind"]), r["date"], r["ref"], r["title"], r["value"] or 0)
                for r in records]
        self.assertEqual(keys, sorted(keys))


class NormaliseSlaSaleSitesTests(unittest.TestCase):
    """SLA Sale Sites rows: state land sold -> kind tender, unit SGD, note Sale of site."""

    ROWS = [
        {"date_of_launch": "30/11/2010", "date_of_tender_closing_or_auction": "28/12/2010",
         "date_of_award": "12/1/2011", "location": " Lorong Chencharu Land Parcel 10 ",
         "type_of_development_allowed": "Aquarium Fish Export Centre", "site_area": "5064.8",
         "gross_floor_area": "na", "gross_plot_ratio": "na",
         "name_of_successful_tenderer_or_bidder": "Sunbeam Aquarium (Pte) Ltd",
         "successful_tender_or_auction_price": "289000", "remark": "na"},
        {"date_of_award": "12/06/2004", "location": "Site B", "type_of_development_allowed": "na",
         "name_of_successful_tenderer_or_bidder": "NA", "successful_tender_or_auction_price": "na"},
        {"date_of_award": "not a date", "location": "Site C", "type_of_development_allowed": "",
         "name_of_successful_tenderer_or_bidder": "Bidder C",
         "successful_tender_or_auction_price": "1,234.5"},
    ]

    def test_row_shape_and_mapping(self):
        records = build.normalise_sla_sale_sites(self.ROWS)
        self.assertEqual(len(records), 3)
        rec = records[0]
        self.assertEqual(list(rec.keys()),
                         ["kind", "title", "agency", "category", "date", "value", "unit",
                          "party", "ref", "note"])
        self.assertEqual(rec["kind"], "tender")
        self.assertEqual(rec["title"], "Lorong Chencharu Land Parcel 10 — Aquarium Fish Export Centre")
        self.assertEqual(rec["agency"], "Singapore Land Authority")
        self.assertEqual(rec["category"], "State property")
        self.assertEqual(rec["date"], "2011-01-12")   # day-first: 12 Jan 2011, not 1 Dec 2011
        self.assertEqual(rec["value"], 289000)
        self.assertEqual(rec["unit"], "SGD")          # one-off sale price, not SGD/month
        self.assertEqual(rec["party"], "Sunbeam Aquarium (Pte) Ltd")
        self.assertEqual(rec["ref"], "")
        self.assertEqual(rec["note"], "Sale of site")

    def test_placeholders_blank_and_fallbacks(self):
        records = build.normalise_sla_sale_sites(self.ROWS)
        self.assertEqual(records[1]["title"], "Site B")     # "na" type falls back to location
        self.assertEqual(records[1]["date"], "2004-06-12")
        self.assertEqual(records[1]["party"], "")           # "NA" tenderer cleared
        self.assertIsNone(records[1]["value"])              # "na" price -> blank
        self.assertEqual(records[2]["title"], "Site C")     # blank type falls back to location
        self.assertEqual(records[2]["date"], "")            # unparseable date -> blank
        self.assertEqual(records[1]["unit"], "SGD")

    def test_committed_snapshot_award_dates_are_day_first(self):
        """The evidence for using the day-first parser on this source."""
        rows = build._read_csv(helpers.SNAPSHOT_DIR, "sla_sale_sites")
        self.assertEqual(len(rows), 41)
        self.assertEqual(sum(1 for r in rows if int(r["date_of_award"].split("/")[0]) > 12), 35)
        # the sibling source's month-first parser reads only 6 of the 41 and blanks 35
        self.assertEqual(sum(1 for r in rows if build.parse_sla_date(r["date_of_award"])), 6)
        self.assertTrue(all(build.parse_dmy(r["date_of_award"]) for r in rows))
        launched = [r for r in rows if r["date_of_launch"].strip().lower() != "na"]
        self.assertEqual(len(launched), 30)
        for r in launched:
            self.assertLessEqual(build.parse_dmy(r["date_of_launch"]),
                                 build.parse_dmy(r["date_of_tender_closing_or_auction"]))
            self.assertLessEqual(build.parse_dmy(r["date_of_tender_closing_or_auction"]),
                                 build.parse_dmy(r["date_of_award"]))

    def test_snapshot_row_is_the_expected_sale(self):
        records = build.normalise_records(helpers.SNAPSHOT_DIR)
        hits = [r for r in records if r["note"] == build.SALE_NOTE
                and r["title"].startswith("Lorong Chencharu Land Parcel 10")]
        self.assertEqual(len(hits), 1)
        rec = hits[0]
        self.assertEqual(rec["title"], "Lorong Chencharu Land Parcel 10 — Aquarium Fish Export Centre")
        self.assertEqual(rec["date"], "2011-01-12")
        self.assertEqual(rec["value"], 289000)
        self.assertEqual(rec["party"], "Sunbeam Aquarium (Pte) Ltd")
        self.assertEqual(rec["agency"], "Singapore Land Authority")


class NormaliseDatasetsTests(unittest.TestCase):
    def test_maps_fields_and_age(self):
        rows = [
            {"datasetId": "d_b", "name": "Beta", "managedByAgencyName": " Agency B ",
             "format": "CSV", "lastUpdatedAt": "2026-12-02T00:00:00+08:00",
             "coverageStart": "2020-01-01T00:00:00+08:00", "coverageEnd": "2026-01-01T00:00:00+08:00",
             "isDeprecated": True},
            {"datasetId": "d_a", "name": "alpha", "managedByAgencyName": "Agency A",
             "format": "GEOJSON", "lastUpdatedAt": "not a date", "isDeprecated": False},
        ]
        out = build.normalise_datasets(rows, dt.date(2027, 1, 1))
        self.assertEqual([d["id"] for d in out], ["d_a", "d_b"])  # sorted by casefolded name
        a, b = out
        self.assertEqual(a["agency"], "Agency A")
        self.assertEqual(a["category"], "GEOJSON")
        self.assertIsNone(a["age"])
        self.assertFalse(a["deprecated"])
        self.assertEqual(b["agency"], "Agency B")
        self.assertEqual(b["age"], 30)
        self.assertEqual(b["covStart"], "2020-01-01T00:00:00+08:00")
        self.assertEqual(b["covEnd"], "2026-01-01T00:00:00+08:00")
        self.assertTrue(b["deprecated"])
        self.assertEqual(b["description"], "")
        self.assertEqual(b["date"] if "date" in b else b["updated"], "2026-12-02T00:00:00+08:00")

    def test_description_is_whitespace_normalised(self):
        rows = [{"datasetId": "d_c", "name": "Gamma",
                 "description": "  Source:  Agency\r\n\r\nSurvey period:\t2024  \n footnotes: a & b "}]
        out = build.normalise_datasets(rows, dt.date(2027, 1, 1))
        self.assertEqual(out[0]["description"], "Source: Agency Survey period: 2024 footnotes: a & b")
        # key order matches the README data dictionary and the payload row order
        self.assertEqual(list(out[0].keys()),
                         ["id", "name", "agency", "category", "updated", "age",
                          "covStart", "covEnd", "deprecated", "description"])

    def test_missing_fields_default(self):
        out = build.normalise_datasets([{"datasetId": "d_x"}], dt.date(2027, 1, 1))
        self.assertEqual(out[0], {
            "id": "d_x", "name": "", "agency": "", "category": "", "updated": "",
            "age": None, "covStart": "", "covEnd": "", "deprecated": False,
            "description": "",
        })


class JsJsonTests(unittest.TestCase):
    def test_escapes_script_breaking_sequences(self):
        obj = {"name": "</script><img src=x onerror=1> & \"q\"", "sep": "a\u2028b\u2029c"}
        out = build.js_json(obj)
        self.assertNotIn("</", out)
        self.assertIn("<\\/script>", out)
        self.assertNotIn("\u2028", out)
        self.assertNotIn("\u2029", out)
        self.assertEqual(json.loads(out), obj)

    def test_is_compact_and_deterministic(self):
        obj = {"b": 1, "a": [1, 2, {"c": "x"}]}
        self.assertEqual(build.js_json(obj), '{"a":[1,2,{"c":"x"}],"b":1}')
        self.assertEqual(build.js_json(obj), build.js_json(obj))


class EncodePayloadTests(unittest.TestCase):
    def test_shapes_and_indices(self):
        datasets = [
            {"id": "d_1", "name": "One", "agency": "B", "category": "CSV", "updated": "u", "age": 1,
             "covStart": "", "covEnd": "c", "deprecated": False, "description": "first"},
            {"id": "d_2", "name": "Two", "agency": "A", "category": "PDF", "updated": "u", "age": None,
             "covStart": "s", "covEnd": "", "deprecated": True, "description": ""},
        ]
        records = [
            {"kind": "contract", "title": "C", "agency": "A", "category": "CSV", "date": "2025-01-01",
             "value": 10, "unit": "SGD", "party": "P", "ref": "R", "note": "N1"},
            {"kind": "tender", "title": "T", "agency": "B", "category": "PDF", "date": "2024-01-01",
             "value": None, "unit": "SGD/month", "party": "", "ref": "R2", "note": ""},
        ]
        manifest = {
            "snapshot": "2027-01-01",
            "licence": "L",
            "catalogue": {"sha256": "abc"},
            "sources": {s["key"]: {"records": 0} for s in sources.SOURCES},
        }
        payload = build.encode_payload(datasets, records, manifest)
        meta = payload["META"]
        self.assertEqual(payload["AG"], ["A", "B"])
        self.assertEqual(payload["CAT"], ["CSV", "PDF"])
        self.assertEqual(payload["NOTE"], ["", "N1"])
        self.assertEqual(payload["UNITS"], ["SGD", "SGD/month"])
        self.assertEqual(payload["KINDS"], ["dataset", "contract", "tender", "budget"])
        self.assertEqual(meta["snapshot"], "2027-01-01")
        self.assertEqual(meta["datasets"], 2)
        self.assertEqual(meta["records"], 2)
        self.assertEqual(meta["byKind"], {"dataset": 2, "contract": 1, "tender": 1, "budget": 0})
        self.assertEqual(meta["agencies"], 2)
        self.assertEqual(meta["categories"], 2)
        self.assertEqual(meta["catalogueSha256"], "abc")
        self.assertEqual(payload["D"], [
            ["d_1", "One", 1, 0, "u", 1, "", "c", False, "first"],
            ["d_2", "Two", 0, 1, "u", None, "s", "", True, ""],
        ])
        self.assertEqual(payload["R"], [
            [1, "C", 0, 0, "2025-01-01", 10, 0, "P", "R", 1],
            [2, "T", 1, 1, "2024-01-01", None, 1, "", "R2", 0],
        ])
        self.assertEqual(len(meta["sources"]), 5)
        for info, src in zip(meta["sources"], sources.SOURCES):
            self.assertEqual(info["pageUrl"], "https://data.gov.sg/datasets/%s/view" % src["dataset_id"])
            self.assertEqual(info["records"], 0)


class RenderEscapingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="sg-gov-render-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.snap = helpers.make_hostile_snapshot(self.tmp)
        self.html = build.render_html(self.snap)
        self.payload = helpers.extract_payload(self.html)

    def test_payload_round_trips_raw_strings(self):
        names = [row[1] for row in self.payload["D"]]
        self.assertIn(helpers.HOSTILE_NAME, names)
        self.assertIn("Dataset With Hostile ID", names)
        titles = [row[1] for row in self.payload["R"]]
        self.assertIn(helpers.HOSTILE_NAME, titles)
        # the dataset description (position 9) round-trips too, with its markup intact
        descs = [row[9] for row in self.payload["D"]]
        self.assertIn(helpers.HOSTILE_DESC, descs)
        formats = [row[3] for row in self.payload["D"]]
        self.assertTrue(all(isinstance(i, int) and i >= 0 for i in formats))
        self.assertIn(self.payload["CAT"].index(helpers.HOSTILE_FORMAT), formats)

    def test_no_extra_closing_script_tag(self):
        # the only thing that can break out of a <script> element is "</script"
        self.assertEqual(self.html.count("</script"), 1)
        self.assertIn("<\\/script>", self.html)

    def test_static_markup_has_no_data_strings(self):
        head = self.html.split("<script>", 1)[0]
        for hostile in (helpers.HOSTILE_NAME, helpers.HOSTILE_AGENCY, helpers.HOSTILE_DATE,
                        "<img", "<svg", "<b>bold", "<u>status"):
            self.assertNotIn(hostile, head)
        # the snapshot date in the header comes from the snapshot directory name
        self.assertIn("snapshot 2027-01-01", head)

    def test_hostile_source_list_is_escaped_static_text(self):
        # source list comes from sources.py constants, not from the data
        self.assertIn("Government Procurement via GeBIZ", self.html)

    def test_js_escaping_helper_covers_quotes_and_ampersands(self):
        source = helpers.read_text(helpers.TEMPLATE_PATH)
        self.assertIn('replace(/[&<>"]/g', source)
        self.assertIn("&amp;", source)
        self.assertIn("&lt;", source)
        self.assertIn("&gt;", source)
        self.assertIn("&quot;", source)


class CliArgsTests(unittest.TestCase):
    def test_main_renders_from_given_snapshot(self):
        tmp = tempfile.mkdtemp(prefix="sg-gov-cli-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        snap = helpers.make_fixture_snapshot(os.path.join(tmp, "2027-01-01"))
        out = os.path.join(tmp, "index.html")
        from unittest import mock
        with mock.patch.object(build, "OUTPUT_PATH", out):
            rc = helpers.quiet(build.main, [snap])
        self.assertEqual(rc, 0)
        self.assertEqual(helpers.read_text(out), build.render_html(snap))

    def test_main_check_against_explicit_snapshot(self):
        tmp = tempfile.mkdtemp(prefix="sg-gov-cli2-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        snap = helpers.make_fixture_snapshot(os.path.join(tmp, "2027-01-01"))
        out = os.path.join(tmp, "index.html")
        from unittest import mock
        with mock.patch.object(build, "OUTPUT_PATH", out):
            self.assertEqual(helpers.quiet(build.main, [snap, "--check"]), 1)
            with open(out, "w", encoding="utf-8") as fh:
                fh.write(build.render_html(snap))
            self.assertEqual(helpers.quiet(build.main, [snap, "--check"]), 0)


if __name__ == "__main__":
    unittest.main()
