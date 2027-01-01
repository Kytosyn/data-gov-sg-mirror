"""Ingestion tests: the fetch path (refresh.py) against recorded API fixtures.

No network is used: refresh._request is replaced with an in-memory router that
serves the recorded fixtures in tests/fixtures/api and records every URL asked
for.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from tests import helpers
from tests.helpers import build, refresh, sources


class FakeAPI:
    """In-memory stand-in for refresh._request."""

    def __init__(self):
        self.routes = {}
        self.calls = []
        self.fail = {}

    def add(self, url: str, data: bytes):
        self.routes[url] = data
        return self

    def add_json(self, url: str, payload):
        self.routes[url] = json.dumps(payload).encode("utf-8")
        return self

    def __call__(self, url, timeout=60):
        self.calls.append(url)
        if url in self.fail:
            raise self.fail[url]
        if url not in self.routes:
            raise AssertionError("unexpected URL fetched: %s" % url)
        return self.routes[url]


def fixture_api() -> FakeAPI:
    """Routes the two recorded catalogue pages and every recorded source."""
    api = FakeAPI()
    api.add(sources.CATALOGUE_PAGE_URL.format(page=1), helpers.read_fixture_bytes("catalogue_page_1.json"))
    api.add(sources.CATALOGUE_PAGE_URL.format(page=2), helpers.read_fixture_bytes("catalogue_page_2.json"))
    for src in sources.SOURCES:
        key = src["key"]
        api.add(sources.DOWNLOAD_INITIATE_URL.format(dataset_id=src["dataset_id"]),
                helpers.read_fixture_bytes("initiate_%s.json" % key))
        api.add("https://fixture.invalid/data/%s.csv" % key,
                helpers.read_fixture_bytes("source_%s.csv" % key))
    return api


class FetchCatalogueTests(unittest.TestCase):
    def test_paginates_and_canonicalises(self):
        api = fixture_api()
        with mock.patch.object(refresh, "_request", api):
            rows, pages, raw = helpers.quiet(refresh.fetch_catalogue)

        self.assertEqual(pages, 2)
        self.assertEqual(len(rows), 6)
        self.assertEqual(api.calls, [
            sources.CATALOGUE_PAGE_URL.format(page=1),
            sources.CATALOGUE_PAGE_URL.format(page=2),
        ])
        # sorted by datasetId, unique
        ids = [r["datasetId"] for r in rows]
        self.assertEqual(ids, sorted(ids))
        self.assertEqual(len(set(ids)), 6)
        # canonical key order: CATALOGUE_KEYS first, then extras sorted
        for rec in rows:
            expected_keys = ([k for k in refresh.CATALOGUE_KEYS if k in rec]
                             + sorted(k for k in rec if k not in refresh.CATALOGUE_KEYS))
            self.assertEqual(list(rec.keys()), expected_keys)
        # compact JSON that round-trips to the same records
        self.assertEqual(json.loads(raw.decode("utf-8")), rows)
        self.assertEqual(raw, json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        # coverage fields from the live listing are preserved
        self.assertTrue(any(r.get("coverageStart") for r in rows))

    def test_rejects_empty_page_before_last(self):
        api = FakeAPI()
        page1 = helpers.read_fixture_json("catalogue_page_1.json")
        api.add_json(sources.CATALOGUE_PAGE_URL.format(page=1),
                     {"code": 0, "data": {"datasets": page1["data"]["datasets"], "pages": 3,
                                          "rowCount": 3, "totalRowCount": 9}})
        api.add_json(sources.CATALOGUE_PAGE_URL.format(page=2),
                     {"code": 0, "data": {"datasets": [], "pages": 3, "rowCount": 0, "totalRowCount": 9}})
        with mock.patch.object(refresh, "_request", api):
            with self.assertRaises(SystemExit):
                helpers.quiet(refresh.fetch_catalogue)

    def test_rejects_row_count_mismatch(self):
        api = FakeAPI()
        page1 = helpers.read_fixture_json("catalogue_page_1.json")
        page2 = helpers.read_fixture_json("catalogue_page_2.json")
        api.add_json(sources.CATALOGUE_PAGE_URL.format(page=1),
                     {"code": 0, "data": {"datasets": page1["data"]["datasets"], "pages": 2,
                                          "rowCount": 3, "totalRowCount": 100}})
        api.add_json(sources.CATALOGUE_PAGE_URL.format(page=2),
                     {"code": 0, "data": {"datasets": page2["data"]["datasets"], "pages": 2,
                                          "rowCount": 3, "totalRowCount": 100}})
        with mock.patch.object(refresh, "_request", api):
            with self.assertRaises(SystemExit):
                helpers.quiet(refresh.fetch_catalogue)

    def test_rejects_listing_without_page_count(self):
        api = FakeAPI()
        page1 = helpers.read_fixture_json("catalogue_page_1.json")
        api.add_json(sources.CATALOGUE_PAGE_URL.format(page=1),
                     {"code": 0, "data": {"datasets": page1["data"]["datasets"], "totalRowCount": 3}})
        with mock.patch.object(refresh, "_request", api):
            with self.assertRaises(SystemExit):
                helpers.quiet(refresh.fetch_catalogue)

    def test_rejects_empty_listing(self):
        api = FakeAPI()
        api.add_json(sources.CATALOGUE_PAGE_URL.format(page=1),
                     {"code": 0, "data": {"datasets": [], "pages": 1, "rowCount": 0, "totalRowCount": 0}})
        with mock.patch.object(refresh, "_request", api):
            with self.assertRaises(SystemExit):
                helpers.quiet(refresh.fetch_catalogue)


class FetchSourceTests(unittest.TestCase):
    def test_follows_initiate_download_url(self):
        api = fixture_api()
        src = sources.SOURCES[0]
        with mock.patch.object(refresh, "_request", api):
            data = helpers.quiet(refresh.fetch_source_csv, src["dataset_id"])
        self.assertEqual(data, helpers.read_fixture_bytes("source_gebiz_procurement.csv"))
        self.assertEqual(api.calls, [
            sources.DOWNLOAD_INITIATE_URL.format(dataset_id=src["dataset_id"]),
            "https://fixture.invalid/data/gebiz_procurement.csv",
        ])

    def test_rejects_response_without_url(self):
        api = FakeAPI()
        url = sources.DOWNLOAD_INITIATE_URL.format(dataset_id="d_test")
        api.add_json(url, {"code": 0, "data": {"message": "no url here"}, "errorMsg": ""})
        with mock.patch.object(refresh, "_request", api):
            with self.assertRaises(SystemExit):
                helpers.quiet(refresh.fetch_source_csv, "d_test")

    def test_rejects_non_csv_download(self):
        api = FakeAPI()
        api.add_json(sources.DOWNLOAD_INITIATE_URL.format(dataset_id="d_test"),
                     {"code": 0, "data": {"url": "https://fixture.invalid/error.html"}})
        api.add("https://fixture.invalid/error.html", b"<html><body>rate limited</body></html>")
        with mock.patch.object(refresh, "_request", api):
            with self.assertRaises(SystemExit):
                helpers.quiet(refresh.fetch_source_csv, "d_test")

    def test_rejects_empty_download(self):
        api = FakeAPI()
        api.add_json(sources.DOWNLOAD_INITIATE_URL.format(dataset_id="d_test"),
                     {"code": 0, "data": {"url": "https://fixture.invalid/empty.csv"}})
        api.add("https://fixture.invalid/empty.csv", b"")
        with mock.patch.object(refresh, "_request", api):
            with self.assertRaises(SystemExit):
                helpers.quiet(refresh.fetch_source_csv, "d_test")


class JsonRetryTests(unittest.TestCase):
    def test_retries_with_backoff_then_succeeds(self):
        state = {"calls": 0}
        sleeps = []

        def flaky(url, timeout=60):
            state["calls"] += 1
            if state["calls"] < 3:
                raise OSError("connection reset")
            return b'{"ok": true}'

        with mock.patch.object(refresh, "_request", flaky), \
                mock.patch.object(refresh.time, "sleep", sleeps.append):
            result = helpers.quiet(refresh._get_json, "https://fixture.invalid/x", attempts=4, backoff=2.0)
        self.assertEqual(result, {"ok": True})
        self.assertEqual(state["calls"], 3)
        self.assertEqual(sleeps, [2.0, 4.0])

    def test_raises_systemexit_after_all_attempts(self):
        calls = []

        def always_fail(url, timeout=60):
            calls.append(url)
            raise OSError("still down")

        sleeps = []
        with mock.patch.object(refresh, "_request", always_fail), \
                mock.patch.object(refresh.time, "sleep", sleeps.append):
            with self.assertRaises(SystemExit):
                helpers.quiet(refresh._get_json, "https://fixture.invalid/x", attempts=4, backoff=1.0)
        self.assertEqual(len(calls), 4)
        self.assertEqual(sleeps, [1.0, 2.0, 3.0])

    def test_raises_on_undecodable_json(self):
        calls = []

        def bad(url, timeout=60):
            calls.append(url)
            return b"not json"

        with mock.patch.object(refresh, "_request", bad), \
                mock.patch.object(refresh.time, "sleep", lambda s: None):
            with self.assertRaises(SystemExit):
                helpers.quiet(refresh._get_json, "https://fixture.invalid/x", attempts=2, backoff=0.0)
        self.assertEqual(len(calls), 2)


class AtomicWriteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="sg-gov-atomic-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_replaces_content_without_leaving_tmp(self):
        path = os.path.join(self.tmp, "file.bin")
        refresh._write_atomic(path, b"old")
        refresh._write_atomic(path, b"new bytes")
        self.assertEqual(helpers.read_bytes(path), b"new bytes")
        self.assertFalse(os.path.exists(path + ".tmp"))

    def test_failed_replace_keeps_original_and_removes_tmp(self):
        path = os.path.join(self.tmp, "file.bin")
        refresh._write_atomic(path, b"original")
        with mock.patch.object(refresh.os, "replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                refresh._write_atomic(path, b"replacement")
        self.assertEqual(helpers.read_bytes(path), b"original")
        self.assertFalse(os.path.exists(path + ".tmp"))


class RowCountTests(unittest.TestCase):
    def test_counts_data_rows_with_bom_and_quoted_newline(self):
        data = '\ufeffa,b\n1,"line one\nline two"\n2,plain\n'.encode("utf-8")
        self.assertEqual(refresh._count_csv_rows(data), 2)

    def test_empty_csv_body_has_zero_rows(self):
        self.assertEqual(refresh._count_csv_rows(b"a,b\n"), 0)


class DateArgTests(unittest.TestCase):
    def test_accepts_iso_date(self):
        self.assertEqual(refresh.snapshot_date_from_args("2027-01-01"), "2027-01-01")

    def test_rejects_bad_date(self):
        for bad in ("2027-13-01", "2027-1-1", "yesterday", "2027-01-01T00:00:00"):
            with self.assertRaises(ValueError):
                refresh.snapshot_date_from_args(bad)

    def test_defaults_to_today_in_singapore(self):
        value = refresh.snapshot_date_from_args(None)
        self.assertRegex(value, r"^\d{4}-\d{2}-\d{2}$")
        today_sgt = dt.datetime.now(refresh.SGT).date()
        self.assertIn(dt.date.fromisoformat(value), {today_sgt, today_sgt - dt.timedelta(days=1)})


class RefreshSnapshotTests(unittest.TestCase):
    DATE = "2027-01-02"

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="sg-gov-refresh-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.data_dir = os.path.join(self.tmp, "data")
        self.out_index = os.path.join(self.tmp, "index.html")
        self.api = fixture_api()
        self.sleeps = []
        self.patches = [
            mock.patch.object(refresh, "DATA_DIR", self.data_dir),
            mock.patch.object(build, "OUTPUT_PATH", self.out_index),
            mock.patch.object(refresh, "_request", self.api),
            mock.patch.object(refresh.time, "sleep", self.sleeps.append),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def run_refresh(self):
        return helpers.quiet(refresh.main, ["--date", self.DATE])

    def snapshot_tree(self):
        root = os.path.join(self.data_dir, self.DATE)
        tree = {}
        for base, _dirs, files in os.walk(root):
            for name in files:
                path = os.path.join(base, name)
                tree[os.path.relpath(path, root)] = helpers.read_bytes(path)
        return tree

    def test_writes_snapshot_manifest_and_index(self):
        rc = self.run_refresh()
        self.assertEqual(rc, 0)
        snap = os.path.join(self.data_dir, self.DATE)
        self.assertTrue(os.path.isdir(snap))

        # nothing left half-written
        for base, _dirs, files in os.walk(self.data_dir):
            for name in files:
                self.assertFalse(name.endswith(".tmp"), "leftover tmp file: %s" % name)

        # catalogue
        catalogue_bytes = helpers.read_bytes(os.path.join(snap, "catalogue.json"))
        catalogue = json.loads(catalogue_bytes.decode("utf-8"))
        self.assertEqual(len(catalogue), 6)
        self.assertEqual([r["datasetId"] for r in catalogue],
                         sorted(r["datasetId"] for r in catalogue))

        # source CSVs verbatim
        manifest = json.loads(helpers.read_text(os.path.join(snap, "manifest.json")))
        self.assertEqual(manifest["snapshot"], self.DATE)
        self.assertEqual(manifest["licence"], "Singapore Open Data Licence version 1.0")
        self.assertEqual(manifest["catalogue"]["records"], 6)
        self.assertEqual(manifest["catalogue"]["pages"], 2)
        self.assertEqual(manifest["catalogue"]["sha256"], helpers.sha256(catalogue_bytes))
        self.assertEqual(manifest["catalogue"]["url"], sources.CATALOGUE_PAGE_URL)

        for src in sources.SOURCES:
            key = src["key"]
            expected_csv = helpers.read_fixture_bytes("source_%s.csv" % key)
            on_disk = helpers.read_bytes(os.path.join(snap, "sources", src["file"]))
            self.assertEqual(on_disk, expected_csv)
            info = manifest["sources"][key]
            self.assertEqual(info["datasetId"], src["dataset_id"])
            self.assertEqual(info["sha256"], helpers.sha256(expected_csv))
            self.assertEqual(info["file"], "sources/" + src["file"])
            self.assertEqual(info["records"], 3)

        # ingestion order / rate limiting: 10 s between the seven downloads
        self.assertEqual(self.sleeps, [refresh.DOWNLOAD_PAUSE_SECONDS] * (len(sources.SOURCES) - 1))
        initiate = sources.DOWNLOAD_INITIATE_URL.format(dataset_id=sources.SOURCES[0]["dataset_id"])
        self.assertIn(initiate, self.api.calls)

        # index.html built from the new snapshot
        html = helpers.read_text(self.out_index)
        self.assertIn(self.DATE, html)
        self.assertEqual(html, build.render_html(snap))

    def test_rerun_is_byte_identical(self):
        self.run_refresh()
        snap = os.path.join(self.data_dir, self.DATE)
        first = {name: helpers.read_bytes(os.path.join(snap, name)) for name in
                 ("catalogue.json", "manifest.json")}
        first_index = helpers.read_bytes(self.out_index)
        self.run_refresh()
        second = {name: helpers.read_bytes(os.path.join(snap, name)) for name in
                  ("catalogue.json", "manifest.json")}
        self.assertEqual(first, second)
        self.assertEqual(first_index, helpers.read_bytes(self.out_index))

    def test_failed_source_leaves_existing_snapshot_untouched(self):
        # seed an existing snapshot for the same date
        snap = os.path.join(self.data_dir, self.DATE)
        helpers.make_fixture_snapshot(
            snap,
            datasets=[helpers.dataset_record("d_seed0000000000000000000000000001", "Seeded Dataset")],
            source_rows={"gebiz_procurement": [{"tender_no": "SEED1", "tender_description": "Seeded tender",
                                                 "agency": "Seed Agency", "award_date": "1/1/2025",
                                                 "tender_detail_status": "Awarded to Suppliers",
                                                 "supplier_name": "Seed Supplier", "awarded_amt": "100"}]},
        )
        before = self.snapshot_tree()
        # make the second source fail after the catalogue and first source succeeded
        second = sources.SOURCES[1]
        self.api.routes[sources.DOWNLOAD_INITIATE_URL.format(dataset_id=second["dataset_id"])] = (
            b'{"code": 0, "data": {"message": "no url"}}'
        )
        with self.assertRaises(SystemExit):
            self.run_refresh()
        self.assertEqual(self.snapshot_tree(), before)
        self.assertFalse(os.path.exists(self.out_index))

    def test_build_only_rebuilds_without_network(self):
        snap = os.path.join(self.data_dir, self.DATE)
        helpers.make_fixture_snapshot(snap)
        api = FakeAPI()  # no routes: any network attempt fails the test
        with mock.patch.object(refresh, "_request", api):
            rc = helpers.quiet(refresh.main, ["--date", self.DATE, "--build-only"])
        self.assertEqual(rc, 0)
        self.assertEqual(api.calls, [])
        self.assertEqual(helpers.read_text(self.out_index), build.render_html(snap))

    def test_build_only_missing_snapshot_fails(self):
        with self.assertRaises(SystemExit):
            helpers.quiet(refresh.main, ["--date", "2030-01-01", "--build-only"])


if __name__ == "__main__":
    unittest.main()
