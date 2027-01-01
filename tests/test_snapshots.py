"""Archive snapshot tests: committed data, manifest integrity, counts and the build."""
from __future__ import annotations

import collections
import datetime as dt
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from tests import helpers
from tests.helpers import build, refresh, sources


class ManifestTests(unittest.TestCase):
    def test_manifest_hashes_and_counts_match_files(self):
        manifest = helpers.snapshot()["manifest"]
        self.assertEqual(manifest["snapshot"], helpers.SNAPSHOT_NAME)
        self.assertEqual(manifest["generatedBy"], "refresh.py")
        self.assertEqual(manifest["licence"], "Singapore Open Data Licence version 1.0")
        self.assertEqual(manifest["licenceUrl"], "https://data.gov.sg/open-data-licence")

        cat = manifest["catalogue"]
        self.assertEqual(cat["file"], "catalogue.json")
        self.assertEqual(cat["url"], sources.CATALOGUE_PAGE_URL)
        catalogue_bytes = helpers.read_bytes(os.path.join(helpers.SNAPSHOT_DIR, "catalogue.json"))
        self.assertEqual(cat["sha256"], helpers.sha256(catalogue_bytes))
        self.assertEqual(cat["records"], len(helpers.snapshot()["catalogue"]))
        self.assertEqual(cat["pages"], 563)
        self.assertEqual(cat["pages"] * 10 - cat["records"], 2)  # last page is short

        self.assertEqual(set(manifest["sources"]), {s["key"] for s in sources.SOURCES})
        for src in sources.SOURCES:
            info = manifest["sources"][src["key"]]
            self.assertEqual(info["datasetId"], src["dataset_id"])
            self.assertEqual(info["title"], src["title"])
            self.assertEqual(info["publisher"], src["publisher"])
            self.assertEqual(info["file"], "sources/" + src["file"])
            on_disk = helpers.read_bytes(os.path.join(helpers.SNAPSHOT_DIR, info["file"]))
            self.assertEqual(info["sha256"], helpers.sha256(on_disk))
            rows = build._read_csv(helpers.SNAPSHOT_DIR, src["key"])
            self.assertEqual(info["records"], len(rows))

    def test_manifest_matches_source_registry(self):
        manifest = helpers.snapshot()["manifest"]
        self.assertEqual(len(manifest["sources"]), 4)
        for src in sources.SOURCES:
            self.assertEqual(manifest["sources"][src["key"]]["datasetId"], src["dataset_id"])


class CatalogueTests(unittest.TestCase):
    def setUp(self):
        self.catalogue = helpers.snapshot()["catalogue"]

    def test_schema_and_required_fields(self):
        allowed = set(refresh.CATALOGUE_KEYS) | {"description", "createdAt", "status"}
        for rec in self.catalogue:
            self.assertIsInstance(rec, dict)
            self.assertRegex(rec["datasetId"], r"^d_[0-9a-f]+$")
            self.assertTrue(rec["name"].strip())
            self.assertTrue(rec["format"].strip())
            self.assertTrue(rec["managedByAgencyName"].strip())
            self.assertRegex(rec["lastUpdatedAt"], r"^\d{4}-\d{2}-\d{2}T")
            self.assertRegex(rec["createdAt"], r"^\d{4}-\d{2}-\d{2}T")
            self.assertIsInstance(rec["isDeprecated"], bool)
            self.assertIsInstance(rec["status"], str)
            self.assertTrue(rec.get("description") is None or isinstance(rec.get("description"), str))
            for key in ("coverageStart", "coverageEnd"):
                if key in rec:
                    self.assertIsInstance(rec[key], str)
            self.assertLessEqual(set(rec), allowed)

    def test_canonical_key_order(self):
        for rec in self.catalogue:
            expected = ([k for k in refresh.CATALOGUE_KEYS if k in rec]
                        + sorted(k for k in rec if k not in refresh.CATALOGUE_KEYS))
            self.assertEqual(list(rec.keys()), expected)

    def test_sorted_by_id_and_unique(self):
        ids = [r["datasetId"] for r in self.catalogue]
        self.assertEqual(ids, sorted(ids))
        self.assertEqual(len(ids), len(set(ids)))

    def test_counts_and_quality_figures(self):
        cat = self.catalogue
        self.assertEqual(len(cat), 5628)
        self.assertEqual(sum(1 for r in cat if r["isDeprecated"]), 158)
        self.assertEqual(sum(1 for r in cat if not r.get("coverageStart")), 2225)
        self.assertEqual(sum(1 for r in cat if not r.get("coverageEnd")), 2761)
        self.assertEqual(sum(1 for r in cat if not r.get("coverageStart") and not r.get("coverageEnd")), 2222)
        self.assertEqual(sum(1 for r in cat if not (r.get("description") or "").strip()), 554)

        names = collections.Counter(r["name"] for r in cat)
        dups = {name: n for name, n in names.items() if n > 1}
        self.assertEqual(len(dups), 54)
        self.assertEqual(sum(dups.values()), 108)

    def test_formats(self):
        counts = collections.Counter(r["format"] for r in self.catalogue)
        self.assertEqual(dict(counts), {"CSV": 4995, "GEOJSON": 579, "XLSX": 30, "API": 22, "PDF": 2})

    def test_agencies(self):
        dataset_agencies = collections.Counter((r.get("managedByAgencyName") or "").strip() for r in self.catalogue)
        every_agency = {d["agency"] for d in helpers.snapshot()["datasets"]} | {
            r["agency"] for r in helpers.snapshot()["records"]}
        self.assertEqual(len(dataset_agencies), 74)          # agencies that publish datasets
        self.assertEqual(len(every_agency), 150)             # agency dropdown across all collections
        self.assertTrue(all(a.strip() for a in every_agency))
        self.assertEqual(dataset_agencies.most_common(1)[0][0], "Singapore Department of Statistics")
        self.assertEqual(dataset_agencies.most_common(1)[0][1], 3255)
        self.assertEqual(round(3255 / 5628 * 100, 1), 57.8)

    def test_age_buckets(self):
        ds = helpers.snapshot()["datasets"]
        buckets = collections.Counter()
        for d in ds:
            age = d["age"]
            if age is None:
                buckets["unknown"] += 1
            elif age <= 30:
                buckets["<=30"] += 1
            elif age <= 90:
                buckets["31-90"] += 1
            elif age <= 365:
                buckets["91-365"] += 1
            elif age <= 730:
                buckets["1-2y"] += 1
            else:
                buckets[">2y"] += 1
        self.assertEqual(dict(buckets), {"<=30": 449, "31-90": 2769, "91-365": 719,
                                         "1-2y": 342, ">2y": 1349})
        self.assertEqual(sum(buckets.values()), 5628)
        updated = [d["updated"] for d in ds if d["updated"]]
        self.assertEqual(min(updated)[:10], "2011-03-18")
        self.assertEqual(max(updated)[:10], "2027-01-01")


class RecordTests(unittest.TestCase):
    def setUp(self):
        snap = helpers.snapshot()
        self.records = snap["records"]
        self.payload = snap["payload"]

    def test_total_and_kind_counts(self):
        kinds = collections.Counter(r["kind"] for r in self.records)
        self.assertEqual(dict(kinds), {"contract": 17825, "budget": 1560, "tender": 1228})
        self.assertEqual(len(self.records), 20613)
        self.assertEqual(len(self.records) + 5628, 26241)
        self.assertEqual(self.payload["META"]["byKind"],
                         {"dataset": 5628, "contract": 17825, "tender": 1228, "budget": 1560})

    def test_record_schema(self):
        ag = set(self.payload["AG"])
        cat = set(self.payload["CAT"])
        self.assertEqual(len(ag), 150)
        self.assertEqual(len(cat), 22)
        required = {"kind", "title", "agency", "category", "date", "value", "unit", "party", "ref", "note"}
        for r in self.records:
            self.assertEqual(set(r.keys()), required)
            self.assertIn(r["kind"], ("contract", "tender", "budget"))
            self.assertTrue(r["title"].strip())
            self.assertIn(r["agency"], ag)
            self.assertIn(r["category"], cat)
            self.assertIn(r["unit"], build.UNITS)
            self.assertRegex(r["date"], r"^\d{4}-\d{2}-\d{2}$")
            self.assertTrue(r["value"] is None or (isinstance(r["value"], (int, float))
                                                   and abs(r["value"]) < 1e15))
            for text in ("party", "ref", "note"):
                self.assertIsInstance(r[text], str)

    def test_contracts(self):
        contracts = [r for r in self.records if r["kind"] == "contract"]
        self.assertEqual(len(contracts), 17825)
        values = [r["value"] for r in contracts]
        self.assertTrue(all(v is not None and v >= 0 for v in values))
        self.assertTrue(all(r["party"].strip() for r in contracts))
        self.assertTrue(all(r["ref"].strip() for r in contracts))
        self.assertTrue(all(r["note"] in {"Awarded to Suppliers", "Awarded by Items", "Award by interface record"}
                            for r in contracts))
        total = sum(values)
        self.assertEqual(round(total / 1e9, 1), 123.8)
        ordered = sorted(values)
        median = ordered[len(ordered) // 2] if len(ordered) % 2 else (
            ordered[len(ordered) // 2 - 1] + ordered[len(ordered) // 2]) / 2
        self.assertEqual(median, 196960)
        self.assertEqual(sum(1 for v in values if v >= 1_000_000), 4476)
        self.assertEqual(sum(1 for v in values if v >= 10_000_000), 1248)
        self.assertEqual(len({r["party"] for r in contracts}), 6151)

        by_agency = collections.defaultdict(float)
        for r in contracts:
            by_agency[r["agency"]] += r["value"]
        top = sorted(by_agency.items(), key=lambda kv: kv[1], reverse=True)[:3]
        self.assertEqual([a for a, _ in top], ["Land Transport Authority",
                                               "Housing and Development Board",
                                               "Ministry of Health-Ministry Headquarter"])
        self.assertEqual([round(v / 1e9, 1) for _, v in top], [34.8, 33.4, 10.4])

    def test_no_award_tenders(self):
        no_award = [r for r in self.records if r["kind"] == "tender" and r["category"] != build.SLA_CATEGORY]
        self.assertEqual(len(no_award), 639)
        self.assertEqual(len(self.records) - 17825 - 1560, 1228)  # 639 GeBIZ + 589 SLA
        for r in no_award:
            self.assertIsNone(r["value"])
            self.assertEqual(r["party"], "")
            self.assertTrue(r["ref"].strip())
            self.assertEqual(r["note"], "No award")

    def test_sla_tenders(self):
        sla = [r for r in self.records if r["category"] == build.SLA_CATEGORY]
        self.assertEqual(len(sla), 589)
        self.assertEqual(sum(1 for r in sla if r["value"] is not None), 521)
        self.assertTrue(all(r["unit"] == "SGD/month" for r in sla))
        self.assertTrue(all(r["agency"] == "Singapore Land Authority" for r in sla))
        self.assertTrue(all(r["kind"] == "tender" for r in sla))
        dates = sorted(r["date"] for r in sla)
        self.assertEqual((dates[0], dates[-1]), ("2004-05-18", "2025-12-18"))
        # placeholder bidders are cleared
        self.assertTrue(all(r["party"] not in {"na", "NA", "n.a.", "No Award", "No Bidders", "-"} for r in sla))

    def test_budget_lines(self):
        budget = [r for r in self.records if r["kind"] == "budget"]
        self.assertEqual(len(budget), 1560)
        self.assertTrue(all(r["unit"] == "SGD" for r in budget))
        self.assertTrue(all(r["agency"] == "Ministry of Finance" for r in budget))
        self.assertEqual(sum(1 for r in budget if r["date"].startswith("1997")), 52)
        self.assertEqual(sum(1 for r in budget if r["date"].startswith("2026")), 52)
        negatives = [r for r in budget if r["value"] is not None and r["value"] < 0]
        self.assertEqual(len(negatives), 49)
        self.assertTrue(all(r["category"] == "Balance" for r in negatives))

    def test_category_totals(self):
        cats = collections.Counter(r["category"] for r in self.records)
        expected = {
            "Others": 5804, "Construction & works": 3038, "Facilities & estate": 2348,
            "IT & digital": 2238, "Consultancy & professional": 1743, "Goods & equipment": 1716,
            "Health & medical": 730, "Manpower & training": 601, "State property": 589,
            "Transport & logistics": 246,
        }
        for name, count in expected.items():
            self.assertEqual(cats[name], count, name)
        gebiz_categories = sum(cats[c] for c in expected if c != build.SLA_CATEGORY)
        self.assertEqual(gebiz_categories, 18464)  # all GeBIZ rows (awards + no-award)
        self.assertEqual(cats[build.SLA_CATEGORY], 589)  # all SLA rows

    def test_derived_categories_are_documented(self):
        self.assertTrue(build.CATEGORY_RULES)
        self.assertEqual(build.CATEGORY_RULES[0][0], "IT & digital")
        self.assertEqual(build.OTHER_CATEGORY, "Others")
        self.assertEqual(build.SLA_CATEGORY, "State property")


class CoverageTests(unittest.TestCase):
    """META.coverage: per-collection date spans derived from the snapshot."""

    def test_meta_coverage_matches_the_committed_snapshot(self):
        payload = helpers.extract_payload(helpers.read_text(helpers.INDEX_PATH))
        meta = payload["META"]
        cov = meta["coverage"]
        snap = helpers.snapshot()
        records = snap["records"]
        datasets = snap["datasets"]

        def span(rows):
            dates = sorted(r["date"] for r in rows if r["date"])
            return {"min": dates[0], "max": dates[-1], "rows": len(rows)}

        # Recompute every span from data/2027-01-01 independently of build.py.
        expected = {kind: span([r for r in records if r["kind"] == kind])
                    for kind in ("contract", "tender", "budget")}
        sla = [r for r in records if r["kind"] == "tender" and r["category"] == build.SLA_CATEGORY]
        gebiz = [r for r in records if r["kind"] == "tender" and r["category"] != build.SLA_CATEGORY]
        expected["tender"]["sources"] = {"gebiz": span(gebiz), "sla": span(sla)}
        updated = sorted(d["updated"][:10] for d in datasets if d["updated"])
        expected["datasets"] = {"minUpdated": updated[0], "maxUpdated": updated[-1],
                                "rows": len(datasets)}
        self.assertEqual(cov, expected)

        # The spans quoted by the improvement card and the README.
        self.assertEqual(cov["contract"], {"min": "2021-04-01", "max": "2026-03-31", "rows": 17825})
        self.assertEqual(cov["tender"], {
            "min": "2004-05-18", "max": "2026-03-18", "rows": 1228,
            "sources": {"gebiz": {"min": "2021-04-06", "max": "2026-03-18", "rows": 639},
                        "sla": {"min": "2004-05-18", "max": "2025-12-18", "rows": 589}},
        })
        self.assertEqual(cov["budget"], {"min": "1997-01-01", "max": "2026-04-01", "rows": 1560})
        self.assertEqual(cov["datasets"], {"minUpdated": "2011-03-18",
                                           "maxUpdated": "2027-01-01", "rows": 5628})

        # Budget sub-sources: expenditure FY start dates (1 April) and fiscal year starts.
        expenditure = build.normalise_expenditure(
            build._read_csv(helpers.SNAPSHOT_DIR, "government_total_expenditure"))
        fiscal = build.normalise_fiscal(
            build._read_csv(helpers.SNAPSHOT_DIR, "government_fiscal_position"))
        exp_dates = sorted(r["date"] for r in expenditure)
        fis_dates = sorted(r["date"] for r in fiscal)
        self.assertEqual((exp_dates[0], exp_dates[-1], len(expenditure)),
                         ("1997-04-01", "2026-04-01", 1200))
        self.assertEqual((fis_dates[0], fis_dates[-1], len(fiscal)),
                         ("1997-01-01", "2026-01-01", 360))

        # GeBIZ's own catalogue metadata carries the same coverage end: source lag,
        # not an archive defect. The newest award is 276 days before the snapshot.
        gebiz_meta = next(r for r in snap["catalogue"]
                          if r["datasetId"] == "d_acde1106003906a75c3fa052592f2fcb")
        self.assertEqual(gebiz_meta["coverageStart"][:10], "2021-04-01")
        self.assertEqual(gebiz_meta["coverageEnd"][:10], "2026-03-31")
        self.assertEqual((dt.date.fromisoformat(meta["snapshot"])
                          - dt.date.fromisoformat(cov["contract"]["max"])).days, 276)

    def test_coverage_is_computed_from_the_data_not_hand_typed(self):
        tmp = tempfile.mkdtemp(prefix="sg-gov-cov-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        rows = {
            "gebiz_procurement": [
                {"tender_no": "R1", "tender_description": "A", "agency": "Agency One",
                 "award_date": "1/2/2024", "tender_detail_status": "Awarded to Suppliers",
                 "supplier_name": "S1", "awarded_amt": "10"},
                {"tender_no": "R2", "tender_description": "B", "agency": "Agency One",
                 "award_date": "3/4/2025", "tender_detail_status": "Awarded to Suppliers",
                 "supplier_name": "S1", "awarded_amt": "20"},
                {"tender_no": "R3", "tender_description": "C", "agency": "Agency One",
                 "award_date": "5/6/2025", "tender_detail_status": "Awarded to No Suppliers",
                 "supplier_name": "", "awarded_amt": "0"},
            ],
            "sla_tender_results": [
                {"year": "2020", "property_location": "L", "mode_of_allocation": "M",
                 "tendered_uses": "U", "award_date": "7/8/2020",
                 "award_value_per_month_for_the_first_term_tenancy": "5",
                 "successful_bidder": "B"},
            ],
            "government_total_expenditure": [
                {"financial_year": "2019", "actual_revised_estimated": "Actual", "sector": "S",
                 "ministry": "Health", "type": "Operating", "amount_in_millions": "1"},
            ],
            "government_fiscal_position": [
                {"year_of_balance": "2018", "actual_revised_estimated": "Actual",
                 "category": "C", "item": "I", "amount_in_millions": "2"},
            ],
        }
        snap = helpers.make_fixture_snapshot(os.path.join(tmp, "2026-01-01"), source_rows=rows)
        cov = helpers.extract_payload(build.render_html(snap))["META"]["coverage"]
        self.assertEqual(cov["contract"], {"min": "2024-02-01", "max": "2025-04-03", "rows": 2})
        self.assertEqual(cov["tender"]["sources"], {
            "gebiz": {"min": "2025-06-05", "max": "2025-06-05", "rows": 1},
            "sla": {"min": "2020-07-08", "max": "2020-07-08", "rows": 1},
        })
        self.assertEqual(cov["tender"]["min"], "2020-07-08")
        self.assertEqual(cov["tender"]["max"], "2025-06-05")
        self.assertEqual(cov["budget"], {"min": "2018-01-01", "max": "2019-04-01", "rows": 2})
        self.assertEqual(cov["datasets"], {"minUpdated": "2026-06-01",
                                           "maxUpdated": "2026-06-01", "rows": 1})


class SnapshotDiscoveryTests(unittest.TestCase):
    def test_snapshot_dirs_and_latest(self):
        self.assertEqual(build.snapshot_dirs(), [helpers.SNAPSHOT_NAME])
        self.assertEqual(build.latest_snapshot(), helpers.SNAPSHOT_DIR)

    def test_latest_picks_newest_dated_directory_only(self):
        tmp = tempfile.mkdtemp(prefix="sg-gov-snap-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        for name in ("2026-11-06", "2027-01-01", "2027-12-31", "notes", "2027-1-1", ".hidden"):
            os.makedirs(os.path.join(tmp, name), exist_ok=True)
        with open(os.path.join(tmp, "2028-01-01"), "w", encoding="utf-8") as fh:
            fh.write("not a directory")
        self.assertEqual(build.snapshot_dirs(tmp), ["2026-11-06", "2027-01-01", "2027-12-31"])
        self.assertEqual(build.latest_snapshot(tmp), os.path.join(tmp, "2027-12-31"))

    def test_latest_raises_when_no_snapshot(self):
        tmp = tempfile.mkdtemp(prefix="sg-gov-none-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        with self.assertRaises(SystemExit):
            build.latest_snapshot(tmp)


class BuildTests(unittest.TestCase):
    def test_build_is_deterministic_and_index_is_current(self):
        html1 = build.render_html(helpers.SNAPSHOT_DIR)
        html2 = build.render_html(helpers.SNAPSHOT_DIR)
        self.assertEqual(html1, html2)
        index_text = helpers.read_text(helpers.INDEX_PATH)
        self.assertEqual(html1, index_text)
        self.assertEqual(helpers.sha256(html1.encode("utf-8")),
                         "a5d4a1e708740f0d8e0e55283d9738449aeadcee148297a763a0a5e0085fd600")
        self.assertGreater(len(html1), 5_000_000)
        self.assertEqual(helpers.read_bytes(helpers.INDEX_PATH),
                         html1.encode("utf-8"))

    def test_check_mode_exit_codes(self):
        self.assertEqual(helpers.quiet(build.main, ["--check"]), 0)
        tmp = tempfile.mkdtemp(prefix="sg-gov-check-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        out = os.path.join(tmp, "index.html")
        with mock.patch.object(build, "OUTPUT_PATH", out):
            self.assertEqual(helpers.quiet(build.main, ["--check"]), 1)  # missing output is stale
            with open(out, "w", encoding="utf-8") as fh:
                fh.write("<html>stale</html>")
            self.assertEqual(helpers.quiet(build.main, ["--check"]), 1)
            shutil.copyfile(helpers.INDEX_PATH, out)
            self.assertEqual(helpers.quiet(build.main, ["--check"]), 0)

    def test_render_rejects_non_date_snapshot_name(self):
        tmp = tempfile.mkdtemp(prefix="sg-gov-baddir-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        bad = helpers.make_fixture_snapshot(os.path.join(tmp, "latest"))
        with self.assertRaises(ValueError):
            build.render_html(bad)

    def test_cli_build_check_subprocess(self):
        proc = subprocess.run([sys.executable, os.path.join(helpers.ROOT, "build.py"), "--check"],
                              cwd=helpers.ROOT, capture_output=True, text=True, timeout=180)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("up to date", proc.stdout)

    def test_cli_help_works_offline(self):
        for script in ("build.py", "refresh.py"):
            proc = subprocess.run([sys.executable, os.path.join(helpers.ROOT, script), "--help"],
                                  cwd=helpers.ROOT, capture_output=True, text=True, timeout=60)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("usage:", proc.stdout.lower())


class EmbeddedPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = helpers.read_text(helpers.INDEX_PATH)
        cls.payload = helpers.extract_payload(cls.html)
        cls.snap = helpers.snapshot()

    def test_payload_matches_snapshot(self):
        meta = self.payload["META"]
        manifest = self.snap["manifest"]
        self.assertEqual(meta["snapshot"], helpers.SNAPSHOT_NAME)
        self.assertEqual(meta["licence"], "Singapore Open Data Licence version 1.0")
        self.assertEqual(meta["licenceUrl"], "https://data.gov.sg/open-data-licence")
        self.assertEqual(meta["datasets"], 5628)
        self.assertEqual(meta["records"], 20613)
        self.assertEqual(meta["agencies"], 150)
        self.assertEqual(meta["categories"], 22)
        self.assertEqual(meta["catalogueSha256"], manifest["catalogue"]["sha256"])
        self.assertEqual(len(meta["sources"]), 4)
        for info, src in zip(meta["sources"], sources.SOURCES):
            self.assertEqual(info["key"], src["key"])
            self.assertEqual(info["datasetId"], src["dataset_id"])
            self.assertEqual(info["pageUrl"], "https://data.gov.sg/datasets/%s/view" % src["dataset_id"])
            self.assertEqual(info["records"], manifest["sources"][src["key"]]["records"])

    def test_payload_arrays_are_sorted_and_mapped(self):
        ag = self.payload["AG"]
        cat = self.payload["CAT"]
        self.assertEqual(ag, sorted(set(ag)))
        self.assertEqual(cat, sorted(set(cat)))
        self.assertEqual(len(ag), self.payload["META"]["agencies"])
        self.assertEqual(len(cat), self.payload["META"]["categories"])
        self.assertEqual(self.payload["KINDS"], ["dataset", "contract", "tender", "budget"])
        self.assertEqual(self.payload["UNITS"], ["SGD", "SGD/month"])

    def test_payload_row_shapes(self):
        d_rows = self.payload["D"]
        r_rows = self.payload["R"]
        self.assertEqual(len(d_rows), 5628)
        self.assertEqual(len(r_rows), 20613)
        for row in d_rows:
            self.assertEqual(len(row), 10)
            self.assertRegex(row[0], r"^d_[0-9a-f]+$")
            self.assertTrue(0 <= row[2] < len(self.payload["AG"]))
            self.assertTrue(0 <= row[3] < len(self.payload["CAT"]))
            self.assertIsInstance(row[8], bool)
            self.assertIsInstance(row[9], str)
            self.assertNotIn("\r", row[9])
            self.assertNotIn("\n", row[9])
            self.assertEqual(row[9], row[9].strip())
        for row in r_rows:
            self.assertEqual(len(row), 10)
            self.assertIn(row[0], (1, 2, 3))
            self.assertTrue(0 <= row[2] < len(self.payload["AG"]))
            self.assertTrue(0 <= row[3] < len(self.payload["CAT"]))
            self.assertTrue(0 <= row[6] < len(self.payload["UNITS"]))
            self.assertTrue(0 <= row[9] < len(self.payload["NOTE"]))
        kinds = collections.Counter(r[0] for r in r_rows)
        self.assertEqual(kinds, {1: 17825, 2: 1228, 3: 1560})

    def test_page_is_self_contained_offline(self):
        html = self.html
        self.assertEqual(html.count("<script"), 1)
        self.assertEqual(html.count("</script>"), 1)
        self.assertNotRegex(html, r"<script[^>]*\bsrc\s*=")
        # The only <link> is the inline data: URI favicon; no stylesheet links.
        links = re.findall(r"<link\b[^>]*>", html)
        self.assertEqual(len(links), 1, links)
        self.assertIn('rel="icon"', links[0])
        self.assertIn('href="data:image/svg+xml,', links[0])
        self.assertNotRegex(html, r"<link[^>]*rel=\"stylesheet\"")
        self.assertNotRegex(html, r"<link[^>]*href=\"https?://")
        self.assertNotIn("XMLHttpRequest", html)
        self.assertNotIn("@import", html)
        self.assertNotRegex(html, r"url\(\s*['\"]?https?://")
        # Fonts are the shared WOFF2 subset embedded as data: URIs, never TTFs.
        self.assertEqual(html.count("data:font/woff2;base64,"), 5)
        self.assertNotRegex(html, r"\.ttf")
        for match in re.finditer(r'\b(?:src|href)="(https?://[^"]+)"', html):
            self.assertIn("data.gov.sg", match.group(1),
                          "external resource reference: %s" % match.group(1))
        self.assertIn('<meta name="description"', html)
        self.assertIn('<meta name="viewport"', html)
        self.assertIn('<meta name="theme-color" content="#0c0f12">', html)
        self.assertIn('<link rel="icon" type="image/svg+xml"', html)

    def test_page_header_and_attribution_are_generated(self):
        html = self.html
        title = re.search(r"<title>(.*?)</title>", html, re.DOTALL).group(1)
        self.assertIn("5,628 datasets", title)
        self.assertIn("17,825 contract awards", title)
        self.assertIn("1,228 tenders", title)
        self.assertIn("1,560 budget lines", title)
        self.assertIn("snapshot 2027-01-01", title)
        self.assertIn("Singapore Open Data Licence", html)
        self.assertIn("data.gov.sg/open-data-licence", html)
        self.assertIn("not endorsed by, affiliated with, or officially connected", html)
        self.assertEqual(html.count("__SNAPSHOT__") + html.count("__TITLE__")
                         + html.count("__SUBTITLE__") + html.count("__SOURCE_LIST__")
                         + html.count("__PAYLOAD__") + html.count("__STYLE__")
                         + html.count("__FAVICON__") + html.count("__OG_TITLE__"), 0)


if __name__ == "__main__":
    unittest.main()
