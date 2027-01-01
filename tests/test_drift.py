"""Drift pre-flight tests: ``refresh.py --check-drift`` against the recorded fixtures.

Offline: ``refresh._get_json`` is replaced with a stub that serves catalogue
listing page 1 (the recorded ``catalogue_page_1.json`` fixture, optionally with
edited counts) and records every URL asked for. The snapshot is a temp copy of
the committed ``data/`` tree and ``index.html``, so the repository files are
never touched and their hashes and mtimes can be compared before and after.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import tempfile
import unittest
from unittest import mock

from tests import helpers
from tests.helpers import build, refresh, sources

PAGE1_URL = sources.CATALOGUE_PAGE_URL.format(page=1)
PAGE2_URL = sources.CATALOGUE_PAGE_URL.format(page=2)


def page1_payload(pages: int, total: int) -> dict:
    """The recorded catalogue listing page 1 with its reported counts set."""
    payload = helpers.read_fixture_json("catalogue_page_1.json")
    payload["data"]["pages"] = pages
    payload["data"]["totalRowCount"] = total
    return payload


class StubJson:
    """In-memory stand-in for refresh._get_json that records every URL."""

    def __init__(self, payload=None, error=None):
        self.payload = payload
        self.error = error
        self.calls = []

    def __call__(self, url, *args, **kwargs):
        self.calls.append(url)
        if self.error is not None:
            raise self.error
        return self.payload


def tree_state(path: str) -> dict:
    """{relative path: (sha256, mtime_ns, size)} for a file or a directory tree."""
    if os.path.isfile(path):
        st = os.stat(path)
        return {".": (helpers.sha256(helpers.read_bytes(path)), st.st_mtime_ns, st.st_size)}
    state = {}
    for base, _dirs, files in os.walk(path):
        for name in files:
            full = os.path.join(base, name)
            st = os.stat(full)
            state[os.path.relpath(full, path)] = (
                helpers.sha256(helpers.read_bytes(full)), st.st_mtime_ns, st.st_size)
    return state


class DriftCheckTests(unittest.TestCase):
    """Exit codes, output and side effects of ``--check-drift``."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="sg-gov-drift-")
        cls.data_dir = os.path.join(cls.tmp, "data")
        cls.index_path = os.path.join(cls.tmp, "index.html")
        shutil.copytree(os.path.join(helpers.ROOT, "data"), cls.data_dir)
        shutil.copyfile(helpers.INDEX_PATH, cls.index_path)
        cls.manifest = json.loads(helpers.read_text(
            os.path.join(cls.data_dir, helpers.SNAPSHOT_NAME, "manifest.json")))
        cls.pages = cls.manifest["catalogue"]["pages"]
        cls.records = cls.manifest["catalogue"]["records"]
        cls.date = cls.manifest["snapshot"]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        for patcher in (
            mock.patch.object(refresh, "DATA_DIR", self.data_dir),
            mock.patch.object(build, "OUTPUT_PATH", self.index_path),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_drift(self, stub, extra_args=()):
        out = io.StringIO()
        with mock.patch.object(refresh, "_get_json", stub), \
                contextlib.redirect_stdout(out):
            rc = refresh.main(["--check-drift", *extra_args])
        return rc, out.getvalue()

    # -- exit codes ---------------------------------------------------------

    def test_equal_counts_exit_0_one_line_no_drift(self):
        stub = StubJson(page1_payload(self.pages, self.records))
        rc, out = self.run_drift(stub)
        self.assertEqual(rc, 0)
        self.assertEqual(stub.calls, [PAGE1_URL])
        lines = out.strip().splitlines()
        self.assertEqual(len(lines), 1, out)
        self.assertEqual(
            lines[0],
            f"drift: upstream {self.pages:,} pages / {self.records:,} datasets; "
            f"snapshot {self.date} has {self.pages:,} / {self.records:,} — no drift")

    def test_different_pages_exit_1_prints_both_sides_and_delta(self):
        stub = StubJson(page1_payload(self.pages + 2, self.records))
        rc, out = self.run_drift(stub)
        self.assertEqual(rc, 1)
        self.assertEqual(stub.calls, [PAGE1_URL])
        lines = out.strip().splitlines()
        self.assertEqual(len(lines), 1, out)
        self.assertIn(f"upstream {self.pages + 2:,} pages / {self.records:,} datasets", lines[0])
        self.assertIn(f"snapshot {self.date} has {self.pages:,} / {self.records:,}", lines[0])
        self.assertIn("DRIFT: pages +2, datasets +0", lines[0])
        self.assertNotIn("no drift", lines[0])

    def test_same_pages_different_total_exit_1(self):
        stub = StubJson(page1_payload(self.pages, self.records - 3))
        rc, out = self.run_drift(stub)
        self.assertEqual(rc, 1)
        self.assertEqual(stub.calls, [PAGE1_URL])
        self.assertIn("DRIFT: pages +0, datasets -3", out)

    def test_fetch_exception_exit_2(self):
        stub = StubJson(error=OSError("connection reset"))
        rc, out = self.run_drift(stub)
        self.assertEqual(rc, 2)
        self.assertEqual(stub.calls, [PAGE1_URL])
        self.assertEqual(len(out.strip().splitlines()), 1, out)
        self.assertIn("drift: error:", out)
        self.assertIn("connection reset", out)
        self.assertNotIn("Traceback", out)

    def test_real_get_json_failure_becomes_exit_2_without_traceback(self):
        calls, sleeps = [], []

        def failing_request(url, timeout=60):
            calls.append(url)
            raise OSError("upstream 503")

        out = io.StringIO()
        with mock.patch.object(refresh, "_request", failing_request), \
                mock.patch.object(refresh.time, "sleep", sleeps.append), \
                contextlib.redirect_stdout(out):
            rc = refresh.main(["--check-drift"])
        self.assertEqual(rc, 2)
        # Every retry asks for page 1 only: no page 2, no CSV download.
        self.assertEqual(calls, [PAGE1_URL] * 4)
        self.assertNotIn("Traceback", out.getvalue())
        self.assertIn("drift: error:", out.getvalue())

    def test_listing_without_counts_exit_2(self):
        payload = helpers.read_fixture_json("catalogue_page_1.json")
        payload["data"].pop("totalRowCount")
        stub = StubJson(payload)
        rc, out = self.run_drift(stub)
        self.assertEqual(rc, 2)
        self.assertEqual(stub.calls, [PAGE1_URL])
        self.assertIn("drift: error:", out)
        self.assertNotIn("Traceback", out)

    def test_missing_snapshot_exit_2_without_fetch(self):
        empty = tempfile.mkdtemp(prefix="sg-gov-nodata-")
        self.addCleanup(shutil.rmtree, empty, ignore_errors=True)
        stub = StubJson(page1_payload(self.pages, self.records))
        with mock.patch.object(refresh, "DATA_DIR", os.path.join(empty, "data")):
            rc, out = self.run_drift(stub)
        self.assertEqual(rc, 2)
        self.assertEqual(stub.calls, [], "a missing snapshot must not spend the request")
        self.assertIn("drift: error:", out)
        self.assertNotIn("Traceback", out)

    def test_missing_manifest_exit_2_without_fetch(self):
        snap = tempfile.mkdtemp(prefix="sg-gov-nomanifest-")
        self.addCleanup(shutil.rmtree, snap, ignore_errors=True)
        data_dir = os.path.join(snap, "data")
        helpers.make_fixture_snapshot(os.path.join(data_dir, "2027-01-05"))
        os.unlink(os.path.join(data_dir, "2027-01-05", "manifest.json"))
        stub = StubJson(page1_payload(self.pages, self.records))
        with mock.patch.object(refresh, "DATA_DIR", data_dir):
            rc, out = self.run_drift(stub)
        self.assertEqual(rc, 2)
        self.assertEqual(stub.calls, [])
        self.assertIn("manifest not found", out)
        self.assertNotIn("Traceback", out)

    # -- machine-readable output -------------------------------------------

    def test_json_output_no_drift(self):
        stub = StubJson(page1_payload(self.pages, self.records))
        rc, out = self.run_drift(stub, ["--json"])
        self.assertEqual(rc, 0)
        report = json.loads(out)
        self.assertTrue(report["ok"])
        self.assertFalse(report["drift"])
        self.assertEqual(report["exitCode"], 0)
        self.assertEqual(report["upstream"], {"pages": self.pages, "records": self.records})
        self.assertEqual(report["snapshot"],
                         {"date": self.date, "pages": self.pages, "records": self.records})
        self.assertEqual(report["delta"], {"pages": 0, "records": 0})
        self.assertIsNone(report["error"])

    def test_json_output_drift(self):
        stub = StubJson(page1_payload(self.pages + 1, self.records + 10))
        rc, out = self.run_drift(stub, ["--json"])
        self.assertEqual(rc, 1)
        report = json.loads(out)
        self.assertTrue(report["ok"])
        self.assertTrue(report["drift"])
        self.assertEqual(report["exitCode"], 1)
        self.assertEqual(report["upstream"], {"pages": self.pages + 1, "records": self.records + 10})
        self.assertEqual(report["delta"], {"pages": 1, "records": 10})

    def test_json_output_error(self):
        stub = StubJson(error=OSError("timed out"))
        rc, out = self.run_drift(stub, ["--json"])
        self.assertEqual(rc, 2)
        report = json.loads(out)
        self.assertFalse(report["ok"])
        self.assertEqual(report["exitCode"], 2)
        self.assertIsNone(report["drift"])
        self.assertIn("timed out", report["error"])

    # -- read-only guarantees ----------------------------------------------

    def test_writes_nothing_under_data_or_index_and_fetches_only_page_1(self):
        before_data = tree_state(self.data_dir)
        before_index = tree_state(self.index_path)
        before_repo_data = tree_state(os.path.join(helpers.ROOT, "data"))
        before_repo_index = tree_state(helpers.INDEX_PATH)

        stub = StubJson(page1_payload(self.pages + 4, self.records + 40))
        rc, _out = self.run_drift(stub)
        self.assertEqual(rc, 1)

        self.assertEqual(tree_state(self.data_dir), before_data)
        self.assertEqual(tree_state(self.index_path), before_index)
        self.assertEqual(tree_state(os.path.join(helpers.ROOT, "data")), before_repo_data)
        self.assertEqual(tree_state(helpers.INDEX_PATH), before_repo_index)
        # Exactly one request: listing page 1. No page 2, no initiate-download,
        # no CSV URL.
        self.assertEqual(stub.calls, [PAGE1_URL])
        for url in stub.calls:
            self.assertNotIn("page=2", url)
            self.assertNotIn("initiate-download", url)
            self.assertNotIn(".csv", url)

    # -- CLI argument handling ---------------------------------------------

    def test_json_requires_check_drift(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                refresh.main(["--json"])
        self.assertEqual(ctx.exception.code, 2)

    def test_check_drift_rejects_date_and_build_only(self):
        for extra in (["--date", "2027-01-01"], ["--build-only"]):
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as ctx:
                    refresh.main(["--check-drift", *extra])
            self.assertEqual(ctx.exception.code, 2, extra)


class DriftRunbookDocTests(unittest.TestCase):
    """The runbook exists, is linked, and documents the commands and cadence."""

    @classmethod
    def setUpClass(cls):
        cls.readme = helpers.read_text(os.path.join(helpers.ROOT, "README.md"))
        cls.arch = helpers.read_text(os.path.join(helpers.ROOT, "docs", "ARCHITECTURE.md"))
        cls.runbook = helpers.read_text(os.path.join(helpers.ROOT, "docs", "REFRESH.md"))
        cls.flat = re.sub(r"\s+", " ", cls.runbook)

    def test_readme_refresh_cadence_and_architecture_link_the_runbook(self):
        self.assertRegex(self.readme, r"Refresh cadence\.[^\n]*\n?(?:.|\n)*?docs/REFRESH\.md")
        section = self.readme.split("**Refresh cadence.**")[1].split("---")[0]
        self.assertIn("docs/REFRESH.md", section)
        self.assertIn("python3 refresh.py --check-drift", section)
        for heading in ("## 7. Refresh cadence", "## 10. Known limits"):
            body = self.arch.split(heading)[1]
            self.assertIn("REFRESH.md", body.split("\n## ")[0], heading)

    def test_architecture_cadence_section_documents_the_pre_flight(self):
        section = self.arch.split("## 7. Refresh cadence")[1].split("## 8.")[0]
        self.assertIn("python3 refresh.py --check-drift", section)
        self.assertIn("weekly", section.lower())
        self.assertIn("monthly", section.lower())

    def test_runbook_documents_every_command_of_the_cycle(self):
        for command in (
            "python3 refresh.py --check-drift",
            "python3 refresh.py --check-drift --json",
            "python3 refresh.py --date YYYY-MM-DD",
            "python3 build.py",
            "python3 build.py --check",
            "python3 sync_design.py --check",
            "python3 verify_deploy.py --local",
            "python3 -m unittest discover -s tests -t .",
        ):
            self.assertIn(command, self.flat, command)

    def test_runbook_states_cadence_and_snapshot_rules(self):
        self.assertIn("weekly", self.flat.lower())
        self.assertIn("monthly minimum", self.flat.lower())
        self.assertIn("snapshots are never rewritten", self.flat.lower())
        self.assertIn("SGT date of the run", self.flat)
        self.assertIn("2 downloads / 10 s", self.flat)
        self.assertIn("563", self.flat)
        self.assertIn("drift check first", self.flat.lower())
        # Exit codes of the pre-flight.
        for code in ("`0`", "`1`", "`2`"):
            self.assertIn(code, self.runbook, code)


if __name__ == "__main__":
    unittest.main()
