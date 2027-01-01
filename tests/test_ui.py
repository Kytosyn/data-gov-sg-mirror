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


class HeadlessBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.node = shutil.which("node")
        cls.chrome = helpers.find_chrome()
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

    def test_explorer_ui_in_headless_chromium(self):
        expect = helpers.full_ui_expectations()
        result = self.run_ui("full", helpers.INDEX_PATH, expect)
        self.assert_ui_ok(result)
        self.assertGreaterEqual(len(result["checks"]), 100)

    def test_shareable_deep_links_sync_filters_sort_and_page_to_the_hash(self):
        """URL hash state: typing, reload, literal URLs, paging, Back, validation."""
        expect = helpers.hash_ui_expectations()
        result = self.run_ui("hash", helpers.INDEX_PATH, expect)
        self.assert_ui_ok(result)
        self.assertGreaterEqual(len(result["checks"]), 45)

    def test_agency_acronym_queries_resolve_to_the_agencys_rows(self):
        """MOH / A*STAR / PUB / HDB restrict to the agency's rows and show a notice."""
        expect = helpers.alias_ui_expectations()
        result = self.run_ui("alias", helpers.INDEX_PATH, expect)
        self.assert_ui_ok(result)
        self.assertGreaterEqual(len(result["checks"]), 70)
        observations = result.get("observations", {})
        cases = observations.get("cases", {})
        self.assertEqual(cases["moh"]["matching"], 444)
        self.assertEqual(cases["astar"]["matching"], 937)
        self.assertEqual(cases["pub"]["matching"], 762)
        self.assertEqual(cases["hdb"]["matching"], 1268)
        self.assertEqual(cases["cleaning"]["matching"], 184)
        self.assertEqual(cases["cleaning"]["notice"], "")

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
            "hostileDesc": helpers.HOSTILE_DESC,
            "hostileFormat": helpers.HOSTILE_FORMAT,
            "datasetId": "d_evil0001",
        }
        self.assertEqual(expect["total"], 8)
        result = self.run_ui("fixture", html_path, expect)
        self.assert_ui_ok(result)


if __name__ == "__main__":
    unittest.main()
