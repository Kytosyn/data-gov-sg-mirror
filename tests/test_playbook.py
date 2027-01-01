"""Playbook consistency tests: every figure in docs/PLAYBOOK.md is recomputed
from the committed snapshot, and every deep link uses the explorer's hash keys.

The playbook is the business-development entry point (five worked recipes).
These tests pin it the same way ``tests/test_readme.py`` pins README.md:

* each recipe's deep-link fragment is decoded exactly like
  ``templates/explorer.html::decodeState`` (``decodeURIComponent``, so ``+``
  is a literal plus, not a space) and re-encoded like ``encodeState``;
* every hash key used in the document must be in the explorer's ``HASH_KEYS``;
* the row count, total, unit and any optional span / valued-rows / spellings
  line are recomputed from ``data/2027-01-01`` through ``helpers.expected_filter``
  and compared with the document, so a snapshot or recipe change fails the
  test until the playbook is updated;
* the playbook is linked from README.md's intro and "Open it" section and
  listed in docs/ARCHITECTURE.md, and it states plainly that the snapshot is
  a dated archive and that value units are mixed.
"""
from __future__ import annotations

import collections
import os
import re
import unittest
from urllib.parse import quote, unquote

from tests import helpers

ROOT = helpers.ROOT
PLAYBOOK_PATH = os.path.join(ROOT, "docs", "PLAYBOOK.md")
README_PATH = os.path.join(ROOT, "README.md")
ARCHITECTURE_PATH = os.path.join(ROOT, "docs", "ARCHITECTURE.md")
README_LINK = "[`docs/PLAYBOOK.md`](docs/PLAYBOOK.md)"


def read(path: str) -> str:
    return helpers.read_text(path)


def money(total: float) -> str:
    """Format a snapshot total the way the playbook's Result lines do."""
    total = round(total, 2)
    if total == int(total):
        return "{:,}".format(int(total))
    return "{:,.2f}".format(total)


def template_hash_keys(template: str) -> list[str]:
    match = re.search(r"var HASH_KEYS = \[(.*?)\];", template)
    assert match, "HASH_KEYS not found in the explorer template"
    return re.findall(r'"([^"]+)"', match.group(1))


def template_sorts(template: str) -> list[str]:
    block = re.search(r'<select id="sort"[^>]*>(.*?)</select>', template, re.S).group(1)
    return re.findall(r'<option value="([a-z-]+)">', block)


def parse_fragment(fragment: str) -> tuple[list[str], dict]:
    """Decode a hash fragment the way templates/explorer.html::decodeState does.

    ``decodeURIComponent`` (``urllib.parse.unquote``) is used, NOT
    ``unquote_plus``: a ``+`` in the fragment stays a literal plus sign.
    """
    order = []
    pairs = {}
    for part in fragment.split("&"):
        if not part:
            continue
        if "=" not in part:
            raise AssertionError("hash part without '=': %r" % part)
        key, raw = part.split("=", 1)
        key = unquote(key)
        pairs[key] = unquote(raw)
        order.append((key, raw))
    return order, pairs


def encode_fragment(state: dict, hash_keys: list[str]) -> str:
    """Mirror of encodeState() in templates/explorer.html."""
    parts = []
    for key in hash_keys:
        if key == "sort":
            if state.get("sort") and state["sort"] != "date-desc":
                parts.append("sort=" + quote(state["sort"], safe=""))
            continue
        if key == "page":
            page = state.get("page")
            if page and page > 0:
                parts.append("page=" + quote(str(page), safe=""))
            continue
        value = state.get(key)
        if value in (None, ""):
            continue
        parts.append(key + "=" + quote(str(value), safe=""))
    return "&".join(parts)


def h2_sections(doc: str) -> list[tuple[str, str]]:
    heads = list(re.finditer(r"^## (.+)$", doc, re.M))
    out = []
    for i, match in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(doc)
        out.append((match.group(1).strip(), doc[match.end():end]))
    return out


def recipe_sections(doc: str) -> list[tuple[int, str, str]]:
    out = []
    for title, body in h2_sections(doc):
        match = re.match(r"(\d+)\.\s+(.+)$", title)
        if match:
            out.append((int(match.group(1)), match.group(2), body))
    return out


def doc_fragments(doc: str) -> list[str]:
    """Every hash fragment the document asks a reader to open.

    Covers ``index.html#...`` links and any inline code span that starts with
    ``#`` (for example ``#kind=tender``).
    """
    frags = re.findall(r"index\.html#([^\s)\"`]+)", doc)
    for span in re.findall(r"`#([^`]+)`", doc):
        frags.append(span)
    return frags


class PlaybookRecipeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = read(PLAYBOOK_PATH)
        cls.template = helpers.read_text(helpers.TEMPLATE_PATH)
        cls.hash_keys = template_hash_keys(cls.template)
        cls.sorts = template_sorts(cls.template)
        cls.payload = helpers.snapshot()["payload"]
        cls.recipes = recipe_sections(cls.doc)

    def result_line(self, body: str) -> dict:
        matches = re.findall(
            r"\*\*Result:\*\*\s+([\d,]+) rows · S\$([\d,]+(?:\.\d{2})?) \(([^)]+)\)",
            body,
        )
        self.assertEqual(len(matches), 1, "expected exactly one Result line")
        count, total, unit = matches[0]
        return {"count": int(count.replace(",", "")), "total": total, "unit": unit.strip()}

    def deep_link(self, body: str) -> str:
        match = re.search(r"\*\*Deep link:\*\*", body)
        self.assertIsNotNone(match, "recipe has no Deep link line")
        rest = body[match.end():]
        link = re.search(r"index\.html#([^\s)\"`]+)", rest)
        self.assertIsNotNone(link, "Deep link line has no index.html# fragment")
        return link.group(1)

    def test_five_recipes_in_order(self):
        self.assertEqual([n for n, _, _ in self.recipes], [1, 2, 3, 4, 5])
        for number, heading, body in self.recipes:
            self.assertIn("**BD question:**", body, heading)
            self.assertIn("**What to do with it:**", body, heading)
            self.assertIn("**Deep link:**", body, heading)
            self.assertIn("**Result:**", body, heading)

    def test_hash_keys_are_in_the_explorer_key_list(self):
        self.assertEqual(self.hash_keys, helpers.HASH_KEYS)
        used = set()
        for fragment in doc_fragments(self.doc):
            _, pairs = parse_fragment(fragment)
            used.update(pairs)
            for key in pairs:
                self.assertIn(key, self.hash_keys, "unknown hash key %r in #%s" % (key, fragment))
        self.assertTrue(used, "no hash keys found in the playbook")
        self.assertTrue(used <= set(self.hash_keys))

    def test_recipe_deep_links_are_canonical_encoded_links(self):
        for number, heading, body in self.recipes:
            fragment = self.deep_link(body)
            order, pairs = parse_fragment(fragment)
            # Key order is HASH_KEYS order, as encodeState() writes it.
            self.assertEqual([k for k, _ in order],
                             [k for k in self.hash_keys if k in pairs], heading)
            # Values are URL-encoded the way encodeURIComponent does it: no
            # raw spaces, no '+' standing in for a space, no bare '&' inside a value.
            for key, raw in order:
                self.assertEqual(raw, quote(pairs[key], safe=""),
                                 "value for %s is not canonically URL-encoded" % key)
            # Counts are whole-archive totals, so no recipe opens a later page.
            self.assertNotIn("page", pairs, heading)
            # The fragment is exactly what the explorer would write back.
            self.assertEqual(encode_fragment(pairs, self.hash_keys), fragment, heading)
            # Enum-valued keys resolve to real options, otherwise the page
            # would ignore the filter and show a different row count.
            if "kind" in pairs:
                self.assertIn(pairs["kind"], self.payload["KINDS"], heading)
            if "agency" in pairs:
                self.assertIn(pairs["agency"], self.payload["AG"], heading)
            if "cat" in pairs:
                self.assertIn(pairs["cat"], self.payload["CAT"], heading)
            if "sort" in pairs:
                self.assertIn(pairs["sort"], self.sorts, heading)
            for key in ("vmin", "vmax"):
                if key in pairs:
                    self.assertGreaterEqual(float(pairs[key]), 0.0, heading)
            for key in ("dfrom", "dto"):
                if key in pairs:
                    self.assertRegex(pairs[key], r"^\d{4}-\d{2}-\d{2}$", heading)

    def test_recipe_counts_and_totals_match_the_snapshot(self):
        for number, heading, body in self.recipes:
            fragment = self.deep_link(body)
            _, pairs = parse_fragment(fragment)
            filters = {k: v for k, v in pairs.items() if k not in ("sort", "page")}
            res = helpers.expected_filter(**filters)
            rows = res["rows"]
            valued = [r["value"] for r in rows if r["value"] is not None]
            blanks = len(rows) - len(valued)
            units = {r["unit"] for r in rows}

            result = self.result_line(body)
            self.assertEqual(result["count"], res["total"],
                             "%s row count drifted" % heading)
            self.assertEqual(result["total"], money(sum(valued)),
                             "%s total drifted" % heading)
            self.assertEqual(units, {result["unit"]},
                             "%s unit drifted: rows carry %r" % (heading, units))

            valued_line = re.search(
                r"\*\*Valued rows:\*\*\s+(\d+) of (\d+) have a numeric value \((\d+) blank\)",
                body)
            if valued_line:
                n, of, blank = (int(x) for x in valued_line.groups())
                self.assertEqual((n, of, blank), (len(valued), len(rows), blanks),
                                 "%s Valued rows line drifted" % heading)
            else:
                self.assertEqual(blanks, 0,
                                 "%s has blank values; add a Valued rows line" % heading)

            span = re.search(r"\*\*Span:\*\*\s+FY(\d{4})\s*[–-]\s*FY(\d{4})", body)
            if span:
                dates = [r["date"] for r in rows if r["date"]]
                self.assertEqual((int(span.group(1)), int(span.group(2))),
                                 (int(min(dates)[:4]), int(max(dates)[:4])),
                                 "%s Span line drifted" % heading)

            spellings = re.search(r"\*\*Spellings:\*\*(.+)", body)
            if spellings:
                parsed = collections.Counter()
                for name, count in re.findall(r"`([^`]+)`\s*\((\d+)\)", spellings.group(1)):
                    parsed[name] = int(count)
                actual = collections.Counter(r["party"] for r in rows if r["party"])
                self.assertEqual(parsed, actual, "%s Spellings line drifted" % heading)

    def test_recipes_cover_the_bd_prompts(self):
        questions = [heading.lower() for _, heading, _ in self.recipes]
        self.assertIn("construction", questions[0])
        self.assertIn("ministry", questions[1])
        self.assertIn("rent", questions[2])
        self.assertIn("budget", questions[3])
        self.assertIn("spelling", questions[4])
        # The unit-difference recipe must filter to the SGD/month collection
        # and not the unfiltered tender view that mixes units.
        _, pairs = parse_fragment(self.deep_link(self.recipes[2][2]))
        self.assertEqual(pairs.get("kind"), "tender")
        self.assertEqual(pairs.get("cat"), "State property")


class PlaybookDocTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = read(PLAYBOOK_PATH)
        cls.flat = re.sub(r"\s+", " ", cls.raw)
        cls.readme = read(README_PATH)
        cls.architecture = read(ARCHITECTURE_PATH)

    def test_states_the_dated_archive_and_not_live_data(self):
        for phrase in ("dated archive", "not live data", "2027-01-01",
                       "`data/2027-01-01`"):
            self.assertIn(phrase, self.flat, phrase)

    def test_warns_that_units_are_mixed(self):
        for phrase in ("mixes units", "SGD/month", "monthly rent", "sale price",
                       "no state-land sale rows"):
            self.assertIn(phrase, self.flat, phrase)

    def test_links_every_hash_key_vocabulary_from_the_docs(self):
        for key in ("q", "kind", "agency", "cat", "fresh", "dfrom", "dto",
                    "vmin", "vmax", "sort", "page"):
            self.assertIn("`%s`" % key, self.flat, key)

    def test_readme_links_the_playbook_from_intro_and_open_it(self):
        self.assertGreaterEqual(self.readme.count(README_LINK), 2)
        sections = dict(h2_sections(self.readme))
        intro = self.readme.split("\n## ", 1)[0]
        self.assertIn(README_LINK, intro, "intro does not link the playbook")
        self.assertIn("Open it", sections)
        self.assertIn(README_LINK, sections["Open it"],
                      "'Open it' section does not link the playbook")

    def test_architecture_lists_the_playbook(self):
        self.assertIn("PLAYBOOK.md", self.architecture)

    def test_every_relative_link_resolves(self):
        for target in re.findall(r"\]\(([^)\s]+)\)", self.raw):
            if "://" in target or target.startswith(("mailto:", "#")):
                continue
            file_part = target.split("#")[0]
            if not file_part:
                continue
            resolved = os.path.normpath(os.path.join(os.path.dirname(PLAYBOOK_PATH), file_part))
            self.assertTrue(os.path.exists(resolved), "broken link %s" % target)


if __name__ == "__main__":
    unittest.main()
