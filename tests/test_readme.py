"""README and roadmap consistency tests: every number quoted in README.md must
match the committed snapshot."""
from __future__ import annotations

import collections
import os
import re
import unittest

from tests import helpers
from tests.helpers import build, sources


def n(text: str) -> int:
    return int(text.replace(",", ""))


def share_matches(count: int, total: int, quoted: str) -> bool:
    decimals = len(quoted.split(".")[1]) if "." in quoted else 0
    return round(count / total * 100, decimals) == float(quoted)


class ReadmeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = helpers.read_text(os.path.join(helpers.ROOT, "README.md"))
        cls.prose = re.sub(r"\s+", " ", cls.raw)
        cls.snap = helpers.snapshot()
        cls.cat = cls.snap["catalogue"]
        cls.records = cls.snap["records"]

    def find(self, pattern: str, text: str | None = None):
        match = re.search(pattern, self.prose if text is None else text)
        self.assertIsNotNone(match, "README pattern not found: %s" % pattern)
        return match.groups() if match.groups() else match.group(0)

    # -- headline figures ---------------------------------------------------

    def test_header_line(self):
        datasets, contracts, tenders, budget, date = self.find(
            r"\*\*([\d,]+) datasets · ([\d,]+) contract awards · ([\d,]+) tenders · "
            r"([\d,]+) budget lines · snapshot (\d{4}-\d{2}-\d{2})\*\*")
        kinds = collections.Counter(r["kind"] for r in self.records)
        self.assertEqual(n(datasets), len(self.cat))
        self.assertEqual(n(contracts), kinds["contract"])
        self.assertEqual(n(tenders), kinds["tender"])
        self.assertEqual(n(budget), kinds["budget"])
        self.assertEqual(date, helpers.SNAPSHOT_NAME)

    def test_total_records(self):
        (quoted,) = self.find(r"One file, ([\d,]+) records\.")
        self.assertEqual(n(quoted), len(self.cat) + len(self.records))
        (quoted2,) = self.find(r"✅ ([\d,]+) rows")
        self.assertEqual(n(quoted2), len(self.records))

    def test_collection_table(self):
        (datasets, agency_count) = self.find(
            r"\| Datasets \| ([\d,]+) \| catalogue listing API \| (\d+) agencies \|", self.raw)
        self.assertEqual(n(datasets), len(self.cat))
        dataset_agencies = {(r.get("managedByAgencyName") or "").strip() for r in self.cat}
        self.assertEqual(int(agency_count), len(dataset_agencies))

        (contracts,) = self.find(r"\| Contract awards \| ([\d,]+) \|", self.raw)
        self.assertEqual(n(contracts), 17825)

        tenders, no_award, sla = self.find(
            r"\| Tenders \| ([\d,]+) \| GeBIZ no-award rows \((\d+)\) \+ "
            r"\[[^\]]+\]\([^)]+\) \((\d+)\) \|", self.raw)
        self.assertEqual(n(tenders), 1228)
        self.assertEqual(int(no_award) + int(sla), 1228)
        self.assertEqual(int(no_award), 639)
        self.assertEqual(int(sla), 589)

        budget, exp, fis = self.find(
            r"\| Budget lines \| ([\d,]+) \| \[[^\]]+\]\([^)]+\) \(([\d,]+)\) \+ "
            r"\[[^\]]+\]\([^)]+\) \(([\d,]+)\) \|", self.raw)
        self.assertEqual(n(budget), 1560)
        self.assertEqual(n(exp), 1200)
        self.assertEqual(n(fis), 360)

    def test_filter_counts(self):
        agencies, categories = self.find(r"agency \((\d+) distinct\), category \((\d+) distinct\)")
        payload = self.snap["payload"]
        self.assertEqual(int(agencies), len(payload["AG"]))
        self.assertEqual(int(categories), len(payload["CAT"]))
        self.assertEqual(int(agencies), 150)
        self.assertEqual(int(categories), 22)

    # -- data quality -------------------------------------------------------

    def test_duplicate_names(self):
        (dups, rows) = self.find(r"\*\*(\d+) duplicate dataset names\*\* \((\d+) rows\)")
        names = collections.Counter(r["name"] for r in self.cat)
        dup_names = {k: v for k, v in names.items() if v > 1}
        self.assertEqual(int(dups), len(dup_names))
        self.assertEqual(int(rows), sum(dup_names.values()))
        (detected,) = self.find(r"Duplicate detection \| — \| ✅ (\d+) names found")
        self.assertEqual(int(detected), len(dup_names))

    def test_metadata_gaps(self):
        start_pct, start_n = self.find(r"\*\*([\d.]+)%\*\* missing `coverageStart` \(([\d,]+)\)")
        end_pct, end_n = self.find(r"\*\*([\d.]+)%\*\* missing `coverageEnd` \(([\d,]+)\)")
        both_pct, both_n = self.find(r"\*\*([\d.]+)%\*\* missing both — no temporal coverage at all \(([\d,]+)\)")
        (empty_desc,) = self.find(r"\*\*(\d+)\*\* records with an empty description")
        (deprecated,) = self.find(r"\*\*(\d+)\*\* records flagged `isDeprecated: true`")
        total = len(self.cat)
        miss_start = sum(1 for r in self.cat if not r.get("coverageStart"))
        miss_end = sum(1 for r in self.cat if not r.get("coverageEnd"))
        miss_both = sum(1 for r in self.cat if not r.get("coverageStart") and not r.get("coverageEnd"))
        self.assertEqual(n(start_n), miss_start)
        self.assertEqual(n(end_n), miss_end)
        self.assertEqual(n(both_n), miss_both)
        self.assertTrue(share_matches(miss_start, total, start_pct), start_pct)
        self.assertTrue(share_matches(miss_end, total, end_pct), end_pct)
        self.assertTrue(share_matches(miss_both, total, both_pct), both_pct)
        self.assertEqual(n(empty_desc), sum(1 for r in self.cat if not (r.get("description") or "").strip()))
        self.assertEqual(n(deprecated), sum(1 for r in self.cat if r["isDeprecated"]))

    def test_age_table(self):
        ds = self.snap["datasets"]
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
        rows = [
            ("<=30", r"\| ≤ 30 days \| ([\d,]+) \| ([\d.]+)% \|"),
            ("31-90", r"\| 31–90 days \| ([\d,]+) \| ([\d.]+)% \|"),
            ("91-365", r"\| 91–365 days \| ([\d,]+) \| ([\d.]+)% \|"),
            ("1-2y", r"\| 1–2 years \| ([\d,]+) \| ([\d.]+)% \|"),
            (">2y", r"\| \*\*> 2 years\*\* \| \*\*([\d,]+)\*\* \| \*\*([\d.]+)%\*\* \|"),
        ]
        for bucket, pattern in rows:
            count, pct = self.find(pattern, self.raw)
            self.assertEqual(n(count), buckets[bucket], bucket)
            self.assertTrue(share_matches(buckets[bucket], len(ds), pct), (bucket, pct))
        (oldest, newest) = self.find(
            r"Oldest dataset: updated (\d{4}-\d{2}-\d{2})\. Newest: updated on the snapshot day, (\d{4}-\d{2}-\d{2})\.")
        updated = [d["updated"] for d in ds if d["updated"]]
        self.assertEqual(oldest, min(updated)[:10])
        self.assertEqual(newest, max(updated)[:10])

    def test_formats_table(self):
        matches = re.findall(r"\| (CSV|GEOJSON|XLSX|API|PDF) \| ([\d,]+) \| ([\d.]+)% \|", self.raw)
        self.assertEqual(len(matches), 5)
        counts = collections.Counter(r["format"] for r in self.cat)
        for fmt, count, pct in matches:
            self.assertEqual(n(count), counts[fmt], fmt)
            self.assertTrue(share_matches(counts[fmt], len(self.cat), pct), (fmt, pct))

    def test_agency_concentration(self):
        count, pct = self.find(r"publishes \*\*([\d,]+) datasets — ([\d.]+)% of the catalogue\*\*")
        counts = collections.Counter((r.get("managedByAgencyName") or "").strip() for r in self.cat)
        top_name, top_count = counts.most_common(1)[0]
        self.assertEqual(top_name, "Singapore Department of Statistics")
        self.assertEqual(n(count), top_count)
        self.assertTrue(share_matches(top_count, len(self.cat), pct), pct)

        table = re.search(r"\| Agency \| Datasets \|\n\|---\|---\|\n((?:\|[^\n]+\|\n)+)", self.raw)
        self.assertIsNotNone(table)
        rows = re.findall(r"\| ([^|]+?) \| ([\d,]+) \|", table.group(1))
        self.assertEqual(len(rows), 10)
        expected = counts.most_common(10)
        for (name, quoted), (exp_name, exp_count) in zip(rows, expected):
            self.assertEqual(name.strip(), exp_name)
            self.assertEqual(n(quoted), exp_count)

    # -- contracts, tenders, budgets ---------------------------------------

    def test_contract_figures(self):
        (n_lines, bn, median, ge1m, ge10m, suppliers) = self.find(
            r"\*\*([\d,]+) award lines\*\* .*? total \*\*S\$([\d.]+) bn\*\*; median award S\$([\d,]+); "
            r"\*\*([\d,]+)\*\* awards of S\$1 M or more, \*\*([\d,]+)\*\* of S\$10 M or more; "
            r"\*\*([\d,]+)\*\* distinct suppliers\.")
        contracts = [r for r in self.records if r["kind"] == "contract"]
        values = sorted(r["value"] for r in contracts)
        self.assertEqual(n(n_lines), len(contracts))
        self.assertEqual(float(bn), round(sum(values) / 1e9, 1))
        mid = len(values) // 2
        median_value = values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2
        self.assertEqual(n(median), median_value)
        self.assertEqual(n(ge1m), sum(1 for v in values if v >= 1_000_000))
        self.assertEqual(n(ge10m), sum(1 for v in values if v >= 10_000_000))
        self.assertEqual(n(suppliers), len({r["party"] for r in contracts}))

    def test_top_agencies_by_awarded_value(self):
        (name1, v1, name2, v2, name3, v3) = self.find(
            r"Top agencies by awarded value: ([^,]+?) S\$([\d.]+) bn, ([^,]+?) S\$([\d.]+) bn, "
            r"([^,]+?) S\$([\d.]+) bn\.")
        by_agency = collections.defaultdict(float)
        for r in self.records:
            if r["kind"] == "contract":
                by_agency[r["agency"]] += r["value"]
        top = sorted(by_agency.items(), key=lambda kv: kv[1], reverse=True)[:3]
        for (quoted_name, quoted_value), (data_name, data_value) in zip(
                [(name1, v1), (name2, v2), (name3, v3)], top):
            self.assertEqual(round(data_value / 1e9, 1), float(quoted_value))
            normalised = quoted_name.strip().replace("&", "and").lower()
            self.assertTrue(data_name.lower().startswith(normalised), (quoted_name, data_name))

    def test_tenders_and_budget_bullets(self):
        (no_award,) = self.find(r"\*\*(\d+)\*\* GeBIZ tenders closed with no award")
        self.assertEqual(int(no_award), sum(
            1 for r in self.records if r["kind"] == "tender" and r["category"] != build.SLA_CATEGORY))

        sla, sla_first, sla_last, numeric = self.find(
            r"\*\*(\d+)\*\* SLA state-property tender results \((\d{4}) → (\d{4})\); "
            r"(\d+) carry a numeric \*\*monthly\*\* rent")
        sla_rows = [r for r in self.records if r["category"] == build.SLA_CATEGORY]
        self.assertEqual(int(sla), len(sla_rows))
        self.assertEqual(int(numeric), sum(1 for r in sla_rows if r["value"] is not None))
        dates = sorted(r["date"] for r in sla_rows)
        self.assertEqual(int(sla_first), int(dates[0][:4]))
        self.assertEqual(int(sla_last), int(dates[-1][:4]))

        (budget, start_year, end_year) = self.find(
            r"\*\*([\d,]+) budget lines\*\*: Government Total Expenditure (\d{4})–(\d{4})")
        self.assertEqual(n(budget), sum(1 for r in self.records if r["kind"] == "budget"))
        self.assertEqual((int(start_year), int(end_year)), (1997, 2026))

        budget_years = sorted(int(r["date"][:4]) for r in self.records if r["kind"] == "budget")
        self.assertEqual((budget_years[0], budget_years[-1]), (1997, 2026))
        self.assertIn("Government Fiscal Position 1997–2026", self.prose)

    def test_category_counts(self):
        (line,) = self.find(
            r"keyword classifier \(documented in `build.py::CATEGORY_RULES`\): (.*?); SLA tenders are")
        cats = collections.Counter(r["category"] for r in self.records)
        gebiz_total = 18464
        parsed = {}
        for item in line.split(", "):
            match = re.match(r"^(.*?) ([\d,]+)(?: \(([\d.]+)%\))?$", item.strip())
            self.assertIsNotNone(match, item)
            parsed[match.group(1)] = (n(match.group(2)), match.group(3))
        expected_names = [name for name, _ in build.CATEGORY_RULES] + [build.OTHER_CATEGORY]
        self.assertEqual(set(parsed), set(expected_names))
        for name, (count, pct) in parsed.items():
            self.assertEqual(cats[name], count, name)
            if pct is not None:
                self.assertTrue(share_matches(count, gebiz_total, pct), (name, pct))
        self.assertEqual(parsed["Others"][1], "31.4")
        self.assertIn("SLA tenders are categorised `State property`", self.prose)

    # -- docs / commands ----------------------------------------------------

    def test_build_notes(self):
        (pages,) = self.find(r"(\d+) listing pages take")
        self.assertEqual(int(pages), self.snap["manifest"]["catalogue"]["pages"])
        size = os.path.getsize(helpers.INDEX_PATH)
        (quoted_mb,) = self.find(r"`index\.html` — the explorer \(([\d.]+) MB")
        self.assertAlmostEqual(float(quoted_mb), size / 1e6, delta=0.05)
        self.assertIn("snapshot: `catalogue.json` (5,628 records)", self.raw.replace("`data/2027-01-01/` — the committed ", ""))
        self.assertIn("python3 build.py --check", self.raw)
        self.assertIn("python3 refresh.py --date 2027-01-01", self.raw)

    def test_test_command_is_documented(self):
        self.assertIn("python3 -m unittest discover -s tests -t .", self.raw)
        self.assertIn("tests/", self.raw)

    def test_files_section_lists_every_source_file(self):
        for src in sources.SOURCES:
            self.assertIn(src["file"], self.raw, src["file"])

    # -- data coverage ------------------------------------------------------

    def test_data_coverage_table(self):
        cov = self.snap["payload"]["META"]["coverage"]

        def span(text):
            return tuple(part.strip() for part in text.split("→"))

        contract_span, contract_rows = self.find(
            r"\| Contract awards \(GeBIZ\) \| ([^|]+?) \| ([\d,]+) \|", self.raw)
        self.assertEqual(span(contract_span), (cov["contract"]["min"], cov["contract"]["max"]))
        self.assertEqual(n(contract_rows), cov["contract"]["rows"])
        self.assertEqual(span(contract_span), ("2021-04-01", "2026-03-31"))
        self.assertEqual(n(contract_rows), 17825)

        gebiz_span, gebiz_rows = self.find(
            r"\| Tenders — GeBIZ no-award \| ([^|]+?) \| ([\d,]+) \|", self.raw)
        self.assertEqual(span(gebiz_span), (cov["tender"]["sources"]["gebiz"]["min"],
                                            cov["tender"]["sources"]["gebiz"]["max"]))
        self.assertEqual(n(gebiz_rows), cov["tender"]["sources"]["gebiz"]["rows"])
        self.assertEqual(span(gebiz_span), ("2021-04-06", "2026-03-18"))

        sla_span, sla_rows = self.find(
            r"\| Tenders — SLA \| ([^|]+?) \| ([\d,]+) \|", self.raw)
        self.assertEqual(span(sla_span), (cov["tender"]["sources"]["sla"]["min"],
                                          cov["tender"]["sources"]["sla"]["max"]))
        self.assertEqual(n(sla_rows), cov["tender"]["sources"]["sla"]["rows"])
        self.assertEqual(span(sla_span), ("2004-05-18", "2025-12-18"))
        self.assertEqual(n(sla_rows), 589)

        exp_span, exp_rows = self.find(
            r"\| Budget — expenditure \| ([^|]+?) \| ([\d,]+) \|", self.raw)
        expenditure = build.normalise_expenditure(
            build._read_csv(helpers.SNAPSHOT_DIR, "government_total_expenditure"))
        exp_dates = sorted(r["date"] for r in expenditure)
        self.assertEqual(span(exp_span), (exp_dates[0], exp_dates[-1]))
        self.assertEqual(n(exp_rows), len(expenditure))
        self.assertEqual(span(exp_span), ("1997-04-01", "2026-04-01"))

        fis_span, fis_rows = self.find(
            r"\| Budget — fiscal \| ([^|]+?) \| ([\d,]+) \|", self.raw)
        fiscal = build.normalise_fiscal(
            build._read_csv(helpers.SNAPSHOT_DIR, "government_fiscal_position"))
        fis_dates = sorted(r["date"] for r in fiscal)
        self.assertEqual(span(fis_span), (fis_dates[0], fis_dates[-1]))
        self.assertEqual(n(fis_rows), len(fiscal))
        self.assertEqual(span(fis_span), ("1997-01-01", "2026-01-01"))

        # the combined META.coverage budget span covers both sub-sources
        self.assertEqual((cov["budget"]["min"], cov["budget"]["max"], cov["budget"]["rows"]),
                         ("1997-01-01", "2026-04-01", 1560))

        ds_min, ds_max, ds_rows = self.find(
            r"\| Datasets \| `lastUpdatedAt` ([\d-]{10}) → ([\d-]{10}) \| ([\d,]+) \|", self.raw)
        self.assertEqual((ds_min, ds_max, n(ds_rows)),
                         (cov["datasets"]["minUpdated"], cov["datasets"]["maxUpdated"],
                          cov["datasets"]["rows"]))
        self.assertEqual((ds_min, ds_max, n(ds_rows)), ("2011-03-18", "2027-01-01", 5628))

    def test_data_coverage_lag_clause_and_gebiz_metadata(self):
        cov = self.snap["payload"]["META"]["coverage"]
        newest, days, snapshot = self.find(
            r"The newest contract award \((\d{4}-\d{2}-\d{2})\) is \*\*(\d+) days before "
            r"the (\d{4}-\d{2}-\d{2}) snapshot\*\*")
        self.assertEqual(newest, cov["contract"]["max"])
        self.assertEqual(snapshot, helpers.SNAPSHOT_NAME)
        self.assertEqual(int(days), 276)
        self.assertIn("`coverageEnd` 2026-03-31", self.prose)
        self.assertIn("`coverageStart` 2021-04-01", self.prose)
        self.assertIn("source lag, not an archive defect", self.prose)
        self.assertIn("META.coverage", self.prose)

    def test_roadmap_stage_two_outcome_recorded(self):
        roadmap = helpers.read_text(os.path.join(helpers.ROOT, "docs", "ROADMAP.md"))
        self.assertIn("Stage 2 (Tests)", roadmap)
        self.assertIn("t_e405a87d", roadmap)


if __name__ == "__main__":
    unittest.main()
