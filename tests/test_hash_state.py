"""URL-hash deep links: static contract tests for the explorer template and docs.

The behavioural side (hash round trips, replaceState on filter input, pushState
on paging, clamping, validation) is exercised against real Chromium by
``tests/ui_browser_check.mjs hash`` (see ``tests/test_ui.py``). These tests pin
the contract in the source:

* the hash keys and their order (``q, kind, agency, parent, cat, fresh, award, dfrom,
  dto, vmin, vmax, sort, page``), the sort vocabulary and the default sort;
* empty and default values are omitted (no sort=date-desc, no page=0, no empty
  keys) so the default view has no hash at all;
* filters and sort rewrite the hash with ``history.replaceState`` (no history
  spam while typing), paging adds entries with ``history.pushState``;
* load, ``hashchange`` and ``popstate`` restore the view from the URL;
* validation: unknown keys ignored, unknown sort falls back to date-desc,
  non-numeric or negative vmin/vmax/page treated as unset (never NaN), and a
  page past the last page clamps to the last page;
* README.md and docs/ARCHITECTURE.md document the hash contract.
"""
from __future__ import annotations

import os
import re
import unittest

from tests import helpers

TEMPLATE = helpers.read_text(helpers.TEMPLATE_PATH)
README = helpers.read_text(os.path.join(helpers.ROOT, "README.md"))
ARCHITECTURE = helpers.read_text(os.path.join(helpers.ROOT, "docs", "ARCHITECTURE.md"))


def collapse(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def js_function(name: str, args: str = "") -> str:
    """Body of a top-level ``function <name>(<args>) { ... }`` in the template."""
    pattern = r"function %s\(%s\) \{(.*?)\n  \}" % (re.escape(name), re.escape(args))
    match = re.search(pattern, TEMPLATE, re.S)
    if not match:
        raise AssertionError("function %s(%s) not found in templates/explorer.html" % (name, args))
    return match.group(1)


def js_list(name: str) -> list:
    match = re.search(r"var %s = \[([^\]]*)\];" % re.escape(name), TEMPLATE)
    if not match:
        raise AssertionError("var %s = [...] not found in templates/explorer.html" % name)
    return re.findall(r'"([^"]+)"', match.group(1))


def listener_block(element_id: str) -> str:
    """Source of the ``$(id).addEventListener("click", function () {...})`` block."""
    pattern = r'\$\("%s"\)\.addEventListener\("click", function \(\) \{(.*?)\n  \}\);' % re.escape(element_id)
    match = re.search(pattern, TEMPLATE, re.S)
    if not match:
        raise AssertionError("click listener for #%s not found in templates/explorer.html" % element_id)
    return match.group(1)


class HashKeyContractTests(unittest.TestCase):
    def test_hash_keys_and_order(self):
        self.assertEqual(js_list("HASH_KEYS"), [
            "q", "kind", "agency", "parent", "cat", "fresh", "award", "dfrom", "dto", "vmin", "vmax", "sort", "page",
        ])
        self.assertEqual(js_list("HASH_KEYS"), helpers.HASH_KEYS)

    def test_sort_vocabulary_matches_the_sort_select(self):
        block = re.search(r'<select id="sort"[^>]*>(.*?)</select>', TEMPLATE, re.S).group(1)
        options = re.findall(r'<option value="([a-z-]+)">', block)
        self.assertEqual(len(options), 6)
        self.assertEqual(js_list("SORTS"), options)
        self.assertEqual(options[0], helpers.HASH_DEFAULT_SORT)

    def test_default_sort_is_date_desc(self):
        match = re.search(r'var DEFAULT_SORT = "([a-z-]+)";', TEMPLATE)
        self.assertIsNotNone(match)
        self.assertEqual(match.group(1), "date-desc")
        self.assertEqual(match.group(1), helpers.HASH_DEFAULT_SORT)

    def test_freshness_keys_come_from_the_fresh_table(self):
        self.assertIn("var FRESH_KEYS = FRESH.map(function (b) { return b.key; });", TEMPLATE)
        for key in ("fresh", "recent", "aging", "old", "stale"):
            self.assertIn('{ key: "%s"' % key, TEMPLATE, key)


class OmissionTests(unittest.TestCase):
    def test_encode_state_omits_defaults_and_empties(self):
        body = js_function("encodeState", "st")
        # default sort is omitted
        self.assertIn("st.sort !== DEFAULT_SORT", body)
        # page 0 is omitted, positive pages only
        self.assertIn("pg > 0", body)
        # empty values are omitted
        self.assertIn('if (v === "") return;', body)
        # every key comes from the fixed HASH_KEYS list, URL-encoded
        self.assertIn("HASH_KEYS.forEach", body)
        self.assertIn('encodeURIComponent(', body)
        self.assertIn('parts.join("&")', body)

    def test_encode_state_never_emits_sort_date_desc_or_page_zero(self):
        # The only way sort/page reach the hash is via the guarded branches.
        body = js_function("encodeState", "st")
        self.assertEqual(len(re.findall(r'parts\.push\("sort=', body)), 1)
        self.assertEqual(len(re.findall(r'parts\.push\("page=', body)), 1)
        self.assertNotIn('parts.push("sort=date-desc', body)


class HistoryBehaviourTests(unittest.TestCase):
    def test_filter_and_sort_changes_reset_the_page_and_replace_the_hash(self):
        body = js_function("apply", "")
        self.assertIn("rebuild();", body)
        self.assertIn("state.page = 0;", body)
        self.assertIn("render();", body)
        self.assertIn('writeHash("replace");', body)
        # every filter/sort control goes through apply (replaceState path)
        self.assertIn('addEventListener("input", apply)', TEMPLATE)
        for control in ("q", "kind", "agency", "parent", "cat", "fresh", "award", "dfrom", "dto", "vmin", "vmax", "sort"):
            self.assertIn('"%s"' % control, re.search(
                r'\["q".*?\]\.forEach\(function \(id\) \{\n    \$\(id\)\.addEventListener\("input", apply\);',
                TEMPLATE, re.S).group(0), control)

    def test_paging_pushes_history_entries(self):
        prev = listener_block("prev")
        nxt = listener_block("next")
        self.assertIn('writeHash("push")', prev)
        self.assertIn('writeHash("push")', nxt)
        self.assertNotIn('writeHash("replace")', prev)
        self.assertNotIn('writeHash("replace")', nxt)
        # Next never steps past the last page
        self.assertIn("Math.ceil(state.rows.length / PAGE_SIZE)", nxt)

    def test_write_hash_maps_modes_to_the_history_api(self):
        body = js_function("writeHash", "mode")
        self.assertIn('mode === "push"', body)
        self.assertIn('h.pushState(', body)
        self.assertIn('h.replaceState(', body)
        self.assertIn("location.pathname + location.search", body)
        # no-op when the URL already carries this exact hash
        self.assertIn("=== location.pathname + location.search + location.hash", body)

    def test_load_hashchange_and_popstate_restore_the_view(self):
        self.assertIn('window.addEventListener("hashchange", syncFromHash);', TEMPLATE)
        self.assertIn('window.addEventListener("popstate", syncFromHash);', TEMPLATE)
        self.assertIn("applyHash(location.hash);", TEMPLATE)
        # the old unconditional apply() at load is gone: the hash drives the view
        self.assertNotIn("\n  apply();\n})();", TEMPLATE)
        sync = js_function("syncFromHash", "")
        self.assertIn("location.hash", sync)
        self.assertIn("applyHash(raw);", sync)

    def test_apply_hash_sets_every_control_rebuilds_and_restores_the_page(self):
        body = js_function("applyHash", "raw")
        for control in ("q", "kind", "agency", "parent", "cat", "fresh", "award", "dfrom", "dto", "vmin", "vmax", "sort"):
            self.assertIn('$("%s").value =' % control, body, control)
        self.assertIn("rebuild();", body)
        self.assertIn("state.page = st.page || 0;", body)
        self.assertIn("render();", body)


class ValidationTests(unittest.TestCase):
    def test_unknown_keys_are_ignored(self):
        body = js_function("decodeState", "raw")
        self.assertIn("if (HASH_KEYS.indexOf(key) === -1) return;", body)
        self.assertIn('part.indexOf("=")', body)

    def test_unknown_sort_falls_back_to_date_desc(self):
        body = js_function("decodeState", "raw")
        self.assertIn("SORTS.indexOf(pair.sort) !== -1 ? pair.sort : DEFAULT_SORT", body)

    def test_enum_filters_are_validated_against_the_page_vocabulary(self):
        body = js_function("decodeState", "raw")
        self.assertIn("KINDS.indexOf(pair.kind) !== -1", body)
        self.assertIn("AG.indexOf(pair.agency) !== -1", body)
        self.assertIn("PARENTS.indexOf(pair.parent) !== -1", body)
        self.assertIn("CAT.indexOf(pair.cat) !== -1", body)
        self.assertIn("FRESH_KEYS.indexOf(pair.fresh) !== -1", body)
        self.assertIn("AWARD_STATES.indexOf(pair.award) !== -1", body)
        self.assertIn(r"/^\d{4}-\d{2}-\d{2}$/.test(pair.dfrom)", body)
        self.assertIn(r"/^\d{4}-\d{2}-\d{2}$/.test(pair.dto)", body)

    def test_numbers_are_finite_and_non_negative_never_nan(self):
        num = js_function("numOrNull", "raw")
        self.assertIn("isFinite(n) && n >= 0 ? n : null", num)
        self.assertNotIn("parseFloat", num)
        # filters() and viewState() both go through the validated readers
        self.assertIn('vmin: numOrNull($("vmin").value)', js_function("filters", ""))
        self.assertIn('vmax: numOrNull($("vmax").value)', js_function("filters", ""))
        self.assertIn('vmin: numValue("vmin")', js_function("viewState", ""))
        self.assertIn('vmax: numValue("vmax")', js_function("viewState", ""))
        # page must be a non-negative integer; anything else is unset
        body = js_function("decodeState", "raw")
        self.assertIn("isFinite(pg) && pg >= 0 && Math.floor(pg) === pg", body)
        # no bare Number(...) reaches a filter without the guard
        self.assertNotIn('vmin: $("vmin").value === "" ? null : Number($("vmin").value)', TEMPLATE)

    def test_page_past_the_last_page_clamps(self):
        render = js_function("render", "")
        self.assertIn("if (state.page >= pages) state.page = pages - 1;", render)
        # paging writes the clamped page (viewState reads state.page after render)
        view = js_function("viewState", "")
        self.assertIn("page: state.page || 0", view)
        self.assertIn("if (state.page > 0) { state.page -= 1; render(); writeHash(\"push\"); }", TEMPLATE)


class HashDocumentationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.readme = collapse(README)
        cls.arch = collapse(ARCHITECTURE)

    def test_readme_documents_the_hash_contract(self):
        flat = self.readme
        self.assertIn("Shareable links", README)
        self.assertIn("location.hash", flat)
        self.assertIn("URL-encoded", flat)
        for key in helpers.HASH_KEYS:
            self.assertIn("`%s`" % key, flat, key)
        self.assertIn("replaceState", flat)
        self.assertIn("pushState", flat)
        self.assertIn("date-desc", flat)
        self.assertIn("clamps", flat.lower())
        self.assertIn("no hash", flat.lower())

    def test_architecture_documents_the_hash_contract(self):
        flat = self.arch
        self.assertIn("Shareable links", ARCHITECTURE)
        self.assertIn("location.hash", flat)
        self.assertIn("URL-encoded", flat)
        for key in helpers.HASH_KEYS:
            self.assertIn("`%s`" % key, flat, key)
        self.assertIn("history.replaceState", flat)
        self.assertIn("history.pushState", flat)
        self.assertIn("history.pushState", ARCHITECTURE)
        self.assertIn("date-desc", flat)
        # validation rules are spelled out
        for phrase in ("unknown keys", "unknown `sort`", "unset", "NaN"):
            self.assertIn(phrase, flat, phrase)

    def test_readme_feature_table_lists_shareable_deep_links(self):
        row = re.search(r"\| Shareable deep links \|[^\n]*\|", README)
        self.assertIsNotNone(row, "README feature table has no Shareable deep links row")
        self.assertIn("✅", row.group(0))


if __name__ == "__main__":
    unittest.main()
