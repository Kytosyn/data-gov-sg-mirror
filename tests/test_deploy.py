"""Deploy-configuration and static-serving checks (stage 3: Deploy).

These tests run offline against the repository. They assert that:

* ``vercel.json`` is a static, no-build configuration (framework null, empty
  build/install commands, output directory the repo root) and that every
  header rule is well formed;
* ``.vercelignore`` leaves exactly the deployable tree in the upload — the
  explorer page, the dated archive, the docs/attribution files and the Vercel
  config — and keeps tests, docs, templates and Python sources out of it;
* the upload set, served over plain HTTP exactly as Vercel would serve it,
  passes every ``verify_deploy.py`` check: HTTP 200, page byte-identical to the
  repo ``index.html``, snapshot date and record counts matching the repo, and
  every archive file matching ``manifest.json`` (sha256 and record count);
* the checks actually fail on a stale page or a corrupt archive file;
* the headless-Chromium explorer check passes over HTTP (skipped when Node or
  Chromium is unavailable).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests import helpers

import verify_deploy  # noqa: E402  (helpers puts the repo root on sys.path)

VERCEL_JSON = os.path.join(helpers.ROOT, "vercel.json")
VERCELIGNORE = os.path.join(helpers.ROOT, ".vercelignore")

# vercel.json properties the schema allows and this project uses.
ALLOWED_VERCEL_KEYS = {"$schema", "framework", "buildCommand", "installCommand",
                       "outputDirectory", "headers"}


class VercelConfigTests(unittest.TestCase):
    def read_json(self, path: str) -> dict:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)

    def test_vercel_json_is_a_static_no_build_config(self):
        cfg = self.read_json(VERCEL_JSON)
        self.assertEqual(cfg.get("$schema"), "https://openapi.vercel.sh/vercel.json")
        self.assertTrue(set(cfg) <= ALLOWED_VERCEL_KEYS,
                        "unexpected vercel.json keys: %s" % sorted(set(cfg) - ALLOWED_VERCEL_KEYS))
        # Static output: no framework preset, no install and no build step.
        self.assertIn("framework", cfg)
        self.assertIsNone(cfg["framework"])
        self.assertEqual(cfg.get("installCommand"), "")
        self.assertEqual(cfg.get("buildCommand"), "")
        self.assertEqual(cfg.get("outputDirectory"), ".")
        # Legacy builders / serverless functions / crons would all mean a build.
        for forbidden in ("builds", "functions", "rewrites", "redirects", "crons", "api"):
            self.assertNotIn(forbidden, cfg, "vercel.json must stay a plain static config")
        # Nothing for Vercel to auto-detect as a build: no package.json, no API dir.
        self.assertFalse(os.path.exists(os.path.join(helpers.ROOT, "package.json")),
                         "a package.json would give Vercel a build to detect")
        self.assertEqual(cfg["outputDirectory"], ".")
        self.assertTrue(os.path.isdir(os.path.join(helpers.ROOT, cfg["outputDirectory"])))

    def test_header_rules_are_well_formed(self):
        cfg = self.read_json(VERCEL_JSON)
        headers = cfg.get("headers")
        self.assertIsInstance(headers, list)
        self.assertEqual(len(headers), 1)
        rule = headers[0]
        self.assertEqual(rule.get("source"), "/(.*)")
        self.assertIsInstance(rule.get("headers"), list)
        by_key = {}
        for entry in rule["headers"]:
            self.assertIsInstance(entry.get("key"), str)
            self.assertIsInstance(entry.get("value"), str)
            self.assertTrue(entry["key"] and entry["value"])
            by_key[entry["key"].lower()] = entry["value"]
        # A redeploy after a data refresh must be visible immediately: the CDN
        # and browsers revalidate instead of serving a cached page.
        self.assertIn("cache-control", by_key)
        self.assertIn("max-age=0", by_key["cache-control"])
        self.assertIn("must-revalidate", by_key["cache-control"])
        self.assertEqual(by_key.get("x-content-type-options"), "nosniff")

    def test_vercelignore_keeps_dev_files_out_of_the_upload(self):
        with open(VERCELIGNORE, encoding="utf-8") as fh:
            lines = [ln.strip() for ln in fh if ln.strip() and not ln.strip().startswith("#")]
        for expected in ("tests/", "docs/", "templates/", "*.py", ".git", ".vercel"):
            self.assertIn(expected, lines)

    def test_upload_set_is_the_site_and_its_archive(self):
        files = verify_deploy.upload_files(helpers.ROOT)
        snap = helpers.SNAPSHOT_NAME
        uploaded = set(files)

        # Must be deployed: the explorer, the archive, the deploy config and the
        # attribution/licence that travel with the site.
        for rel in ("index.html", "vercel.json", "README.md", "NOTICE", "LICENSE", ".vercelignore",
                    "data/%s/manifest.json" % snap,
                    "data/%s/catalogue.json" % snap,
                    "data/%s/sources/gebiz_procurement.csv" % snap,
                    "data/%s/sources/sla_tender_results.csv" % snap,
                    "data/%s/sources/government_total_expenditure.csv" % snap,
                    "data/%s/sources/government_fiscal_position.csv" % snap):
            self.assertIn(rel, uploaded, "%s must be deployed" % rel)

        # Must NOT be deployed: tests, fixtures, templates, docs, Python sources.
        for rel in ("tests/%s" % os.path.basename(__file__),
                    "tests/hostile_fixture.html",
                    "tests/test_ui.py",
                    "tests/ui_browser_check.mjs",
                    "tests/fixtures/api/catalogue_page_1.json",
                    "templates/explorer.html",
                    "docs/ROADMAP.md",
                    "build.py", "refresh.py", "sources.py", "verify_deploy.py",
                    ".gitignore",
                    ".vercel/project.json",
                    "__pycache__/build.cpython-314.pyc",
                    "index.html.tmp"):
            self.assertNotIn(rel, uploaded, "%s must not be deployed" % rel)
        self.assertFalse([f for f in files if f.endswith(".py") or f.endswith(".pyc") or f.endswith(".tmp")])
        self.assertFalse([f for f in files if f.startswith(("tests/", "docs/", "templates/"))])

        # Every uploaded path exists and the total stays small (Vercel static limit).
        total = 0
        for rel in files:
            path = os.path.join(helpers.ROOT, *rel.split("/"))
            self.assertTrue(os.path.isfile(path), rel)
            total += os.path.getsize(path)
        self.assertLess(total, 100 * 1024 * 1024, "upload set is %d bytes" % total)
        self.assertGreaterEqual(len(files), 10)


class StaticServeVerificationTests(unittest.TestCase):
    """Stage the upload set, serve it over HTTP and run verify_deploy's checks."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="sg-gov-deploy-test-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.staged = os.path.join(self.tmp, "site")
        verify_deploy.stage_upload(helpers.ROOT, self.staged)

    def failing(self, checks: list[dict]) -> set[str]:
        return {c["name"] for c in checks if not c["ok"]}

    def test_local_static_serve_passes_every_check(self):
        with verify_deploy.serve_directory(self.staged) as base_url:
            checks = verify_deploy.run_http_checks(base_url, helpers.ROOT)
        failed = [c for c in checks if not c["ok"]]
        self.assertEqual(failed, [], "verify_deploy failures: %s" % json.dumps(failed, indent=1))
        self.assertGreaterEqual(len(checks), 14)
        names = " | ".join(c["name"] for c in checks)
        self.assertIn("served snapshot date is %s" % helpers.SNAPSHOT_NAME, names)
        self.assertIn("served dataset count matches the repo (5,628)", names)
        self.assertIn("archive catalogue.json", names)
        self.assertIn("archive sources/gebiz_procurement.csv", names)

    def test_stale_page_is_flagged(self):
        index_path = os.path.join(self.staged, "index.html")
        with open(index_path, encoding="utf-8") as fh:
            html = fh.read()
        # Simulate a page built from the previous snapshot (2026-11-06, 4,665 datasets).
        html = (html.replace("snapshot 2027-01-01", "snapshot 2026-11-06")
                    .replace("5,628 datasets", "4,665 datasets"))
        match = re.search(r"^const META = (.*);$", html, re.MULTILINE)
        self.assertIsNotNone(match)
        meta = json.loads(match.group(1))
        meta["snapshot"] = "2026-11-06"
        meta["datasets"] = 4665
        patched = html[:match.start()] + "const META = " + json.dumps(meta) + ";" + html[match.end():]
        with open(index_path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(patched)

        with verify_deploy.serve_directory(self.staged) as base_url:
            checks = verify_deploy.run_http_checks(base_url, helpers.ROOT)
        failed = self.failing(checks)
        self.assertIn("served snapshot date is %s" % helpers.SNAPSHOT_NAME, failed)
        self.assertIn("served dataset count matches the repo (5,628)", failed)
        self.assertIn("served page is the repo build (sha256)", failed)
        self.assertIn("served page META matches the repo META", failed)
        self.assertIn("served <title> names the snapshot and the counts", failed)
        # The archive itself is still intact and must still pass.
        self.assertNotIn("archive catalogue.json", failed)

    def test_corrupt_archive_file_is_flagged(self):
        corrupt = os.path.join(self.staged, "data", helpers.SNAPSHOT_NAME, "sources",
                               "sla_tender_results.csv")
        with open(corrupt, "ab") as fh:
            fh.write(b"\ncorrupted-line-,\n")
        with verify_deploy.serve_directory(self.staged) as base_url:
            checks = verify_deploy.run_http_checks(base_url, helpers.ROOT)
        failed = self.failing(checks)
        self.assertIn("archive sources/sla_tender_results.csv", failed)
        # The explorer page is untouched.
        self.assertNotIn("served page is the repo build (sha256)", failed)

    def test_cli_local_exit_code_and_report(self):
        proc = subprocess.run(
            [sys.executable, os.path.join(helpers.ROOT, "verify_deploy.py"), "--local", "--no-browser", "--json"],
            cwd=helpers.ROOT, capture_output=True, text=True, timeout=300,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout[-2000:] + proc.stderr[-2000:])
        report = json.loads(proc.stdout)
        self.assertTrue(all(c["ok"] for c in report))
        self.assertGreaterEqual(len(report), 14)

    def test_cli_url_mode_verifies_a_served_site(self):
        script = os.path.join(helpers.ROOT, "verify_deploy.py")
        with verify_deploy.serve_directory(self.staged) as base_url:
            proc = subprocess.run(
                [sys.executable, script, "--url", base_url, "--no-browser", "--json"],
                cwd=helpers.ROOT, capture_output=True, text=True, timeout=300,
            )
        self.assertEqual(proc.returncode, 0, proc.stdout[-2000:] + proc.stderr[-2000:])
        report = json.loads(proc.stdout)
        self.assertTrue(all(c["ok"] for c in report))
        self.assertGreaterEqual(len(report), 14)

    def test_cli_url_mode_exits_1_on_a_stale_site(self):
        script = os.path.join(helpers.ROOT, "verify_deploy.py")
        with open(os.path.join(self.staged, "index.html"), "ab") as fh:
            fh.write(b"\n<!-- old deployment -->\n")
        with verify_deploy.serve_directory(self.staged) as base_url:
            proc = subprocess.run(
                [sys.executable, script, "--url", base_url, "--no-browser"],
                cwd=helpers.ROOT, capture_output=True, text=True, timeout=300,
            )
        self.assertEqual(proc.returncode, 1)
        self.assertIn("FAIL  served page is the repo build (sha256)", proc.stdout)
        self.assertIn("FAIL", proc.stdout)

    def test_browser_check_over_http(self):
        with verify_deploy.serve_directory(self.staged) as base_url:
            check = run_browser_check_tolerating_one_slow_launch(
                verify_deploy.run_browser_check, base_url, helpers.ROOT)
        if check.get("skipped"):
            self.skipTest("browser check skipped: %s" % check.get("detail"))
        self.assertTrue(check["ok"], check.get("detail"))
        self.assertIn("assertions passed", check["detail"])


# Chromium on a shared CI runner can stall before it announces its DevTools
# endpoint; tests/ui_browser_check.mjs already waits 45 s and retries the launch
# once, and this retries the whole check one more time when it failed only on
# that launch timeout. A real assertion failure is never retried or skipped.
DEVTOOLS_LAUNCH_TIMEOUT = "did not expose devtools within"


def run_browser_check_tolerating_one_slow_launch(runner, base_url, root):
    """Return the browser check result, retrying once on a launch timeout only."""
    check = runner(base_url, root)
    if check.get("skipped") or check.get("ok"):
        return check
    if DEVTOOLS_LAUNCH_TIMEOUT not in str(check.get("detail", "")):
        return check
    return runner(base_url, root)


class BrowserLaunchRetryTests(unittest.TestCase):
    """The over-HTTP browser check tolerates exactly one Chromium launch timeout."""

    LAUNCH_TIMEOUT = {"name": "headless Chromium UI check over HTTP", "ok": False, "skipped": False,
                      "detail": "0 of 0 assertions failed against http://127.0.0.1:1/: []; error: "
                                "Error: chrome launch failed after 2 attempts: chrome did not "
                                "expose devtools within 45 s (exit code null): dbus/bus.cc:405"}
    OK = {"name": "headless Chromium UI check over HTTP", "ok": True, "skipped": False,
          "detail": "217 assertions passed against http://127.0.0.1:1/"}
    ASSERTION_FAILURE = {"name": "headless Chromium UI check over HTTP", "ok": False,
                         "skipped": False,
                         "detail": "2 of 217 assertions failed against http://127.0.0.1:1/: []"}

    def _run(self, results):
        calls = []

        def runner(base_url, root):
            calls.append((base_url, root))
            return results[min(len(calls), len(results)) - 1]

        check = run_browser_check_tolerating_one_slow_launch(runner, "http://127.0.0.1:1/", helpers.ROOT)
        return check, len(calls)

    def test_retries_once_after_a_devtools_launch_timeout(self):
        check, calls = self._run([self.LAUNCH_TIMEOUT, self.OK])
        self.assertEqual(calls, 2)
        self.assertTrue(check["ok"])
        self.assertIn("assertions passed", check["detail"])

    def test_still_fails_when_the_retry_times_out(self):
        check, calls = self._run([self.LAUNCH_TIMEOUT, self.LAUNCH_TIMEOUT])
        self.assertEqual(calls, 2)
        self.assertFalse(check["ok"])
        self.assertIn(DEVTOOLS_LAUNCH_TIMEOUT, check["detail"])

    def test_does_not_retry_real_assertion_failures(self):
        check, calls = self._run([self.ASSERTION_FAILURE, self.OK])
        self.assertEqual(calls, 1)
        self.assertFalse(check["ok"])
        self.assertIn("2 of 217 assertions failed", check["detail"])

    def test_does_not_retry_or_convert_a_skip(self):
        skipped = {"name": "headless Chromium UI check over HTTP", "ok": True, "skipped": True,
                   "detail": "no chromium binary found"}
        check, calls = self._run([skipped, self.OK])
        self.assertEqual(calls, 1)
        self.assertTrue(check["skipped"])


if __name__ == "__main__":
    unittest.main()
