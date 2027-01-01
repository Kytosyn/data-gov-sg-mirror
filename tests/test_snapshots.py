"""Archive snapshot tests: committed data, manifest integrity, counts and the build."""
from __future__ import annotations

import collections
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
        self.assertEqual(len(manifest["sources"]), 7)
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
        self.assertEqual(dict(kinds), {"contract": 17825, "budget": 2318, "tender": 1228})
        self.assertEqual(len(self.records), 21371)
        self.assertEqual(len(self.records) + 5628, 26999)
        self.assertEqual(self.payload["META"]["byKind"],
                         {"dataset": 5628, "contract": 17825, "tender": 1228, "budget": 2318})

    def test_record_schema(self):
        ag = set(self.payload["AG"])
        cat = set(self.payload["CAT"])
        self.assertEqual(len(ag), 150)
        self.assertEqual(len(cat), 28)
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
        self.assertEqual(len(self.records) - 17825 - 2318, 1228)  # 639 GeBIZ + 589 SLA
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
        self.assertEqual(len(budget), 2318)
        self.assertTrue(all(r["unit"] == "SGD" for r in budget))
        self.assertTrue(all(r["agency"] == "Ministry of Finance" for r in budget))
        self.assertEqual(sum(1 for r in budget if r["date"].startswith("1997")), 74)
        self.assertEqual(sum(1 for r in budget if r["date"].startswith("2026")), 104)
        negatives = [r for r in budget if r["value"] is not None and r["value"] < 0]
        self.assertEqual(len(negatives), 49)
        self.assertTrue(all(r["category"] == "Balance" for r in negatives))

    def test_mof_operating_revenue_table(self):
        rev = [r for r in self.records if r["kind"] == "budget" and " revenue, FY" in r["title"]]
        self.assertEqual(len(rev), 434)
        self.assertTrue(all(r["agency"] == "Ministry of Finance" for r in rev))
        self.assertEqual({r["category"] for r in rev}, {"Tax", "Fees and Charges", "Others"})
        self.assertEqual(sum(1 for r in rev if r["category"] == "Tax"), 344)
        self.assertEqual(sum(1 for r in rev if r["category"] == "Fees and Charges"), 60)
        self.assertEqual(sum(1 for r in rev if r["category"] == "Others"), 30)
        self.assertEqual(sorted({r["date"][:4] for r in rev})[0], "1997")
        self.assertEqual(sorted({r["date"][:4] for r in rev})[-1], "2026")
        # FY1997 Actual sums to S$29,182 M; Fiscal Position's aggregate Operating
        # Revenue line is S$29,181 M — a 1 S$M rounding difference.
        total_1997 = sum(r["value"] for r in rev if r["note"] == "FY1997 Actual")
        self.assertEqual(total_1997, 29_182_000_000)
        fiscal = next(r for r in self.records if r["title"] == "Operating Revenue: Revenue, 1997 (Actual)")
        self.assertEqual(fiscal["value"], 29_181_000_000)
        self.assertLessEqual(abs(total_1997 - fiscal["value"]), 1_000_000)
        cit = next(r for r in rev if r["note"] == "FY1997 Actual"
                   and r["title"] == "Corporate Income Tax: Tax revenue, FY1997 (Actual)")
        self.assertEqual(cit["value"], 6_809_000_000)
        self.assertEqual(cit["date"], "1997-04-01")
        self.assertEqual(cit["unit"], "SGD")

    def test_mof_expenditure_by_type_table(self):
        rows = [r for r in self.records if r["kind"] == "budget"
                and r["category"] in {"Running Cost", "Transfers", "Development Expenditure"}]
        self.assertEqual(len(rows), 240)
        self.assertEqual({r["category"] for r in rows},
                         {"Running Cost", "Transfers", "Development Expenditure"})
        self.assertTrue(any(": Development expenditure, FY" in r["title"] for r in rows))
        self.assertTrue(any(": Operating expenditure, FY" in r["title"] for r in rows))
        manpower = [r for r in rows if r["title"].startswith("Expenditure on Manpower: ")
                    and r["note"] == "FY1997 Actual"]
        self.assertEqual(len(manpower), 1)
        self.assertEqual(manpower[0]["title"], "Expenditure on Manpower: Operating expenditure, FY1997 (Actual)")
        self.assertEqual(manpower[0]["value"], 3_063_000_000)
        self.assertEqual(manpower[0]["date"], "1997-04-01")

    def test_mof_statutory_and_trust_funds_table(self):
        funds = [r for r in self.records if r["category"] == "Statutory and Trust Funds"]
        self.assertEqual(len(funds), 84)
        self.assertEqual(len({r["title"].split(", FY")[0] for r in funds}), 28)
        self.assertEqual(sorted({r["date"][:4] for r in funds}), ["2024", "2025", "2026"])
        coastal = next(r for r in funds if r["title"] == "Coastal and Flood Protection Fund, FY2024 (Actual)")
        self.assertEqual(coastal["value"], 215_000_000)
        self.assertEqual(coastal["note"], "FY2024 Actual")
        gst = next(r for r in funds if r["title"] == "GST Voucher Fund, FY2024 (Actual)")
        self.assertEqual(gst["value"], 3_904_000_000)  # source "3,904" has a thousands separator
        self.assertEqual(gst["agency"], "Ministry of Finance")
        self.assertEqual(gst["unit"], "SGD")

    def test_category_totals(self):
        # The procurement classifier distribution covers the non-budget rows only:
        # budget categories are the publishers' own labels (classes, categories,
        # sectors, fund type), one of which is also called "Others".
        cats = collections.Counter(r["category"] for r in self.records if r["kind"] != "budget")
        expected = {
            "Others": 5804, "Construction & works": 3038, "Facilities & estate": 2348,
            "IT & digital": 2238, "Consultancy & professional": 1743, "Goods & equipment": 1716,
            "Health & medical": 730, "Manpower & training": 601, "State property": 589,
            "Transport & logistics": 246,
        }
        for name, count in expected.items():
            self.assertEqual(cats[name], count, name)
        self.assertEqual(sum(cats.values()), 19053)  # all contract and tender rows
        gebiz_categories = sum(cats[c] for c in expected if c != build.SLA_CATEGORY)
        self.assertEqual(gebiz_categories, 18464)  # all GeBIZ rows (awards + no-award)
        self.assertEqual(cats[build.SLA_CATEGORY], 589)  # all SLA rows
        budget_cats = collections.Counter(r["category"] for r in self.records if r["kind"] == "budget")
        self.assertEqual(budget_cats["Tax"], 344)
        self.assertEqual(budget_cats["Running Cost"], 90)
        self.assertEqual(budget_cats["Transfers"], 90)
        self.assertEqual(budget_cats["Development Expenditure"], 60)
        self.assertEqual(budget_cats["Statutory and Trust Funds"], 84)

    def test_derived_categories_are_documented(self):
        self.assertTrue(build.CATEGORY_RULES)
        self.assertEqual(build.CATEGORY_RULES[0][0], "IT & digital")
        self.assertEqual(build.OTHER_CATEGORY, "Others")
        self.assertEqual(build.SLA_CATEGORY, "State property")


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
                         "518b318aee996fabe55cf2bd432d7c7a6479b23c8c7555cc7ad112a380c62d3b")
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
        self.assertEqual(meta["records"], 21371)
        self.assertEqual(meta["agencies"], 150)
        self.assertEqual(meta["categories"], 28)
        self.assertEqual(meta["catalogueSha256"], manifest["catalogue"]["sha256"])
        self.assertEqual(len(meta["sources"]), 7)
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
        self.assertEqual(len(r_rows), 21371)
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
        self.assertEqual(kinds, {1: 17825, 2: 1228, 3: 2318})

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
        self.assertIn("2,318 budget lines", title)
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
