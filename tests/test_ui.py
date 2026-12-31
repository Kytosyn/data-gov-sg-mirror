"""Headless-browser checks of the explorer UI (real Chromium via CDP).

The browser is driven by tests/ui_browser_check.mjs, which uses Node's built-in
WebSocket/fetch (no npm packages) and the Chromium already on the host. If Node
or a Chromium binary is missing these tests are skipped with a clear reason;
the rest of the suite is pure stdlib Python and needs neither.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest

from tests import helpers
from tests.helpers import build

SCRIPT = os.path.join(helpers.TESTS_DIR, "ui_browser_check.mjs")


def find_chrome() -> str | None:
    candidates = []
    if os.environ.get("CHROME"):
        candidates.append(os.environ["CHROME"])
    pw = os.path.expanduser("~/.cache/ms-playwright")
    if os.path.isdir(pw):
        for entry in sorted(os.listdir(pw), reverse=True):
            candidates.append(os.path.join(pw, entry, "chrome-linux64", "chrome"))
            candidates.append(os.path.join(pw, entry, "chrome-headless-shell-linux64", "chrome-headless-shell"))
    for name in ("chromium", "chromium-browser", "google-chrome", "chrome"):
        found = shutil.which(name)
        if found:
            candidates.append(found)
    return next((c for c in candidates if os.path.exists(c)), None)


QUERIES = [
    ("search_cctv", {"q": "cctv"}),
    ("search_cctv_upper", {"q": "CCTV"}),
    ("search_multiword", {"q": "ministry budget"}),
    ("kind_contract", {"kind": "contract"}),
    ("kind_dataset", {"kind": "dataset"}),
    ("kind_tender", {"kind": "tender"}),
    ("kind_budget", {"kind": "budget"}),
    ("agency_contracts", {"kind": "contract", "agency": "Land Transport Authority"}),
    ("agency_datasets", {"kind": "dataset", "agency": "Singapore Department of Statistics"}),
    ("state_property_asc", {"cat": "State property", "sort": "value-asc"}),
    ("state_property_desc", {"cat": "State property", "sort": "value-desc"}),
    ("contracts_2026", {"kind": "contract", "dfrom": "2026-01-01"}),
    ("contracts_1m_10m", {"kind": "contract", "vmin": "1000000", "vmax": "10000000"}),
    ("budget_ge_1bn", {"kind": "budget", "vmin": "1000000000"}),
    ("date_range_budget", {"kind": "budget", "dfrom": "2020-01-01", "dto": "2025-12-31"}),
    ("search_and_filter", {"q": "singapore", "kind": "dataset", "cat": "CSV"}),
    ("empty", {"q": "zzzz-no-such-record-xyz"}),
]


class HeadlessBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which("node")
        cls.chrome = find_chrome()
        cls.tmp = tempfile.mkdtemp(prefix="sg-gov-uicheck-")
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)

    def run_ui(self, mode: str, html_path: str, expect: dict) -> dict:
        if not self.node:
            self.skipTest("node is not installed; cannot run the headless-browser UI check")
        if not self.chrome:
            self.skipTest("no chromium/chrome binary found; cannot run the headless-browser UI check")
        expect_path = os.path.join(self.tmp, "%s_expect.json" % mode)
        with open(expect_path, "w", encoding="utf-8") as fh:
            json.dump(expect, fh)
        env = dict(os.environ)
        env["CHROME"] = self.chrome
        proc = subprocess.run(
            [self.node, SCRIPT, mode, html_path, "--expect", expect_path],
            cwd=helpers.ROOT, capture_output=True, text=True, timeout=300, env=env,
        )
        if proc.returncode == 2:
            self.skipTest("browser unavailable: %s" % (proc.stdout.strip() or proc.stderr.strip()))
        lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
        if not lines:
            self.fail("ui_browser_check produced no output (rc=%s)\nstderr: %s" % (proc.returncode, proc.stderr[-2000:]))
        try:
            result = json.loads(lines[-1])
        except json.JSONDecodeError:
            self.fail("ui_browser_check output was not JSON (rc=%s)\nstdout: %s\nstderr: %s"
                      % (proc.returncode, proc.stdout[-2000:], proc.stderr[-2000:]))
        return result

    def assert_ui_ok(self, result: dict):
        if result.get("ok"):
            return
        failed = [c for c in result.get("checks", []) if not c.get("ok")]
        self.fail("headless UI checks failed:\n%s%s" % (
            json.dumps(failed, indent=1)[:4000],
            ("\nerror: " + result["error"]) if result.get("error") else "",
        ))

    def full_expectations(self) -> dict:
        payload = helpers.snapshot()["payload"]
        meta = payload["META"]
        initial_matching = len(payload["D"]) + len(payload["R"])
        queries = []
        for name, filters in QUERIES:
            expected = helpers.expected_filter(
                **{k: v for k, v in filters.items() if k != "sort"})
            if name != "empty":
                self.assertGreater(expected["total"], 0, "query %s matches nothing" % name)
            entry = {
                "name": name,
                "filters": filters,
                "total": expected["total"],
                "byKind": expected["byKind"],
                "agencies": expected["agencies"],
            }
            if name.startswith("state_property"):
                values = [r["value"] for r in expected["rows"]]
                entry["numeric"] = sum(1 for v in values if v is not None)
                entry["nulls"] = sum(1 for v in values if v is None)
            queries.append(entry)

        by_name = {q["name"]: q for q in queries}
        self.assertEqual(by_name["search_cctv"]["total"], 33)
        self.assertEqual(by_name["search_cctv"]["total"], by_name["search_cctv_upper"]["total"])
        self.assertEqual(by_name["kind_contract"]["total"], 17825)
        self.assertEqual(by_name["kind_contract"]["total"], meta["byKind"]["contract"])
        self.assertEqual(by_name["state_property_asc"]["total"], 589)
        self.assertEqual(by_name["state_property_asc"]["numeric"], 521)
        self.assertEqual(by_name["empty"]["total"], 0)

        catalogue = helpers.snapshot()["catalogue"]
        dataset = next(r for r in catalogue if r.get("coverageStart") and r.get("coverageEnd"))
        self.assertEqual(helpers.expected_filter(q=dataset["datasetId"], kind="dataset")["total"], 1)
        deprecated = next(r for r in catalogue if r.get("isDeprecated"))
        self.assertEqual(helpers.expected_filter(q=deprecated["datasetId"], kind="dataset")["total"], 1)

        return {
            "meta": meta,
            "agencies": payload["AG"],
            "categories": payload["CAT"],
            "initialMatching": initial_matching,
            "queries": queries,
            "dataset": {
                "id": dataset["datasetId"], "name": dataset["name"],
                "covStart": dataset["coverageStart"], "covEnd": dataset["coverageEnd"],
            },
            "deprecated": {"id": deprecated["datasetId"], "name": deprecated["name"]},
        }

    def test_explorer_ui_in_headless_chromium(self):
        expect = self.full_expectations()
        result = self.run_ui("full", helpers.INDEX_PATH, expect)
        self.assert_ui_ok(result)
        self.assertGreaterEqual(len(result["checks"]), 100)

    def test_hostile_strings_are_escaped_in_the_browser(self):
        base = tempfile.mkdtemp(prefix="sg-gov-hostile-", dir=self.tmp)
        snap = helpers.make_hostile_snapshot(base)
        html = build.render_html(snap)
        html_path = os.path.join(base, "hostile.html")
        with open(html_path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(html)
        payload = helpers.extract_payload(html)
        expect = {
            "total": len(payload["D"]) + len(payload["R"]),
            "hostileName": helpers.HOSTILE_NAME,
            "hostileAgency": helpers.HOSTILE_AGENCY,
            "hostileDate": helpers.HOSTILE_DATE,
            "datasetId": "d_evil0001",
        }
        self.assertEqual(expect["total"], 8)
        result = self.run_ui("fixture", html_path, expect)
        self.assert_ui_ok(result)


if __name__ == "__main__":
    unittest.main()
