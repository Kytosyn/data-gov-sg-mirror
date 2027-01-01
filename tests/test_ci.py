"""GitHub Actions CI configuration checks.

These tests run offline against the repository. They assert that
``.github/workflows/ci.yml``:

* runs on pushes and pull requests targeting ``master`` (plus manual dispatch);
* checks out the repo, sets up Python and installs pytest;
* runs ``python build.py --check`` (a stale ``index.html`` fails the build) and
  the stdlib test suite under pytest with ``-rs`` so skip reasons are shown;
* asks for read-only token permissions, needs no secrets and keeps the workflow
  file out of the Vercel upload set.
"""
from __future__ import annotations

import os
import re
import unittest

from tests import helpers

import verify_deploy  # noqa: E402  (helpers puts the repo root on sys.path)

WORKFLOW = os.path.join(helpers.ROOT, ".github", "workflows", "ci.yml")


class CiWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = helpers.read_text(WORKFLOW)
        cls.flat = re.sub(r"\s+", " ", cls.raw)

    def test_workflow_file_exists_and_uses_spaces(self):
        self.assertTrue(os.path.isfile(WORKFLOW), WORKFLOW)
        self.assertNotIn("\t", self.raw)

    def test_triggers_on_push_and_pull_request_to_master(self):
        self.assertRegex(self.flat, r"push: branches: \[master\]")
        self.assertRegex(self.flat, r"pull_request: branches: \[master\]")
        self.assertIn("workflow_dispatch:", self.raw)
        self.assertNotIn("pull_request_target", self.raw)

    def test_runs_checkout_python_and_pytest(self):
        self.assertRegex(self.raw, r"uses: actions/checkout@v\d+")
        self.assertRegex(self.raw, r"uses: actions/setup-python@v\d+")
        self.assertRegex(self.raw, r"python-version: \"3\.\d+\"")
        self.assertRegex(self.flat, r"pip install [^|]*pytest")
        self.assertIn("runs-on: ubuntu-latest", self.raw)

    def test_runs_build_check_and_pytest(self):
        self.assertRegex(self.raw, r"run: python build\.py --check")
        self.assertRegex(self.raw, r"run: python -m pytest -q -rs")

    def test_least_privilege_no_secrets(self):
        self.assertIn("permissions:", self.raw)
        self.assertIn("contents: read", self.raw)
        self.assertNotIn("contents: write", self.raw)
        self.assertNotIn("secrets.", self.raw)

    def test_workflow_file_is_not_deployed(self):
        self.assertNotIn(".github/workflows/ci.yml", verify_deploy.upload_files(helpers.ROOT))


if __name__ == "__main__":
    unittest.main()
