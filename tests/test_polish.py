"""Polish stage tests (stage 5): design system, theme, accessibility, contrast, escaping.

These run offline against the repository. They prove the design decisions
instead of trusting them:

* the Kytosyn design-system copies under ``templates/kytosyn/`` match the
  sha256 manifest written by ``sync_design.py`` (tokens 1.3.0, WOFF2 subset
  only, no upstream TTFs) and the shared originals are untouched;
* the page's single ``<style>`` block is exactly tokens + components + the
  product stylesheet, with the five WOFF2 faces embedded as data: URIs and no
  external resource;
* the product stylesheet has zero colour literals and every ``var(--kyt-*)``
  and ``kyt-*`` class it uses resolves;
* light/dark follow ``prefers-color-scheme`` with dark as the default and no
  manual toggle or ``data-theme`` attribute;
* WCAG 2.2 contrast for body text, control borders, focus rings and badge text
  on its translucent soft fill over every background a row can sit on;
* labelled controls, ``aria-live`` result count, scoped headers, caption,
  visible focus, reduced motion and touch targets;
* dataset-derived strings (agency/category lists and the format tag) are
  escaped or resolved through a fixed lookup, never interpolated raw.
"""
from __future__ import annotations

import base64
import json
import os
import re
import unittest

import sync_design
from tests import helpers
from tests.helpers import build

ROOT = helpers.ROOT
DESIGN = os.path.join(ROOT, "templates", "kytosyn")
TOKENS_CSS = os.path.join(DESIGN, "tokens.css")
COMPONENTS_CSS = os.path.join(DESIGN, "kytosyn-components.css")
TOKENS_JSON = os.path.join(DESIGN, "tokens.json")
MANIFEST = os.path.join(DESIGN, "MANIFEST.json")
FONTS = os.path.join(DESIGN, "fonts")
PRODUCT_CSS = os.path.join(ROOT, "templates", "explorer.css")
TEMPLATE = os.path.join(ROOT, "templates", "explorer.html")
INDEX = helpers.INDEX_PATH

HEX = re.compile(r"#[0-9a-fA-F]{3,8}\b")
COLOUR_FN = re.compile(r"\b(?:rgba?|hsla?)\s*\(")


def read(path: str) -> str:
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def css_rules(css: str) -> list[tuple[list[str], str]]:
    """Parse ``selector { declarations }`` pairs after stripping comments.

    Selector lists are split on commas so a lookup cannot miss a grouped rule.
    """
    rules: list[tuple[list[str], str]] = []
    for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", strip_comments(css)):
        selectors = [s.strip() for s in match.group(1).split(",") if s.strip()]
        rules.append((selectors, match.group(2)))
    return rules


def declarations_for(css: str, selector: str) -> str:
    """Concatenated declarations of every rule whose selector list contains ``selector``."""
    parts = []
    for selectors, body in css_rules(css):
        if selector in selectors:
            parts.append(body)
    return "\n".join(parts)


def defined_classes(css: str) -> set[str]:
    classes: set[str] = set()
    for selectors, _ in css_rules(css):
        for sel in selectors:
            classes.update(re.findall(r"\.(kyt-[a-z0-9_-]+)", sel))
    return classes


def used_classes(text: str) -> set[str]:
    found = re.findall(r"(?<![-\w])(kyt-[a-z0-9_-]+)", text)
    return set(found)


# ---------------------------------------------------------------------------
# Colour maths (WCAG 2.2 relative luminance)


def hex_to_rgb(value: str) -> tuple[int, int, int]:
    value = value.strip().lstrip("#")
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def _channel(value: int) -> float:
    srgb = value / 255.0
    return srgb / 12.92 if srgb <= 0.04045 else ((srgb + 0.055) / 1.055) ** 2.4


def luminance(value: str) -> float:
    r, g, b = hex_to_rgb(value)
    return 0.2126 * _channel(r) + 0.7152 * _channel(g) + 0.0722 * _channel(b)


def contrast(fg: str, bg: str) -> float:
    light, dark = sorted((luminance(fg), luminance(bg)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def opaque(value: str, over: str) -> str:
    """Composite a translucent rgba() token over a solid hex background."""
    value = value.strip()
    if not (value.startswith("rgba(") or value.startswith("hsla(")):
        return value
    inner = value[value.index("(") + 1:value.index(")")].replace("/", " ").replace(",", " ").split()
    r, g, b = (int(float(part)) for part in inner[:3])
    alpha = float(inner[3]) if len(inner) > 3 else 1.0
    br, bg_, bb = hex_to_rgb(over)
    mix = lambda a, b: round(a * alpha + b * (1 - alpha))  # noqa: E731
    return "#%02x%02x%02x" % (mix(r, br), mix(g, bg_), mix(b, bb))


class DesignSystemCopyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = json.loads(read(MANIFEST))
        cls.tokens_css = read(TOKENS_CSS)
        cls.components_css = read(COMPONENTS_CSS)
        cls.tokens = json.loads(read(TOKENS_JSON))

    def test_manifest_records_the_design_system_version(self):
        self.assertEqual(self.manifest["tokens_version"], "1.3.0")
        self.assertEqual(self.tokens["meta"]["version"], "1.3.0")
        self.assertRegex(self.manifest["design_system_commit"], r"^[0-9a-f]{40}$")
        self.assertIn("v1.3.0", self.tokens_css.splitlines()[0])
        self.assertIn("v1.3.0", self.components_css.splitlines()[0])

    def test_copied_files_match_the_manifest(self):
        files = self.manifest["files"]
        for required in ("tokens.css", "kytosyn-components.css", "tokens.json",
                         "fonts/FiraSans-Regular.woff2", "fonts/FiraSans-Medium.woff2",
                         "fonts/FiraSans-SemiBold.woff2", "fonts/FiraSans-Bold.woff2",
                         "fonts/FiraCode[wght].woff2", "fonts/OFL.txt", "fonts/FiraCode-OFL.txt"):
            self.assertIn(required, files)
        for rel, entry in files.items():
            path = os.path.join(DESIGN, *rel.split("/"))
            self.assertTrue(os.path.isfile(path), rel)
            self.assertEqual(helpers.sha256(helpers.read_bytes(path)), entry["sha256"], rel)
            self.assertEqual(entry["sha256"], entry["source_sha256"], rel)
        on_disk = sorted(
            os.path.relpath(os.path.join(dirpath, name), DESIGN).replace(os.sep, "/")
            for dirpath, _, names in os.walk(DESIGN) for name in names
            if name != "MANIFEST.json"
        )
        self.assertEqual(on_disk, sorted(files))

    def test_only_the_woff2_subset_is_copied_not_the_ttfs(self):
        self.assertFalse([n for n in os.listdir(FONTS) if n.lower().endswith((".ttf", ".otf"))])
        woff2 = sorted(n for n in os.listdir(FONTS) if n.endswith(".woff2"))
        self.assertEqual(len(woff2), 5)
        self.assertLess(sum(os.path.getsize(os.path.join(FONTS, n)) for n in woff2), 300_000)
        self.assertNotIn("build_subset.py", os.listdir(FONTS))

    def test_sync_design_check_passes(self):
        self.assertEqual(helpers.quiet(sync_design.main, ["--check"]), 0)

    @unittest.skipUnless(os.path.isdir(sync_design.DESIGN_SYSTEM),
                         "shared design system not present on this host")
    def test_shared_originals_are_untouched_and_copies_are_verbatim(self):
        self.assertEqual(helpers.quiet(sync_design.main, ["--verify-src"]), 0)
        for rel, entry in self.manifest["files"].items():
            original = sync_design.DESIGN_SYSTEM / entry["source"]
            copy = os.path.join(DESIGN, *rel.split("/"))
            self.assertEqual(helpers.read_bytes(str(original)), helpers.read_bytes(copy), rel)

    def test_secondary_button_uses_the_control_border_token(self):
        # v1.2 design-system decision: --kyt-btn--secondary uses --kyt-border-control.
        decls = declarations_for(self.components_css, ".kyt-btn--secondary")
        self.assertIn("border-color: var(--kyt-border-control)", decls)
        self.assertNotIn("--kyt-border-strong", decls)
        # border-strong stays an emphasis border, never a control boundary
        for selector in (".kyt-btn--secondary", ".kyt-input", ".kyt-select"):
            self.assertNotIn("--kyt-border-strong",
                             declarations_for(self.components_css, selector), selector)


class EmbeddedStyleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = read(INDEX)
        cls.template = read(TEMPLATE)
        cls.product_css = read(PRODUCT_CSS)
        cls.tokens_css = read(TOKENS_CSS)
        cls.components_css = read(COMPONENTS_CSS)
        cls.style = cls.html.split("<style>", 1)[1].split("</style>", 1)[0]

    def test_style_block_is_exactly_tokens_components_and_product_css(self):
        self.assertEqual(self.style, "\n" + build.build_style() + "\n")

    def test_fonts_are_embedded_as_woff2_data_uris_matching_the_copied_files(self):
        self.assertEqual(self.style.count("data:font/woff2;base64,"), 5)
        self.assertNotIn("./brand/fonts/", self.style)
        self.assertNotIn(".ttf", self.style)
        embedded = []
        for match in re.finditer(r'url\("data:font/woff2;base64,([A-Za-z0-9+/=]+)"\)', self.style):
            embedded.append(helpers.sha256(base64.b64decode(match.group(1))))
        on_disk = sorted(
            helpers.sha256(helpers.read_bytes(os.path.join(FONTS, name)))
            for name in os.listdir(FONTS) if name.endswith(".woff2")
        )
        self.assertEqual(sorted(embedded), on_disk)
        # every face declared by tokens.css is embedded exactly once
        faces = re.findall(r'@font-face\s*\{[^}]*font-family:\s*"([^"]+)"[^}]*font-weight:\s*([^;]+);', self.style)
        self.assertEqual(len(faces), 5)
        self.assertEqual({name for name, _ in faces}, {"Fira Sans", "Fira Code"})

    def test_style_has_no_external_resources(self):
        self.assertNotIn("@import", self.style)
        self.assertNotRegex(self.style, r"url\(\s*['\"]?https?://")
        self.assertNotRegex(self.style, r"url\(\s*['\"]?//")

    def test_product_stylesheet_has_no_colour_literals(self):
        self.assertIsNone(HEX.search(self.product_css), sorted(set(HEX.findall(self.product_css))))
        self.assertIsNone(COLOUR_FN.search(self.product_css), COLOUR_FN.findall(self.product_css))
        self.assertNotIn("gradient", self.product_css)

    def test_every_token_used_is_defined_and_every_kyt_class_used_exists(self):
        tokens_defined = set(re.findall(r"(--kyt-[a-z0-9-]+)\s*:", self.tokens_css))
        used_vars = set(re.findall(r"var\((--kyt-[a-z0-9-]+)\)", strip_comments(self.product_css)))
        self.assertTrue(used_vars)
        self.assertEqual(used_vars - tokens_defined, set())
        # every kyt-* class named in the template or the product CSS is defined
        # in the shared components or the product stylesheet
        defined = defined_classes(self.components_css) | defined_classes(self.product_css)
        used = used_classes(self.template) | used_classes(self.product_css)
        self.assertEqual(used - defined, set())

    def test_page_uses_design_tokens_for_root_typography_and_background(self):
        self.assertIn('<body class="kyt-root sgd-shell">', self.html)
        self.assertIn(".kyt-root", self.components_css)
        self.assertIn("font-family: var(--kyt-font-sans)", declarations_for(self.components_css, ".kyt-root, body.kyt-root")
                      or declarations_for(self.components_css, ".kyt-root"))


class ThemeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = read(INDEX)
        cls.template = read(TEMPLATE)
        cls.tokens_css = read(TOKENS_CSS)

    def test_dark_is_the_unconditional_default_and_light_follows_the_device(self):
        self.assertIn(':root,\n[data-theme="dark"] {', self.tokens_css)
        self.assertIn("color-scheme: dark;", self.tokens_css)
        self.assertIn("--kyt-bg: #0c0f12;", self.tokens_css)
        self.assertIn("@media (prefers-color-scheme: light)", self.tokens_css)
        self.assertIn(":root:not([data-theme])", self.tokens_css)
        light_match = re.search(r"@media \(prefers-color-scheme: light\)\s*\{(.*)", self.tokens_css, re.S)
        self.assertIsNotNone(light_match)
        block = light_match.group(1)
        self.assertIn("color-scheme: light;", block)
        self.assertIn("--kyt-bg: #f4f6f7;", block)
        # dark is not a media query: it is the default with no device preference
        self.assertNotIn("prefers-color-scheme: dark", self.tokens_css)

    def test_no_manual_toggle_and_no_data_theme_attribute(self):
        self.assertIn('<html lang="en">', self.template)
        self.assertNotIn("data-theme", self.template)
        self.assertNotIn("setAttribute(\"data-theme\"", self.template)
        self.assertNotRegex(self.template, r"<button[^>]*>\s*(Dark|Light|Theme)")
        self.assertNotRegex(self.template, r"<input[^>]*type=\"checkbox\"[^>]*theme")

    def test_theme_color_meta_matches_the_dark_base(self):
        self.assertIn('<meta name="theme-color" content="#0c0f12">', self.html)
        self.assertIn('<meta name="color-scheme" content="dark light">', self.html)
        self.assertIn("--kyt-bg: #0c0f12;", self.tokens_css)

    def test_head_carries_description_open_graph_and_inline_favicon(self):
        self.assertRegex(self.html, r'<meta name="description" content="[^"]{40,}">')
        self.assertRegex(self.html, r'<meta property="og:title" content="[^"]*snapshot 2027-01-01">')
        self.assertIn('<meta property="og:type" content="website">', self.html)
        self.assertRegex(self.html, r'<meta property="og:description" content="[^"]{40,}">')
        self.assertRegex(self.html, r'<link rel="icon" type="image/svg\+xml" href="data:image/svg\+xml,[^"]+">')


class ContrastTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = json.loads(read(TOKENS_JSON))
        cls.themes = {
            name: {k: (v["$value"] if isinstance(v, dict) else v) for k, v in raw["theme"][name].items()}
            for name in ("dark", "light")
        }

    def test_body_text_pairs_meet_wcag_aa(self):
        pairs = [
            ("text", "bg"), ("text", "surface"), ("text", "surface-raised"),
            ("text-secondary", "bg"), ("text-secondary", "surface"), ("text-secondary", "surface-raised"),
            ("text-muted", "bg"), ("text-muted", "surface"), ("text-muted", "surface-raised"),
            ("accent-text", "bg"), ("accent-text", "surface"),
            ("on-accent", "accent"),
        ]
        for theme_name, theme in self.themes.items():
            for fg, bg in pairs:
                ratio = contrast(theme[fg], theme[bg])
                self.assertGreaterEqual(ratio, 4.5, "%s: %s on %s = %.2f:1" % (theme_name, fg, bg, ratio))

    def test_badge_text_on_translucent_soft_fill_meets_wcag_aa(self):
        # The tightest pair in the system: tinted text on its own translucent fill.
        # Rows can sit on the page background, on a card surface or on the hover
        # surface, so every one of those is measured.
        badges = [
            ("accent-text", "accent-soft"), ("success", "success-soft"),
            ("warning", "warning-soft"), ("error", "error-soft"), ("info", "info-soft"),
        ]
        for theme_name, theme in self.themes.items():
            for role, soft in badges:
                for over in ("bg", "surface", "surface-raised"):
                    ratio = contrast(theme[role], opaque(theme[soft], theme[over]))
                    self.assertGreaterEqual(
                        ratio, 4.5,
                        "%s: badge %s on %s over %s = %.2f:1" % (theme_name, role, soft, over, ratio))

    def test_control_borders_and_focus_rings_meet_wcag_non_text(self):
        for theme_name, theme in self.themes.items():
            for role in ("border-control", "focus"):
                for over in ("bg", "surface"):
                    ratio = contrast(theme[role], theme[over])
                    self.assertGreaterEqual(ratio, 3.0,
                                            "%s: %s on %s = %.2f:1" % (theme_name, role, over, ratio))
            # border-strong is an emphasis border by design, not a control boundary
            self.assertNotIn("border-strong", declarations_for(read(COMPONENTS_CSS), ".kyt-input"))

    def test_theme_bases(self):
        self.assertEqual(self.themes["dark"]["bg"].lower(), "#0c0f12")
        self.assertEqual(self.themes["light"]["bg"].lower(), "#f4f6f7")
        # the light theme uses the deep accent text colour, not gold #D4AF37
        self.assertNotEqual(self.themes["light"]["accent-text"].lower(), "#d4af37")
        self.assertEqual(self.themes["light"]["border-control"].lower(), "#6f7c84")


class AccessibilityMarkupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template = read(TEMPLATE)
        cls.html = read(INDEX)
        cls.components_css = read(COMPONENTS_CSS)
        cls.product_css = read(PRODUCT_CSS)

    def test_every_form_control_has_a_label_for(self):
        control_ids = re.findall(r'<(?:input|select) id="([a-z]+)"', self.template)
        self.assertEqual(control_ids, ["q", "kind", "agency", "cat", "fresh", "sort",
                                       "dfrom", "dto", "vmin", "vmax"])
        for cid in control_ids:
            self.assertRegex(self.template, r'<label class="kyt-label" for="%s">[^<]+</label>' % cid,
                             "control #%s has no <label for>" % cid)

    def test_results_count_is_a_polite_live_region(self):
        self.assertRegex(
            self.template,
            r'<div class="stats" id="stats" role="status" aria-live="polite" aria-atomic="true"></div>')

    def test_table_has_caption_scoped_headers_and_a_wrapper(self):
        self.assertIn("<caption", self.template)
        self.assertEqual(len(re.findall(r'<th scope="col">', self.template)), 6)
        self.assertIn('class="kyt-table-wrap sgd-table-wrap"', self.template)
        self.assertIn('class="kyt-table kyt-table--compact sgd-table"', self.template)

    def test_pager_buttons_have_text_and_a_nav_landmark(self):
        self.assertIn('<nav class="pager" aria-label="Result pages">', self.template)
        self.assertRegex(self.template, r'<button id="prev"[^>]*class="kyt-btn kyt-btn--secondary kyt-btn--sm">← Prev</button>')
        self.assertRegex(self.template, r'<button id="next"[^>]*class="kyt-btn kyt-btn--secondary kyt-btn--sm">Next →</button>')

    def test_focus_is_visible_reduced_motion_and_touch_targets_are_respected(self):
        focus = declarations_for(self.components_css, ".kyt-root :focus-visible")
        self.assertIn("outline: 2px solid var(--kyt-focus)", focus)
        inputs = declarations_for(self.components_css, ".kyt-input:focus")
        self.assertIn("border-color: var(--kyt-focus)", inputs)
        self.assertIn("prefers-reduced-motion", self.components_css)
        self.assertIn("pointer: coarse", self.components_css)
        self.assertIn("--kyt-size-touch-min", self.components_css)

    def test_noscript_fallback_and_document_language(self):
        self.assertIn("<noscript>", self.template)
        self.assertIn("needs JavaScript", self.template)
        self.assertIn('<html lang="en">', self.template)

    def test_numbers_use_the_numeric_font_and_tabular_figures(self):
        self.assertIn('class="val kyt-table__num"', self.template)
        self.assertIn('class="date sgd-date"', self.template)
        self.assertIn(".val { font-family: var(--kyt-font-numeric); font-variant-numeric: tabular-nums; }",
                      self.product_css)
        self.assertIn(".sgd-date { font-family: var(--kyt-font-numeric); font-variant-numeric: tabular-nums; }",
                      self.product_css)
        # Fira Code is only for code, never for numbers
        self.assertNotRegex(self.product_css, r"\.(val|date|stat)[^{]*\{[^}]*--kyt-font-mono")


class EscapingHardeningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template = read(TEMPLATE)

    def test_option_lists_are_built_with_text_content_never_inner_html(self):
        for line in ("o.textContent = a;", 'o.textContent = c + " (" +',
                     'o.textContent = KIND_LABEL[k] + " (" +'):
            self.assertIn(line, self.template)
        self.assertIn('var o = document.createElement("option");', self.template)
        self.assertIn("$(\"agency\").appendChild(o);", self.template)
        self.assertIn("$(\"cat\").appendChild(o);", self.template)

    def test_format_tag_class_comes_from_a_fixed_lookup_and_text_is_escaped(self):
        self.assertIn("var FMT_BADGE = {", self.template)
        self.assertIn("var badge = FMT_BADGE[r.cat] || \"kyt-badge--plain\";", self.template)
        self.assertIn("esc(r.cat)", self.template)
        self.assertNotRegex(self.template, r'" k-" \+ r\.cat')
        self.assertNotRegex(self.template, r'class="[^"]*" \+ r\.cat')

    def test_every_inner_html_write_goes_through_escaped_cells_or_fixed_markup(self):
        self.assertEqual(len(re.findall(r"innerHTML\s*=", self.template)), 2)
        rows_write = self.template.split('$("rows").innerHTML', 1)[1].split('$("stats").innerHTML', 1)[0]
        stats_write = self.template.split('$("stats").innerHTML', 1)[1].split("if (out.length)", 1)[0]
        self.assertIn("titleCell(r)", rows_write)
        self.assertIn("esc(KIND_LABEL[r.kind] || r.kind)", rows_write)
        self.assertIn("catCell(r)", rows_write)
        self.assertIn("ageLabel(r.age, r.updated)", rows_write)
        self.assertIn("esc(r.agency)", rows_write)
        # the stats write only interpolates numbers and fixed labels
        self.assertNotIn("r.title", stats_write)
        self.assertNotIn("r.agency", stats_write)
        self.assertNotIn("out[i]", stats_write)
        # description and record sub-lines are escaped
        self.assertIn("esc(shown)", self.template)
        self.assertIn("esc(r.desc)", self.template)
        self.assertIn("bits.map(esc).join", self.template)
        self.assertIn("META.snapshot", self.template)

    def test_esc_helper_covers_markup_quotes(self):
        self.assertIn('String(s == null ? "" : s).replace(/[&<>"]/g', self.template)
        for entity in ("&amp;", "&lt;", "&gt;", "&quot;"):
            self.assertIn(entity, self.template)


class FreshnessAndDescriptionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template = read(TEMPLATE)
        cls.html = read(INDEX)
        cls.payload = helpers.extract_payload(cls.html)

    def test_freshness_buckets_match_the_readme_age_table(self):
        block = re.search(r"var FRESH = \[(.*?)\];", self.template, re.S).group(1)
        keys = re.findall(r'key: "([a-z]+)"', block)
        self.assertEqual(keys, ["fresh", "recent", "aging", "old", "stale"])
        maxes = re.findall(r"max: (\d+|Infinity)", block)
        self.assertEqual(maxes, ["30", "90", "365", "730", "Infinity"])
        self.assertIn("if (age <= FRESH[i].max) return FRESH[i].key;", self.template)
        # the Python reference used by the tests agrees at every boundary
        self.assertEqual([helpers.fresh_bucket(a) for a in (None, 0, 30, 31, 90, 91, 365, 366, 730, 731)],
                         ["", "fresh", "fresh", "recent", "recent", "aging", "aging", "old", "old", "stale"])

    def test_freshness_filter_control_and_summary_strip_exist(self):
        self.assertIn('<select id="fresh" class="kyt-select"><option value="">Any freshness</option></select>',
                      self.template)
        self.assertIn('<div class="sgd-fresh" id="freshness" role="group" aria-label="Dataset freshness at the snapshot date"></div>',
                      self.template)
        self.assertIn("FRESH_COUNTS[b.key]", self.template)
        self.assertIn('fresh: $("fresh").value', self.template)
        self.assertIn("if (f.fresh && r.fresh !== f.fresh) continue;", self.template)

    def test_age_badge_carries_text_and_a_title(self):
        self.assertIn('var tip = a == null ? "Update date unknown"', self.template)
        self.assertIn('" days before the " + META.snapshot + " snapshot)"', self.template)
        self.assertIn('">" + a + "d</span>"', self.template)
        for cls in ("a-ok", "a-warn", "a-bad", "a-none"):
            self.assertIn(".%s" % cls, read(PRODUCT_CSS))

    def test_description_is_embedded_displayed_and_searched(self):
        rows = self.payload["D"]
        self.assertEqual(len(rows[0]), 10)
        self.assertTrue(any(row[9] for row in rows))
        self.assertIn("desc: d[9] || \"\"", self.template)
        self.assertIn("r.hay = [r.title, r.agency, r.cat, r.party, r.ref, r.note, r.desc]", self.template)
        self.assertIn("sgd-desc", self.template)
        shown = [row[9] for row in rows if len(row[9]) > 280]
        self.assertTrue(shown, "expected at least one description longer than the display clamp")
        self.assertIn("r.desc.length > 280 ? r.desc.slice(0, 279)", self.template)

    def test_coverage_dates_are_still_rendered(self):
        self.assertIn("coverage ' + esc((r.covStart || \"?\").slice(0, 10))", self.template)


def js_body(source: str, name: str, args: str = "") -> str:
    """Body of a top-level ``function <name>(<args>) { ... }`` in the template."""
    match = re.search(r"function %s\(%s\) \{(.*?)\n  \}" % (re.escape(name), re.escape(args)), source, re.S)
    if not match:
        raise AssertionError("function %s(%s) not found in templates/explorer.html" % (name, args))
    return match.group(1)


class EmptyStateRecoveryTests(unittest.TestCase):
    """Empty-state recovery: a zero-result view can be reset in one click.

    The built page carries the control markup and the reset handler; the
    empty row is assembled with DOM APIs and ``textContent`` (never
    ``innerHTML``); the hash is cleared through the one ``writeHash("replace")``
    path; the reset is announced through the live ``#stats`` region.
    """

    @classmethod
    def setUpClass(cls):
        cls.template = read(TEMPLATE)
        cls.html = read(INDEX)
        cls.product_css = read(PRODUCT_CSS)
        cls.readme = read(os.path.join(ROOT, "README.md"))
        cls.architecture = read(os.path.join(ROOT, "docs", "ARCHITECTURE.md"))

    def test_built_page_carries_the_reset_control_and_handler(self):
        for line in (
            'msg.textContent = "No records match these filters.";',
            'summary.textContent = "Active: " + active.join(", ");',
            'btn.type = "button";',
            'btn.id = "clearfilters";',
            'btn.className = "kyt-btn kyt-btn--secondary kyt-btn--sm";',
            'btn.textContent = "Clear all filters";',
            'btn.addEventListener("click", clearFilters);',
            "function clearFilters() {",
            "if (!slice.length) renderEmpty();",
        ):
            self.assertIn(line, self.template, line)
            self.assertIn(line, self.html, line)

    def test_empty_state_is_built_with_dom_apis_and_text_content(self):
        body = js_body(self.template, "renderEmpty")
        self.assertNotIn("innerHTML", body)
        self.assertIn("document.createElement(", body)
        self.assertIn("textContent", body)
        self.assertIn("appendChild", body)
        # the message stays its own element so the browser checks can read it
        self.assertIn('td.className = "empty";', body)
        self.assertIn("td.colSpan = 6;", body)
        # no inline colours or style attributes anywhere in the recovery row
        self.assertNotIn("style", body)

    def test_the_control_only_exists_while_a_filter_is_active(self):
        body = js_body(self.template, "renderEmpty")
        self.assertIn("if (active.length) {", body)
        self.assertLess(body.index("if (active.length) {"), body.index("btn.textContent"))
        # the empty row itself only appears when nothing matched
        self.assertIn("if (!slice.length) renderEmpty();", js_body(self.template, "render"))
        # and it is the only place the button is created
        self.assertEqual(self.template.count('btn.id = "clearfilters";'), 1)

    def test_active_filter_summary_names_each_control(self):
        block = re.search(r"var FILTER_LABELS = \[(.*?)\];", self.template, re.S).group(1)
        for key in ("q", "kind", "agency", "cat", "fresh", "dfrom", "dto", "vmin", "vmax"):
            self.assertIn('["%s", ' % key, block, key)
        for label in ("search", "collection", "agency", "category", "freshness",
                      "date from", "date to", "min value", "max value"):
            self.assertIn('"%s"]' % label, block, label)
        body = js_body(self.template, "activeFilters")
        self.assertIn('if (st.sort && st.sort !== DEFAULT_SORT) out.push("sort");', body)

    def test_reset_returns_every_filter_sort_and_page_to_defaults(self):
        body = js_body(self.template, "clearFilters")
        for control in ("q", "kind", "agency", "cat", "fresh", "dfrom", "dto", "vmin", "vmax"):
            self.assertIn('$("%s").value = "";' % control, body, control)
        self.assertIn('$("sort").value = DEFAULT_SORT;', body)
        self.assertIn("rebuild();", body)
        self.assertIn("state.page = 0;", body)
        self.assertIn("render();", body)
        self.assertIn('writeHash("replace");', body)
        self.assertIn('$("q").focus();', body)
        # the hash is cleared through the single writeHash path: one replaceState
        # call in the whole template, so the key list stays defined in one place
        self.assertEqual(self.template.count("h.replaceState("), 1)
        self.assertIn('h.replaceState(null, "", url);', self.template)
        self.assertEqual(len(re.findall(r"HASH_KEYS = \[", self.template)), 1)

    def test_live_stats_region_announces_the_reset_once(self):
        self.assertIn("var cleared = state.cleared;", js_body(self.template, "render"))
        self.assertIn("state.cleared = false;", js_body(self.template, "render"))
        self.assertIn("state.cleared = true;", js_body(self.template, "clearFilters"))
        # the note lives inside the aria-live #stats region, sr-only, so the stat
        # tiles (and their order) are unchanged
        self.assertIn(
            '(cleared ? \'<span class="kyt-sr-only">Filters cleared — \' + out.length.toLocaleString() + " rows</span>" : "") +',
            self.template)
        self.assertRegex(self.template, r'<div class="stats" id="stats" role="status" aria-live="polite" aria-atomic="true"></div>')
        self.assertIn(".kyt-sr-only", read(COMPONENTS_CSS))

    def test_empty_state_styles_use_design_tokens_only(self):
        for selector in (".sgd-empty__line", ".sgd-empty__msg", ".sgd-empty__active"):
            self.assertIn(selector, self.product_css, selector)
        decls = declarations_for(self.product_css, ".sgd-empty__active")
        self.assertIn("color: var(--kyt-text-muted)", decls)
        # the shared component stylesheet carries the secondary button border token
        self.assertIn("border-color: var(--kyt-border-control)",
                      declarations_for(read(COMPONENTS_CSS), ".kyt-btn--secondary"))

    def test_docs_describe_the_empty_state_reset(self):
        readme = re.sub(r"\s+", " ", self.readme)
        arch = re.sub(r"\s+", " ", self.architecture)
        for flat in (readme, arch):
            self.assertIn("Clear all filters", flat)
            self.assertIn("Active: collection, min value", flat)
            self.assertIn("index.html#kind=contract&vmin=2000000000", flat)
            self.assertIn("Filters cleared — ", flat)
            self.assertIn("live `#stats` region", flat)
        self.assertIn("Filters cleared — 26,241 rows", readme)
        self.assertIn("Empty-state reset", arch)


if __name__ == "__main__":
    unittest.main()
