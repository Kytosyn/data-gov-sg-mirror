"""Snapshot diff tests (``diff_snapshots.py``): change history between two snapshots.

Two small synthetic snapshots live under ``tests/fixtures/snapshots/<date>/``
(2026-12-01 → 2027-02-01): handful of catalogue datasets, tiny source CSVs and a
manifest with sha256 + record counts in the shape ``refresh.py`` writes. The last
test diffs the committed ``data/2027-01-01`` snapshot against a temp copy, so the
tool is also proven on the real snapshot shape.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests import helpers

import diff_snapshots  # noqa: E402  (tests.helpers puts the repo root on sys.path)

FIXTURES = os.path.join(helpers.TESTS_DIR, "fixtures", "snapshots")
FROM_DIR = os.path.join(FIXTURES, "2026-12-01")
TO_DIR = os.path.join(FIXTURES, "2027-02-01")
SCRIPT = os.path.join(helpers.ROOT, "diff_snapshots.py")
D = "d_%032x"

_CACHE: dict = {}


def result() -> dict:
    """The fixture diff, computed once per test process."""
    if not _CACHE:
        _CACHE.update(diff_snapshots.diff_snapshots(FROM_DIR, TO_DIR))
    return _CACHE


def run_main(argv, data_dir=None) -> tuple:
    """Call ``diff_snapshots.main`` with stdout and stderr captured."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = diff_snapshots.main(argv, data_dir=data_dir)
    return code, out.getvalue(), err.getvalue()


def run_cli(*args: str, timeout: int = 300) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, SCRIPT, *args], cwd=helpers.ROOT,
                          capture_output=True, text=True, timeout=timeout)


class CatalogueDiffTests(unittest.TestCase):
    def setUp(self):
        self.catalogue = result()["catalogue"]
        self.by_added = {entry["datasetId"]: entry for entry in self.catalogue["added"]}
        self.by_removed = {entry["datasetId"]: entry for entry in self.catalogue["removed"]}
        self.by_changed = {entry["datasetId"]: entry for entry in self.catalogue["changed"]}

    def test_added_datasets_classified(self):
        self.assertEqual(sorted(self.by_added), [D % n for n in (7, 8, 9, 10, 11)])
        for entry in self.catalogue["added"]:
            self.assertEqual(sorted(entry), ["agency", "datasetId", "format", "name"])
        self.assertEqual(self.by_added[D % 7], {
            "datasetId": D % 7, "name": "New Water Levels", "agency": "Agency One", "format": "GEOJSON"})
        self.assertEqual(self.by_added[D % 11]["agency"], "Agency New")
        self.assertEqual(self.by_added[D % 10]["format"], "PDF")

    def test_removed_datasets_classified(self):
        self.assertEqual(sorted(self.by_removed), [D % 4, D % 5])
        self.assertEqual(self.by_removed[D % 4], {
            "datasetId": D % 4, "name": "Deprecated Rainfall Series", "agency": "Agency Three",
            "format": "CSV"})
        self.assertEqual(self.by_removed[D % 5]["name"], "Old MRT Ridership")
        self.assertEqual(self.by_removed[D % 5]["agency"], "Agency One")

    def test_unchanged_datasets_not_reported(self):
        # d_0001 differs only in createdAt, which is not one of the compared fields.
        for dataset_id in (D % 1, D % 2):
            self.assertNotIn(dataset_id, self.by_added)
            self.assertNotIn(dataset_id, self.by_removed)
            self.assertNotIn(dataset_id, self.by_changed)

    def test_changed_fields_are_field_level(self):
        self.assertEqual(sorted(self.by_changed), [D % 3, D % 6])
        changed = self.by_changed[D % 3]
        self.assertEqual(changed["name"], "Chicken Rice Prices")
        self.assertEqual(changed["agency"], "Agency One")
        self.assertEqual(sorted(changed["changes"]), [
            "coverageEnd", "description", "format", "isDeprecated", "lastUpdatedAt"])
        self.assertEqual(changed["changes"]["format"], {"from": "CSV", "to": "XLSX"})
        self.assertEqual(changed["changes"]["isDeprecated"], {"from": False, "to": True})
        self.assertEqual(changed["changes"]["coverageEnd"], {"from": "2026-06-30", "to": "2026-12-31"})
        self.assertEqual(changed["changes"]["lastUpdatedAt"], {
            "from": "2026-09-01T00:00:00+08:00", "to": "2027-01-20T00:00:00+08:00"})
        self.assertEqual(changed["changes"]["description"], {
            "from": "Average price of chicken rice.",
            "to": "Average price of chicken rice, monthly, by stall."})
        # Fields that did not change are absent: name, agency, coverageStart.
        for field in ("name", "managedByAgencyName", "coverageStart"):
            self.assertNotIn(field, changed["changes"])

    def test_changed_agency_only(self):
        changed = self.by_changed[D % 6]
        self.assertEqual(changed["changes"], {
            "managedByAgencyName": {"from": "Agency One", "to": "Agency Two"}})
        self.assertEqual(changed["agency"], "Agency Two")

    def test_counts(self):
        self.assertEqual(self.catalogue["counts"], {"added": 5, "removed": 2, "changed": 2})

    def test_per_agency_breakdown_sorted_count_then_agency(self):
        self.assertEqual(self.catalogue["byAgency"]["added"], [
            {"agency": "Agency One", "count": 2},
            {"agency": "Agency Two", "count": 2},
            {"agency": "Agency New", "count": 1},
        ])
        self.assertEqual(self.catalogue["byAgency"]["removed"], [
            {"agency": "Agency One", "count": 1},
            {"agency": "Agency Three", "count": 1},
        ])


class SourceDiffTests(unittest.TestCase):
    def setUp(self):
        self.sources = result()["sources"]
        self.gebiz = self.sources["gebiz_procurement"]

    def test_multiset_row_diff_counts_duplicates(self):
        self.assertEqual(self.gebiz["status"], "both")
        self.assertEqual(self.gebiz["rows"], {"from": 7, "to": 15})
        self.assertEqual(self.gebiz["addedRows"], 9)
        self.assertEqual(self.gebiz["removedRows"], 1)

        # GB-0005 is duplicated twice in BOTH snapshots: no change.
        # GB-0006 is once in FROM and twice in TO: exactly one added row.
        added_numbers = [row["tender_no"] for row in self.gebiz["added"]]
        self.assertEqual(sorted(added_numbers),
                         ["GB-0006"] + ["GB-%04d" % n for n in range(7, 15)])
        self.assertEqual(added_numbers.count("GB-0006"), 1)
        self.assertNotIn("GB-0005", added_numbers)
        for stable in ("GB-0001", "GB-0002", "GB-0003"):
            self.assertNotIn(stable, added_numbers)

        self.assertEqual([row["tender_no"] for row in self.gebiz["removed"]], ["GB-0004"])
        self.assertEqual(self.gebiz["removed"][0]["tender_description"], "IT support services")

    def test_added_and_removed_rows_are_sorted_tuples(self):
        columns = self.gebiz["columns"]
        self.assertEqual(columns, sorted(columns))
        for side in ("added", "removed"):
            tuples = [tuple(row[column] for column in columns) for row in self.gebiz[side]]
            self.assertEqual(tuples, sorted(tuples), side)
            for row in self.gebiz[side]:
                self.assertEqual(list(row), columns)

    def test_sla_source_row_diff(self):
        sla = self.sources["sla_tender_results"]
        self.assertEqual(sla["status"], "both")
        self.assertEqual(sla["rows"], {"from": 2, "to": 2})
        self.assertEqual((sla["addedRows"], sla["removedRows"]), (1, 1))
        self.assertEqual(sla["added"][0]["property_location"], "3 New Road")
        self.assertEqual(sla["added"][0]["year"], "2026")
        self.assertEqual(sla["removed"][0]["property_location"], "2 Old Road")
        self.assertNotIn("awards", sla)

    def test_top_new_contract_awards_and_total(self):
        awards = self.gebiz["awards"]
        self.assertEqual(awards["unit"], "SGD")
        self.assertEqual(awards["count"], 8)
        self.assertEqual(awards["total"], 104553500)
        self.assertEqual(awards["withoutValue"], 1)
        self.assertEqual(len(awards["top"]), 5)

        self.assertEqual([entry["description"] for entry in awards["top"]], [
            "Road resurfacing works",
            "Hospital medical supplies",  # 12,800,000, earlier award date than GB-0011
            "Network equipment",
            "Cloud hosting platform",
            "Training courses",
        ])
        self.assertEqual([entry["value"] for entry in awards["top"]], [
            75000000, 12800000, 12800000, 3500000, 450000])
        self.assertEqual(awards["top"][0], {
            "description": "Road resurfacing works", "agency": "Agency Two",
            "supplier": "Works Co", "date": "2027-01-12", "value": 75000000})
        for entry in awards["top"]:
            self.assertEqual(sorted(entry), ["agency", "date", "description", "supplier", "value"])

        # The no-award tender (GB-0013) is an added row but not a contract award;
        # the award without an amount (GB-0014) is counted but not ranked.
        added_by_number = {row["tender_no"]: row for row in self.gebiz["added"]}
        self.assertIn("GB-0013", added_by_number)
        self.assertEqual(added_by_number["GB-0013"]["tender_detail_status"], "Awarded to No Suppliers")
        self.assertIn("GB-0014", added_by_number)
        self.assertNotIn("Award without amount", [entry["description"] for entry in awards["top"]])

        # Total agrees with the normalised GeBIZ rules the explorer uses.
        added_records = helpers.build.normalise_gebiz(self.gebiz["added"])
        contracts = [r for r in added_records if r["kind"] == "contract"]
        self.assertEqual(awards["count"], len(contracts))
        self.assertEqual(awards["total"], sum(r["value"] for r in contracts if r["value"] is not None))

    def test_source_in_one_snapshot_is_whole_source_add_or_remove(self):
        removed = self.sources["government_fiscal_position"]
        self.assertEqual(removed["status"], "removed")
        self.assertEqual(removed["rows"], {"from": 2, "to": 0})
        self.assertEqual((removed["addedRows"], removed["removedRows"]), (0, 2))
        self.assertEqual(removed["added"], [])
        self.assertEqual(removed["removed"], [])
        self.assertEqual(removed["file"], "sources/government_fiscal_position.csv")
        self.assertNotIn("awards", removed)

        added = self.sources["government_total_expenditure"]
        self.assertEqual(added["status"], "added")
        self.assertEqual(added["rows"], {"from": 0, "to": 2})
        self.assertEqual((added["addedRows"], added["removedRows"]), (2, 0))
        self.assertEqual(added["added"], [])
        self.assertEqual(added["removed"], [])
        self.assertEqual(added["file"], "sources/government_total_expenditure.csv")

        self.assertEqual(sorted(self.sources),
                         ["gebiz_procurement", "government_fiscal_position",
                          "government_total_expenditure", "sla_tender_results"])

    def test_summary_and_labels(self):
        data = result()
        self.assertEqual((data["from"], data["to"]), ("2026-12-01", "2027-02-01"))
        self.assertEqual(data["summary"], {
            "datasetsAdded": 5,
            "datasetsRemoved": 2,
            "datasetsChanged": 2,
            "newContractAwards": 8,
            "newContractAwardsValue": 104553500,
            "newContractAwardsCurrency": "SGD",
        })


class ReportTests(unittest.TestCase):
    def test_markdown_sections_and_summary_line(self):
        report = diff_snapshots.render_markdown(result())
        self.assertTrue(report.startswith("# Snapshot diff: 2026-12-01 → 2027-02-01\n\n"))
        self.assertIn("\n5 datasets added, 2 removed, 2 changed; "
                      "8 new contract awards worth S$104,553,500\n", report)
        self.assertIn("\n## Catalogue\n", report)
        self.assertIn("\n## Contracts and other sources\n", report)
        self.assertTrue(report.endswith("\n"))
        self.assertFalse(report.endswith("\n\n"))
        self.assertIn("| 1 | Road resurfacing works | Agency Two | Works Co | 2027-01-12 | 75,000,000 |", report)
        self.assertIn("  - `format`: `CSV` → `XLSX`", report)
        self.assertIn("  - `managedByAgencyName`: `Agency One` → `Agency Two`", report)
        self.assertIn("| Agency One | 2 |", report)
        self.assertIn("- Whole source added in 2027-02-01: 2 rows, "
                      "`sources/government_total_expenditure.csv`", report)
        self.assertIn("- Whole source removed in 2027-02-01 (present in 2026-12-01 only): 2 rows, "
                      "`sources/government_fiscal_position.csv`", report)
        self.assertNotIn("2027-02-01T", report)  # no wall-clock timestamps in the report
        self.assertIn("No timestamp is read", report)

    def test_report_is_byte_identical_across_runs(self):
        first = run_cli(FROM_DIR, TO_DIR)
        second = run_cli(FROM_DIR, TO_DIR)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(first.stderr, "")
        self.assertEqual(first.stdout, second.stdout)
        self.assertEqual(first.stdout, diff_snapshots.render_markdown(result()))

    def test_json_output_schema_and_sorted_keys(self):
        tmp = tempfile.mkdtemp(prefix="sg-gov-diff-json-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        path = os.path.join(tmp, "diff.json")
        proc = run_cli(FROM_DIR, TO_DIR, "--json", path)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with open(path, encoding="utf-8") as fh:
            text = fh.read()

        data = json.loads(text)
        # sort_keys=True + fixed indent + trailing newline.
        self.assertEqual(text, json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n")
        self.assertEqual(sorted(data), ["catalogue", "from", "sources", "summary", "to"])
        self.assertEqual(sorted(data["catalogue"]),
                         ["added", "byAgency", "changed", "counts", "removed"])
        self.assertEqual(sorted(data["catalogue"]["byAgency"]), ["added", "removed"])
        self.assertEqual(sorted(data["summary"]), [
            "datasetsAdded", "datasetsChanged", "datasetsRemoved",
            "newContractAwards", "newContractAwardsCurrency", "newContractAwardsValue"])
        gebiz = data["sources"]["gebiz_procurement"]
        self.assertEqual(sorted(gebiz), [
            "added", "addedRows", "awards", "columns", "columnsChanged", "file", "publisher",
            "removed", "removedRows", "rows", "status", "title"])
        self.assertEqual(sorted(gebiz["awards"]), ["count", "top", "total", "unit", "withoutValue"])
        self.assertEqual(sorted(gebiz["rows"]), ["from", "to"])

        # --json must not pollute the markdown on stdout.
        self.assertEqual(proc.stdout, diff_snapshots.render_markdown(result()))

        # Two runs write the same JSON bytes.
        path2 = os.path.join(tmp, "diff2.json")
        self.assertEqual(run_cli(FROM_DIR, TO_DIR, "--json", path2).returncode, 0)
        with open(path2, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), text)


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="sg-gov-diff-cli-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_no_arguments_uses_two_most_recent_snapshots(self):
        data_dir = os.path.join(self.tmp, "data")
        os.makedirs(data_dir)
        # Three dated directories: the newest two must be picked (2026-12-01, 2027-02-01).
        shutil.copytree(FROM_DIR, os.path.join(data_dir, "2026-11-01"))
        shutil.copytree(FROM_DIR, os.path.join(data_dir, "2026-12-01"))
        shutil.copytree(TO_DIR, os.path.join(data_dir, "2027-02-01"))
        os.makedirs(os.path.join(data_dir, "not-a-date"))
        code, out, err = run_main([], data_dir=data_dir)
        self.assertEqual(code, 0, err)
        self.assertTrue(out.startswith("# Snapshot diff: 2026-12-01 → 2027-02-01\n"))
        self.assertEqual(out, diff_snapshots.render_markdown(result()))

    def test_no_arguments_with_fewer_than_two_snapshots_exits_2(self):
        data_dir = os.path.join(self.tmp, "data")
        os.makedirs(data_dir)
        code, out, err = run_main([], data_dir=data_dir)
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("need two dated snapshots", err)
        self.assertIn("found 0", err)

        shutil.copytree(FROM_DIR, os.path.join(data_dir, "2026-12-01"))
        code, out, err = run_main([], data_dir=data_dir)
        self.assertEqual(code, 2)
        self.assertIn("found 1: 2026-12-01", err)

    def test_fewer_than_two_snapshots_in_the_repo_exits_2(self):
        # The committed archive carries one snapshot (2027-01-01), so the default
        # invocation is expected to fail with a clear message and status 2.
        proc = run_cli()
        self.assertEqual(proc.returncode, 2, proc.stdout)
        self.assertEqual(proc.stdout, "")
        self.assertIn("need two dated snapshots", proc.stderr)

    def test_missing_snapshot_path_exits_2(self):
        code, out, err = run_main([os.path.join(self.tmp, "nope"), TO_DIR])
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("snapshot not found", err)

        code, out, err = run_main(["2026-01-01", TO_DIR], data_dir=os.path.join(self.tmp, "data"))
        self.assertEqual(code, 2)
        self.assertIn("snapshot not found", err)

        proc = run_cli("2026-01-01", "2027-02-01")
        self.assertEqual(proc.returncode, 2, proc.stdout)
        self.assertEqual(proc.stdout, "")
        self.assertIn("snapshot not found", proc.stderr)

    def test_directory_without_catalogue_exits_2(self):
        empty = os.path.join(self.tmp, "not-a-snapshot")
        os.makedirs(empty)
        code, out, err = run_main([empty, TO_DIR])
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("no catalogue.json", err)
        proc = run_cli(empty, TO_DIR)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("no catalogue.json", proc.stderr)

    def test_wrong_number_of_arguments_exits_2(self):
        code, out, err = run_main([FROM_DIR])
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("exactly two", err)
        code, out, err = run_main([FROM_DIR, TO_DIR, FROM_DIR])
        self.assertEqual(code, 2)
        self.assertIn("exactly two", err)

    def test_missing_manifest_source_file_exits_2(self):
        broken = os.path.join(self.tmp, "2027-02-01")
        shutil.copytree(TO_DIR, broken)
        os.remove(os.path.join(broken, "sources", "gebiz_procurement.csv"))
        code, out, err = run_main([FROM_DIR, broken])
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("sources/gebiz_procurement.csv", err)
        self.assertIn("file is missing", err)

    def test_help_works_offline(self):
        proc = run_cli("--help")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("usage:", proc.stdout.lower())
        self.assertIn("--json", proc.stdout)


class DocsTests(unittest.TestCase):
    """The docs flip from backlog to shipped, and stay wired to the script."""

    @classmethod
    def setUpClass(cls):
        cls.readme = helpers.read_text(os.path.join(helpers.ROOT, "README.md"))
        cls.architecture = helpers.read_text(os.path.join(helpers.ROOT, "docs", "ARCHITECTURE.md"))
        cls.roadmap = helpers.read_text(os.path.join(helpers.ROOT, "docs", "ROADMAP.md"))
        cls.flat_readme = " ".join(cls.readme.split())
        cls.flat_arch = " ".join(cls.architecture.split())

    def test_readme_feature_row_is_shipped_with_usage(self):
        self.assertRegex(
            self.readme,
            r"\| Change history / snapshot diff \| — \| ✅ [^\n|]*`python3 diff_snapshots\.py <FROM> <TO>`")
        self.assertNotIn("Change history / snapshot diff | — | ❌", self.readme)

    def test_readme_documents_change_history_how_to(self):
        self.assertIn("\n### Change history\n", self.readme)
        self.assertIn("python3 diff_snapshots.py 2026-12-01 2027-01-01", self.readme)
        self.assertIn("python3 diff_snapshots.py FROM TO --json diff.json", self.readme)
        for phrase in ("## Catalogue", "## Contracts and other sources",
                       "datasets added, 2 removed, 2 changed; 8 new contract awards worth S$104,553,500",
                       "top 5 new awards by value", "multiset", "sorted keys", "Exit status **2**"):
            self.assertIn(phrase, self.flat_readme, phrase)

    def test_architecture_section_10_drops_the_backlog_wording(self):
        known_limits = self.architecture.split("## 10. Known limits", 1)[1]
        self.assertIn("diff_snapshots.py", known_limits)
        self.assertNotIn("No snapshot diff", known_limits)
        self.assertNotIn("by hand", known_limits)
        self.assertNotIn("backlog", known_limits.lower())
        self.assertIn("python3 diff_snapshots.py FROM TO", self.flat_arch)
        self.assertIn("build.read_csv_rows", self.flat_arch)

    def test_roadmap_backlog_drops_the_diff_backlog_wording(self):
        backlog = self.roadmap.split("### Backlog", 1)[1]
        self.assertIn("diff_snapshots.py", backlog)
        self.assertNotIn("diff between snapshots = change", backlog)
        self.assertNotIn("the README claims today", backlog)

    def test_script_is_offline_stdlib_only(self):
        source = helpers.read_text(SCRIPT)
        imports = sorted(set(line.split()[1].split(".")[0]
                             for line in source.splitlines()
                             if line.startswith(("import ", "from ")) and " import " not in line))
        self.assertEqual(imports, ["argparse", "build", "collections", "json", "os", "re", "sys"])
        self.assertNotIn("urllib", source)
        self.assertNotIn("subprocess", source)
        self.assertNotIn("datetime", source)  # no wall-clock read


class RealSnapshotTests(unittest.TestCase):
    """Diff the committed 2027-01-01 snapshot against an edited temp copy."""

    def test_diff_real_snapshot_with_one_edit_and_one_appended_award(self):
        tmp = tempfile.mkdtemp(prefix="sg-gov-diff-real-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        copy = os.path.join(tmp, helpers.SNAPSHOT_NAME)
        shutil.copytree(helpers.SNAPSHOT_DIR, copy)

        catalogue_path = os.path.join(copy, "catalogue.json")
        with open(catalogue_path, encoding="utf-8") as fh:
            catalogue = json.load(fh)
        target = catalogue[100]
        target["name"] = target["name"] + " (edited)"
        target["description"] = "Edited description for the snapshot diff test."
        with open(catalogue_path, "w", encoding="utf-8") as fh:
            json.dump(catalogue, fh, ensure_ascii=False, separators=(",", ":"))

        gebiz_path = os.path.join(copy, "sources", "gebiz_procurement.csv")
        with open(gebiz_path, "a", encoding="utf-8", newline="") as fh:
            fh.write('ZZTEST0001,"TEST APPENDED AWARD",Test Agency,2/1/2027,'
                     'Awarded to Suppliers,Test Supplier,1234567\n')

        json_path = os.path.join(tmp, "diff.json")
        proc = run_cli("data/%s" % helpers.SNAPSHOT_NAME, copy, "--json", json_path)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with open(json_path, encoding="utf-8") as fh:
            data = json.load(fh)

        self.assertEqual(data["from"], helpers.SNAPSHOT_NAME)
        self.assertEqual(data["to"], helpers.SNAPSHOT_NAME)
        self.assertEqual(data["summary"], {
            "datasetsAdded": 0,
            "datasetsRemoved": 0,
            "datasetsChanged": 1,
            "newContractAwards": 1,
            "newContractAwardsValue": 1234567,
            "newContractAwardsCurrency": "SGD",
        })
        self.assertEqual(data["catalogue"]["counts"], {"added": 0, "removed": 0, "changed": 1})
        (changed,) = data["catalogue"]["changed"]
        self.assertEqual(changed["datasetId"], target["datasetId"])
        self.assertEqual(sorted(changed["changes"]), ["description", "name"])
        self.assertEqual(changed["changes"]["name"]["to"], target["name"])

        gebiz = data["sources"]["gebiz_procurement"]
        self.assertEqual(gebiz["status"], "both")
        self.assertEqual(gebiz["rows"], {"from": 18464, "to": 18465})
        self.assertEqual((gebiz["addedRows"], gebiz["removedRows"]), (1, 0))
        self.assertEqual(gebiz["added"][0]["tender_no"], "ZZTEST0001")
        awards = gebiz["awards"]
        self.assertEqual((awards["count"], awards["total"]), (1, 1234567))
        self.assertEqual(awards["top"], [{
            "description": "TEST APPENDED AWARD", "agency": "Test Agency",
            "supplier": "Test Supplier", "date": "2027-01-02", "value": 1234567}])

        for key in ("sla_tender_results", "government_total_expenditure",
                    "government_fiscal_position"):
            info = data["sources"][key]
            self.assertEqual(info["status"], "both", key)
            self.assertEqual(info["rows"]["from"], info["rows"]["to"], key)
            self.assertEqual((info["addedRows"], info["removedRows"]), (0, 0), key)

        self.assertIn("0 datasets added, 0 removed, 1 changed; "
                      "1 new contract awards worth S$1,234,567", proc.stdout)
        self.assertIn("## Catalogue", proc.stdout)
        self.assertIn("## Contracts and other sources", proc.stdout)


if __name__ == "__main__":
    unittest.main()
