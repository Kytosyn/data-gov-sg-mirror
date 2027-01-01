"""Deploy-configuration and static-serving checks (stage 3: Deploy).

These tests run offline against the repository. They assert that:

* ``vercel.json`` is a static, no-build configuration (framework null, empty
  build/install commands, output directory the repo root) and that every
  header rule is well formed;
* ``.vercelignore`` leaves exactly the deployable tree in the upload — the
  explorer page, the dated archive, the docs/attribution files and the Vercel
  config — and keeps tests, docs, templates, Python sources and local-only
  tooling trees (`.venv/`, `venv/`, `.tox/`, `.mypy_cache/`, `.ruff_cache/`,
  `node_modules/`) out of it, so a contributor's virtualenv can neither bloat
  the upload past the 100 MB static limit nor be committed;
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
        for expected in ("tests/", "docs/", "templates/", "*.py", ".git", ".vercel",
                         ".venv/", "venv/", ".tox/", ".mypy_cache/", ".ruff_cache/",
                         "node_modules/"):
            self.assertIn(expected, lines)

    def test_local_virtualenvs_stay_out_of_the_upload(self):
        # A contributor's `python3 -m venv .venv` inside the checkout must not
        # reach the Vercel upload set: a real one is ~330 MB, over the 100 MB
        # static limit checked by test_upload_set_is_the_site_and_its_archive.
        # Walk a throwaway tree that carries the committed .vercelignore plus a
        # 101 MB sparse file under each local-only directory name.
        local_only = (".venv", "venv", ".tox", ".mypy_cache", ".ruff_cache", "node_modules")
        with tempfile.TemporaryDirectory(prefix="sg-gov-vercelignore-") as tmp:
            shutil.copyfile(VERCELIGNORE, os.path.join(tmp, ".vercelignore"))
            for rel in ("index.html", "vercel.json", "README.md", "NOTICE", "LICENSE",
                        "data/%s/manifest.json" % helpers.SNAPSHOT_NAME):
                path = os.path.join(tmp, *rel.split("/"))
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write("placeholder\n")
            for name in local_only:
                # Top-level and nested: both .vercelignore and SKIP_DIRS match
                # the directory name at any depth.
                for parts in ((name, "lib", "chrome"), ("tools", name, "lib", "python.py")):
                    path = os.path.join(tmp, *parts)
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    with open(path, "wb") as fh:
                        fh.truncate(101 * 1024 * 1024)  # sparse: no disk cost, 101 MB if uploaded

            files = verify_deploy.upload_files(tmp)
            leaked = [rel for rel in files if set(rel.split("/")) & set(local_only)]
            self.assertEqual(leaked, [], "local-only directories leaked into the upload set")
            total = sum(os.path.getsize(os.path.join(tmp, *rel.split("/"))) for rel in files)
            self.assertLess(total, 100 * 1024 * 1024, "upload set is %d bytes" % total)
            self.assertEqual(sorted(files), [
                ".vercelignore", "LICENSE", "NOTICE", "README.md",
                "data/%s/manifest.json" % helpers.SNAPSHOT_NAME, "index.html", "vercel.json",
            ])

            # The Vercel CLI reads .vercelignore only, so the ignore file itself
            # must name every one of these directories.
            rules = verify_deploy.load_ignore_rules(tmp)
            for name in local_only:
                self.assertTrue(verify_deploy.is_ignored("%s/lib/chrome" % name, rules), name)
                self.assertTrue(verify_deploy.is_ignored("tools/%s/lib/python.py" % name, rules), name)
            self.assertFalse(verify_deploy.is_ignored("index.html", rules))

            # And verify_deploy.SKIP_DIRS covers the same names on its own: with
            # an empty ignore file upload_files() still never descends into them.
            with open(os.path.join(tmp, ".vercelignore"), "w", encoding="utf-8") as fh:
                fh.write("# empty\n")
            self.assertEqual(verify_deploy.upload_files(tmp), files)

        # Git ignores them too, so a venv created by a Python that writes no
        # .venv/.gitignore of its own can never be committed by accident.
        with open(os.path.join(helpers.ROOT, ".gitignore"), encoding="utf-8") as fh:
            gitignore = {ln.strip() for ln in fh
                         if ln.strip() and not ln.strip().startswith("#")}
        for name in local_only:
            self.assertIn(name + "/", gitignore)

        # The real repo's upload set is unchanged: the explorer, the archive and
        # the attribution/config files only — no local-only directory in it.
        repo_files = verify_deploy.upload_files(helpers.ROOT)
        self.assertEqual(sorted({rel.split("/")[0] for rel in repo_files}),
                         [".vercelignore", "LICENSE", "NOTICE", "README.md",
                          "data", "index.html", "vercel.json"])
        self.assertEqual([rel for rel in repo_files if set(rel.split("/")) & set(local_only)], [])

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
            check = verify_deploy.run_browser_check(base_url, helpers.ROOT)
        if check.get("skipped"):
            self.skipTest("browser check skipped: %s" % check.get("detail"))
        self.assertTrue(check["ok"], check.get("detail"))
        self.assertIn("assertions passed", check["detail"])


if __name__ == "__main__":
    unittest.main()
