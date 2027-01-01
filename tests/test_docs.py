"""Documentation consistency tests (stage 4: Docs).

These tests run offline against the repository. They assert that the
documentation matches the repository and the code:

* ``LICENSE`` reproduces the Singapore Open Data Licence version 1.0 text, with
  a scope note that it covers the archived Government of Singapore datasets and
  does not state a licence for this repository's own code;
* ``NOTICE`` carries the attribution notice (data.gov.sg, access date, licence
  name and URL), every archived source with its dataset id, publisher, file and
  record count as recorded in ``manifest.json``, and the "not endorsed by,
  affiliated with, or officially connected" disclaimer;
* ``docs/ARCHITECTURE.md`` documents every source and endpoint in
  ``sources.py``, the snapshot layout, the pipeline entry points, the explorer's
  search features (page size and sort options parsed from
  ``templates/explorer.html``, filter controls) and the rate-limit settings the
  code actually implements in ``refresh.py``;
* ``README.md`` has a data dictionary covering every catalogue key fetched by
  ``refresh.py`` and every record field, and its documented row order matches
  what ``build.encode_payload`` emits;
* every relative Markdown link in the docs resolves to a file in the repo, and
  the README names the live deployment URL (not a placeholder) together with
  the ``verify_deploy.py --url`` check for it.
"""
from __future__ import annotations

import os
import re
import unittest

from tests import helpers
from tests.helpers import refresh, sources

ROOT = helpers.ROOT


def read(*parts: str) -> str:
    return helpers.read_text(os.path.join(ROOT, *parts))


def collapse(text: str) -> str:
    return re.sub(r"\s+", " ", text)


class LicenceAndNoticeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.license = read("LICENSE")
        cls.notice = read("NOTICE")
        cls.notice_flat = collapse(cls.notice)
        cls.snap = helpers.snapshot()

    def test_license_reproduces_singapore_open_data_licence(self):
        flat = collapse(self.license)
        for phrase in [
            "Singapore Open Data Licence version 1.0",
            "https://data.gov.sg/open-data-licence",
            "Acceptance and grant of Licence",
            "You can use, access, download, copy, distribute, transmit, modify and adapt the datasets",
            "You must include in your products, applications or websites that Use the datasets, a conspicuous notice",
            "The Agency may terminate this Licence immediately upon your breach",
            "This Licence is governed by the laws of the Republic of Singapore",
            "The datasets are provided on an \"as is\" and \"as available\" basis",
        ]:
            self.assertIn(phrase, flat, phrase)
        # Reproduced licence text, not a pointer: well over 40 non-empty lines.
        self.assertGreater(len([ln for ln in self.license.splitlines() if ln.strip()]), 40)

    def test_license_scopes_what_it_covers(self):
        flat = collapse(self.license)
        self.assertIn("This file does not state a licence for this repository's own code", flat)
        self.assertIn("NOTICE", self.license)

    def test_notice_attribution_notice(self):
        flat = self.notice_flat
        self.assertIn("Contains information from", flat)
        self.assertIn("accessed on %s" % helpers.SNAPSHOT_NAME, flat)
        self.assertIn("https://data.gov.sg", flat)
        self.assertIn("Singapore Open Data Licence version 1.0", flat)
        self.assertIn("https://data.gov.sg/open-data-licence", flat)
        self.assertIn("LICENSE", self.notice)

    def test_notice_independence_disclaimer(self):
        self.assertIn(
            "not endorsed by, affiliated with, or officially connected to the Government of Singapore or GovTech",
            self.notice_flat)
        self.assertIn("independent archive", self.notice_flat)

    def test_notice_lists_every_archived_source(self):
        manifest = self.snap["manifest"]
        flat = self.notice_flat
        for src in sources.SOURCES:
            info = manifest["sources"][src["key"]]
            for value in (src["dataset_id"], src["title"], src["publisher"], info["file"],
                          "{:,}".format(info["records"])):
                self.assertIn(value, flat, value)
        cat = manifest["catalogue"]
        self.assertIn("{:,}".format(cat["records"]), flat)
        self.assertIn("%d listing pages" % cat["pages"], flat)
        agencies = {(r.get("managedByAgencyName") or "").strip() for r in self.snap["catalogue"]}
        self.assertIn("%d agencies" % len(agencies), flat)


class ArchitectureDocTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = read("docs", "ARCHITECTURE.md")
        cls.flat = collapse(cls.raw)
        cls.snap = helpers.snapshot()
        cls.template = helpers.read_text(helpers.TEMPLATE_PATH)

    def test_documents_every_source(self):
        for src in sources.SOURCES:
            for value in (src["key"], src["dataset_id"], src["title"], src["publisher"], src["file"]):
                self.assertIn(value, self.raw, value)

    def test_documents_api_endpoints(self):
        self.assertIn(sources.API_BASE, self.raw)
        self.assertIn(sources.CATALOGUE_PAGE_URL, self.raw)
        self.assertIn(sources.DOWNLOAD_INITIATE_URL, self.raw)
        self.assertIn(sources.DATASET_PAGE_URL, self.raw)

    def test_documents_licence_and_snapshot_files(self):
        self.assertIn("Singapore Open Data Licence version 1.0", self.flat)
        self.assertIn("https://data.gov.sg/open-data-licence", self.raw)
        for name in ("catalogue.json", "manifest.json", "sources/", "LICENSE", "NOTICE"):
            self.assertIn(name, self.raw, name)
        for info in self.snap["manifest"]["sources"].values():
            self.assertIn(info["file"], self.raw, info["file"])
        for field in ("sha256", "snapshot", "pages", "records", "licence", "licenceUrl"):
            self.assertIn(field, self.raw, field)

    def test_documents_rate_limits_matching_code(self):
        self.assertIn("2 downloads / 10 s", self.flat)
        self.assertIn("%d s between downloads" % refresh.DOWNLOAD_PAUSE_SECONDS, self.flat)
        self.assertIn("%d s × attempt" % refresh.DOWNLOAD_RETRY_BASE_SECONDS, self.flat)
        self.assertEqual(refresh.DOWNLOAD_PAUSE_SECONDS, 10)
        self.assertEqual(refresh.DOWNLOAD_RETRY_BASE_SECONDS, 8)

    def test_documents_explorer_features_matching_template(self):
        page_size = int(re.search(r"var PAGE_SIZE = (\d+);", self.template).group(1))
        self.assertIn("%d rows per page" % page_size, self.flat)

        sort_block = re.search(r'<select id="sort"[^>]*>(.*?)</select>', self.template, re.S).group(1)
        sorts = re.findall(r'<option value="([a-z-]+)">', sort_block)
        self.assertEqual(len(sorts), 6)
        for sort in sorts:
            self.assertIn("`%s`" % sort, self.flat, sort)

        for control in ("q", "kind", "agency", "cat", "fresh", "sort", "dfrom", "dto", "vmin", "vmax"):
            self.assertIn("`%s`" % control, self.flat, control)

        # The search haystack in the template covers these seven fields.
        hay = re.search(r"r\.hay = \[(.*?)\]\.join", self.template, re.S).group(1)
        hay_fields = re.findall(r"r\.([a-zA-Z]+)", hay)
        self.assertEqual(hay_fields, ["title", "agency", "cat", "party", "ref", "note", "desc"])
        self.assertIn("`title`, `agency`, `category`, `party`, `ref`, `note`, `desc`", self.flat)

    def test_documents_commands_that_exist(self):
        for command in ("python3 refresh.py", "python3 build.py", "python3 build.py --check",
                        "python3 refresh.py --build-only",
                        "python3 verify_deploy.py --local",
                        "python3 -m unittest discover -s tests -t ."):
            self.assertIn(command, self.flat, command)
        for script in ("refresh.py", "build.py", "verify_deploy.py", "sources.py"):
            self.assertTrue(os.path.isfile(os.path.join(ROOT, script)), script)

    def test_documents_refresh_cadence(self):
        self.assertIn("Refresh cadence", self.raw)
        self.assertIn("manual", self.flat)
        self.assertIn("scheduled refresh", self.flat)
        self.assertIn("snapshots are kept", self.flat.lower())


class ReadmeDataDictionaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = read("README.md")
        cls.flat = re.sub(r"[ \t]+", " ", cls.raw)
        cls.snap = helpers.snapshot()

    def read_documented_order(self, pattern: str) -> list:
        match = re.search(pattern, self.flat)
        self.assertIsNotNone(match, "README line not found: %s" % pattern)
        return re.findall(r"`([A-Za-z]+)`", match.group(1))

    def test_dictionary_names_every_canonical_field(self):
        for field in ("dataset_id", "name", "agency", "format", "updated", "age",
                      "coverage_start", "coverage_end", "description", "deprecated"):
            self.assertIn("`%s`" % field, self.raw, field)

    def test_dictionary_covers_every_catalogue_key(self):
        for key in refresh.CATALOGUE_KEYS:
            self.assertIn("`%s`" % key, self.raw, key)

    def test_dictionary_covers_every_record_field(self):
        record_keys = list(self.snap["records"][0].keys())
        self.assertEqual(record_keys, ["kind", "title", "agency", "category", "date", "value",
                                       "unit", "party", "ref", "note"])
        for key in record_keys:
            self.assertIn("`%s`" % key, self.raw, key)

    def test_documented_dataset_row_order_matches_build(self):
        dataset_keys = list(self.snap["datasets"][0].keys())
        self.assertEqual(dataset_keys, ["id", "name", "agency", "category", "updated", "age",
                                        "covStart", "covEnd", "deprecated", "description"])
        documented = self.read_documented_order(r"Explorer `D` row, in fixed order: ([^.]+)\.")
        self.assertEqual(documented, dataset_keys)

    def test_documented_record_row_order_matches_build(self):
        record_keys = list(self.snap["records"][0].keys())
        documented = self.read_documented_order(r"Explorer `R` row, in fixed order: ([^.]+)\.")
        self.assertEqual(documented, record_keys)


class DataCoverageDocTests(unittest.TestCase):
    """README and ARCHITECTURE state the real coverage spans and GeBIZ coverageEnd."""

    @classmethod
    def setUpClass(cls):
        cls.readme = read("README.md")
        cls.readme_flat = collapse(cls.readme)
        cls.arch = read("docs", "ARCHITECTURE.md")
        cls.arch_flat = collapse(cls.arch)
        cls.meta = helpers.snapshot()["payload"]["META"]
        cls.cov = cls.meta["coverage"]

    def test_readme_and_architecture_name_every_coverage_span(self):
        spans = [
            (self.cov["contract"]["min"], self.cov["contract"]["max"]),
            (self.cov["tender"]["sources"]["gebiz"]["max"],),
            (self.cov["tender"]["sources"]["sla"]["max"],),
            (self.cov["budget"]["min"], self.cov["budget"]["max"]),
            (self.cov["datasets"]["minUpdated"], self.cov["datasets"]["maxUpdated"]),
        ]
        for name, doc in (("README.md", self.readme_flat), ("docs/ARCHITECTURE.md", self.arch_flat)):
            for span in spans:
                for value in span:
                    self.assertIn(value, doc, "%s: %s" % (name, value))
            for phrase in ("coverageEnd", "2026-03-31", "276 days", "META.coverage", "Data coverage"):
                self.assertIn(phrase, doc, "%s: %s" % (name, phrase))
            self.assertIn("source lag", doc, name)

    def test_readme_documents_the_coverage_spans_and_meta_shape(self):
        for value in ("2021-04-01", "2026-03-31", "2021-04-06", "2026-03-18", "2004-05-18",
                      "2025-12-18", "1997-04-01", "2026-04-01", "1997-01-01", "2026-01-01",
                      "2011-03-18", "2027-01-01"):
            self.assertIn(value, self.readme_flat, value)
        for key in ("`META.coverage`", "`coverage`", "`contract`", "`tender`", "`budget`",
                    "`datasets`", "`minUpdated`", "`maxUpdated`", "`tender.sources`"):
            self.assertIn(key, self.readme, key)
        self.assertIn("Data coverage against the snapshot date", self.readme)

    def test_architecture_documents_the_derived_coverage(self):
        self.assertIn("compute_coverage", self.arch)
        self.assertIn("META.coverage", self.arch)
        self.assertIn("Data coverage line", self.arch_flat)
        self.assertIn("no dates or day counts are hard-coded", self.arch_flat)
        self.assertIn("coverageStart", self.arch)


class InternalLinkTests(unittest.TestCase):
    DOCS = ["README.md", "NOTICE", "docs/ARCHITECTURE.md", "docs/AUDIT.md", "docs/ROADMAP.md"]

    def test_relative_links_resolve(self):
        for rel in self.DOCS:
            path = os.path.join(ROOT, *rel.split("/"))
            self.assertTrue(os.path.isfile(path), rel)
            text = helpers.read_text(path)
            for target in re.findall(r"\]\(([^)\s]+)\)", text):
                if "://" in target or target.startswith(("mailto:", "#")):
                    continue
                file_part = target.split("#")[0]
                if not file_part:
                    continue
                resolved = os.path.normpath(os.path.join(os.path.dirname(path), file_part))
                self.assertTrue(os.path.exists(resolved), "%s: broken link %s" % (rel, target))


class ReleaseDocsTests(unittest.TestCase):
    def test_readme_records_the_live_deployment(self):
        readme = read("README.md")
        live = "https://data-gov-sg-mirror.vercel.app"
        self.assertIn(live, readme)
        self.assertIn("verify_deploy.py --url %s" % live, readme)
        self.assertNotIn("<project>.vercel.app", readme)
        self.assertNotIn("not published yet", readme)
        self.assertNotIn("not live yet", readme)

    def test_roadmap_records_the_docs_stage(self):
        roadmap = read("docs", "ROADMAP.md")
        self.assertIn("Stage 4 (Docs)", roadmap)
        self.assertIn("t_cc27d239", roadmap)
        self.assertIn("G9", roadmap)

    def test_docs_files_exist_and_are_linked_from_readme(self):
        readme = read("README.md")
        for name in ("LICENSE", "NOTICE", "docs/ARCHITECTURE.md"):
            self.assertTrue(os.path.isfile(os.path.join(ROOT, *name.split("/"))), name)
            self.assertIn("[`%s`](%s)" % (name, name), readme, name)


if __name__ == "__main__":
    unittest.main()
