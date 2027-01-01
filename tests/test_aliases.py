"""Agency acronym aliases: the curated table, its embedding and its rules.

The explorer resolves a query token that is an agency acronym (MOH, HDB,
A*STAR, PUB) to the agency's rows instead of substring-searching the row text.
These tests pin the table and the contract in the source:

* every alias target exists among the snapshot's agency strings (no invented
  agencies) and carries rows;
* the table is deterministic and deduplicated: keys are lower-case and
  punctuation-free, unique, emitted in sorted order, acronyms and targets are
  unique, and the embedded ``const ALIAS`` equals ``build.encode_aliases()``;
* matching is token-level and exact: ``MOH``, ``moh.`` and ``Moh`` resolve
  identically (444 rows each), ``a star`` resolves like ``astar``;
* a single-token alias restricts to the agency and the notice is plain text in
  an ``aria-live`` status element; non-alias queries keep the substring
  haystack search (``cleaning`` = 184 rows, unchanged);
* README.md and docs/ARCHITECTURE.md document the alias table.
"""
from __future__ import annotations

import re
import unittest

from tests import helpers
from tests.helpers import build

TEMPLATE = helpers.read_text(helpers.TEMPLATE_PATH)
README = helpers.read_text(helpers.ROOT + "/README.md")
ARCHITECTURE = helpers.read_text(helpers.ROOT + "/docs/ARCHITECTURE.md")

# Acronyms the review ask names explicitly; all of them must be in the table.
REQUIRED_ALIASES = [
    "hdb", "pub", "lta", "nea", "hsa", "npb", "jtc", "ura", "sla", "astar",
    "moh", "moe", "mom", "mof", "mha", "mddi", "mfa", "mti", "msf", "mccy",
    "mindef", "minlaw", "mnd", "mot", "agc", "pmo", "imda", "govtech",
]


def js_function(name: str, args: str = "") -> str:
    """Body of a top-level ``function <name>(<args>) { ... }`` in the template."""
    pattern = r"function %s\(%s\) \{(.*?)\n  \}" % (re.escape(name), re.escape(args))
    match = re.search(pattern, TEMPLATE, re.S)
    if not match:
        raise AssertionError("function %s(%s) not found in templates/explorer.html" % (name, args))
    return match.group(1)


class AliasTableTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.payload = helpers.snapshot()["payload"]
        cls.agencies = set(cls.payload["AG"])
        cls.rows = helpers.view_rows()

    def test_every_alias_target_exists_in_the_snapshot_agency_list(self):
        for key, (acronym, targets) in build.AGENCY_ALIASES.items():
            self.assertTrue(targets, key)
            for target in targets:
                self.assertIn(target, self.agencies, "%s -> %r is not a snapshot agency string" % (key, target))
                self.assertTrue(acronym, key)
        # every target carries rows in the committed snapshot (no dead aliases)
        counts = {}
        for row in self.rows:
            counts[row["agency"]] = counts.get(row["agency"], 0) + 1
        for key, (_acronym, targets) in build.AGENCY_ALIASES.items():
            for target in targets:
                self.assertGreater(counts.get(target, 0), 0, "%s -> %r has no rows" % (key, target))

    def test_required_acronyms_are_covered(self):
        for key in REQUIRED_ALIASES:
            self.assertIn(key, build.AGENCY_ALIASES, key)
        # a*star is the same alias as astar after punctuation stripping
        self.assertIs(helpers.resolve_agency_alias("A*STAR"), build.AGENCY_ALIASES["astar"])
        self.assertIs(helpers.resolve_agency_alias("a star"), build.AGENCY_ALIASES["astar"])

    def test_keys_are_normalised_sorted_and_unique(self):
        keys = list(build.AGENCY_ALIASES)
        self.assertEqual(keys, sorted(keys), "alias keys must be emitted in sorted order")
        self.assertEqual(len(keys), len(set(keys)))
        for key in keys:
            self.assertEqual(key, helpers.agency_alias_key(key), key)
            self.assertRegex(key, r"^[a-z0-9]+$")

    def test_acronyms_and_targets_are_deduplicated(self):
        acronyms = [acronym for acronym, _targets in build.AGENCY_ALIASES.values()]
        self.assertEqual(len(acronyms), len(set(acronyms)), "two aliases share an acronym")
        targets = [t for _acronym, ts in build.AGENCY_ALIASES.values() for t in ts]
        self.assertEqual(len(targets), len(set(targets)), "an agency string is aliased twice")
        for _key, (_acronym, ts) in build.AGENCY_ALIASES.items():
            self.assertEqual(len(ts), len(set(ts)), "duplicate target inside one alias")

    def test_table_is_deterministic(self):
        first, second = build.encode_aliases(), build.encode_aliases()
        self.assertEqual(first, second)
        self.assertEqual(list(first), sorted(build.AGENCY_ALIASES))
        self.assertEqual(build.js_json(first), build.js_json(second))
        # the payload embedded in index.html is exactly the table encoded in build.py
        html = helpers.read_text(helpers.INDEX_PATH)
        self.assertEqual(helpers.extract_payload(html)["ALIAS"], build.encode_aliases())
        self.assertIn("const ALIAS = ", html)


class AliasResolutionTests(unittest.TestCase):
    def test_case_and_punctuation_variants_resolve_identically(self):
        base = helpers.expected_filter(q="moh")
        for variant in ("MOH", "moh.", "Moh", " moh ", "M*O*H"):
            terms, alias = helpers.query_terms(variant)
            self.assertIs(alias, build.AGENCY_ALIASES["moh"], variant)
            self.assertEqual(len(terms), 1, variant)
            self.assertEqual(helpers.expected_filter(q=variant)["total"], base["total"], variant)
        self.assertEqual(base["total"], 444)
        self.assertEqual(base["agencies"], 1)

    def test_measured_acronyms_return_the_agencys_rows(self):
        # the CoS acceptance numbers on the committed snapshot
        for q, total, agency in (
            ("moh", 444, "Ministry of Health-Ministry Headquarter"),
            ("astar", 937, "Agency for Science, Technology and Research"),
            ("pub", 762, "Public Utilities Board"),
            ("hdb", 1268, "Housing and Development Board"),
        ):
            expected = helpers.expected_filter(q=q)
            self.assertEqual(expected["total"], total, q)
            self.assertEqual({r["agency"] for r in expected["rows"]}, {agency}, q)

    def test_non_alias_queries_keep_the_substring_behaviour(self):
        # "cleaning" is not an acronym: the substring haystack search is unchanged
        expected = helpers.expected_filter(q="cleaning")
        self.assertEqual(expected["total"], 184)
        self.assertGreater(expected["agencies"], 1)
        _terms, alias = helpers.query_terms("cleaning")
        self.assertIsNone(alias)
        # and it is not a substring trick of the alias path: the haystack count matches
        rows = helpers.view_rows()
        self.assertEqual(sum(1 for r in rows if "cleaning" in r["hay"]), 184)

    def test_multi_token_queries_stay_anded(self):
        expected = helpers.expected_filter(q="nea cleaning")
        self.assertEqual(expected["total"], 18)
        # every matching row is an NEA row (the acronym term restricts)
        self.assertEqual({r["agency"] for r in expected["rows"]}, {"National Environment Agency"})
        # and the remaining term is still a substring over the haystack
        for row in expected["rows"]:
            self.assertIn("cleaning", row["hay"])


class AliasTemplateContractTests(unittest.TestCase):
    def test_alias_matching_is_exact_and_never_substring(self):
        tokens = js_function("queryTokens", "raw")
        self.assertIn("resolveAlias(text)", tokens)
        self.assertIn("resolveAlias(t)", tokens)
        rebuild = js_function("rebuild", "")
        self.assertIn("term.alias[1].indexOf(r.agency) === -1", rebuild)
        self.assertIn("r.hay.indexOf(term.raw) === -1", rebuild)
        # the old unconditional haystack loop is gone
        self.assertNotIn("r.hay.indexOf(f.q[t])", TEMPLATE)

    def test_alias_key_strips_punctuation_and_lowercases(self):
        body = js_function("aliasKey", "text")
        self.assertIn("toLowerCase()", body)
        self.assertIn("replace(/[\\s*.\\-]+/g, \"\")", body)

    def test_notice_is_plain_text_in_a_polite_status_element(self):
        self.assertIn(
            '<p class="kyt-caption sgd-alias" id="aliasnote" role="status" aria-live="polite"></p>',
            TEMPLATE)
        render = js_function("render", "")
        self.assertIn('$("aliasnote").textContent = aliasNotice(state.alias);', render)
        notice = js_function("aliasNotice", "alias")
        self.assertIn('var tail = "(" + alias[0] + ")";', notice)
        self.assertIn("slice(-tail.length) === tail.toLowerCase()", notice)
        # exactly two innerHTML writes remain: the notice never goes through innerHTML
        self.assertEqual(len(re.findall(r"innerHTML\s*=", TEMPLATE)), 2)
        self.assertNotIn("aliasnote\").innerHTML", TEMPLATE)

    def test_notice_does_not_repeat_an_acronym_the_agency_string_already_carries(self):
        # "Agency: Public Utilities Board (PUB)" — the acronym is added …
        self.assertEqual(helpers.alias_notice(build.AGENCY_ALIASES["pub"]),
                         "Agency: Public Utilities Board (PUB)")
        self.assertEqual(helpers.alias_notice(build.AGENCY_ALIASES["moh"]),
                         "Agency: Ministry of Health-Ministry Headquarter (MOH)")
        # … but not when the agency string already ends with it
        self.assertEqual(helpers.alias_notice(build.AGENCY_ALIASES["cccs"]),
                         "Agency: Competition and Consumer Commission of Singapore (CCCS)")
        self.assertEqual(helpers.alias_notice(build.AGENCY_ALIASES["govtech"]),
                         "Agency: Government Technology Agency  (GovTech)")
        self.assertEqual(helpers.alias_notice(None), "")

    def test_alias_state_is_cleared_on_the_next_query(self):
        rebuild = js_function("rebuild", "")
        self.assertIn("state.alias = f.alias;", rebuild)
        filters = js_function("filters", "")
        self.assertIn("var search = queryTokens($(\"q\").value);", filters)
        self.assertIn("alias: search.alias,", filters)


class AliasDocumentationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.readme = re.sub(r"\s+", " ", README)
        cls.arch = re.sub(r"\s+", " ", ARCHITECTURE)

    def test_readme_documents_the_alias_table(self):
        flat = self.readme.lower()
        self.assertIn("Agency acronyms", README)
        for phrase in ("alias table", "token-level", "exact", "agency: ",
                       "agency_aliases", "build.py"):
            self.assertIn(phrase, flat, phrase)
        for acronym in ("MOH", "HDB", "A*STAR", "PUB", "LTA", "GovTech"):
            self.assertIn(acronym, README, acronym)

    def test_architecture_documents_the_alias_table(self):
        flat = self.arch
        self.assertIn("Agency acronyms", ARCHITECTURE)
        for phrase in ("AGENCY_ALIASES", "alias", "token-level", "#aliasnote",
                       "aria-live", "substring"):
            self.assertIn(phrase, flat, phrase)


if __name__ == "__main__":
    unittest.main()
