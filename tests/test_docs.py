import hashlib
import json
import math
import posixpath
import re
import shlex
import subprocess
import sys
import tempfile
import tomllib
import unittest
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build  # noqa: E402
import build_docs  # noqa: E402
import check_site  # noqa: E402
from test_components import Tree, classes, unmarked_text  # noqa: E402

FIXTURE = ROOT / "tests" / "docs-fixture"
CSS = ROOT / "src" / "assets" / "css"
PROJECT = {"slug": "finkydeck", "name": "Sample & Co", "repository": "example/sample"}
NESTED = "guide/settings/limits/index.html"
PAGES = ("index.html", NESTED, "404.html")
TASK = "guide/first-task/index.html"
NARROW = "screen and (width < 60em)"
WIDE = "print, (width >= 60em)"


def linear(lightness: float, chroma: float, hue: float) -> list[float]:
    """The linear red, green and blue of an OKLCH colour."""
    a, b = chroma * math.cos(math.radians(hue)), chroma * math.sin(math.radians(hue))
    long = (lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3
    medium = (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3
    short = (lightness - 0.0894841775 * a - 1.2914855480 * b) ** 3
    red = 4.0767416621 * long - 3.3077115913 * medium + 0.2309699292 * short
    green = -1.2684380046 * long + 2.6097574011 * medium - 0.3413193965 * short
    blue = -0.0041960863 * long - 0.7034186147 * medium + 1.7076147010 * short
    return [min(max(value, 0), 1) for value in (red, green, blue)]


def themes(token: str, tokens: str) -> list[list[float]]:
    """A token's linear colour in the light and in the dark theme."""
    colours = re.findall(rf"{token}: light-dark\(oklch\(([^)]+)\), oklch\(([^)]+)\)\);", tokens)[0]
    return [linear(*map(float, colour.split())) for colour in colours]


def encoded(value: float) -> float:
    """A linear channel as sRGB writes it, which is how the browser mixes a colour with what is under it."""
    return 12.92 * value if value <= 0.0031308 else 1.055 * value ** (1 / 2.4) - 0.055


def decoded(value: float) -> float:
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


def over(top: list[float], under: list[float], alpha: float, linear_input: bool = True) -> list[float]:
    """The linear colour of one laid over another with an opacity. Both are linear, or both as sRGB writes them."""
    if linear_input:
        top, under = list(map(encoded, top)), list(map(encoded, under))
    return [decoded(alpha * a + (1 - alpha) * b) for a, b in zip(top, under, strict=True)]


def contrast(one: list[float], other: list[float]) -> float:
    low, high = sorted(sum(w * v for w, v in zip((0.2126, 0.7152, 0.0722), colour, strict=True)) for colour in (one, other))
    return (high + 0.05) / (low + 0.05)


class DocsThemeTest(unittest.TestCase):
    """The fixture docs inside the real site, at the root and under a path with nothing outside it."""

    @classmethod
    def setUpClass(cls) -> None:
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.sites = {"/": Path(folder.name) / "root", "/preview/": Path(folder.name) / "preview"}
        cls.staging = Path(folder.name) / "staging"
        for base, site in cls.sites.items():
            build.build(ROOT / "src", ROOT / "projects.toml", site, base, "https://example.org")
            build_docs.build_docs(PROJECT, "v9.8.7", FIXTURE, site, base, "https://example.org", staging=cls.staging / site.name)

    def page(self, base: str, name: str) -> str:
        return (self.sites[base] / "docs" / "finkydeck" / name).read_text(encoding="utf-8")

    def test_the_site_check_passes_docs_only_beside_their_trusted_pages(self) -> None:
        for base, site in self.sites.items():
            self.assertEqual(check_site.check(site, base, self.staging / site.name), [])
            problems = check_site.check(site, base)
            self.assertTrue(problems, "docs that nothing was compared with do not pass")
            self.assertIn("docs/finkydeck: no trusted build", problems)
            self.assertEqual([p for p in problems if not re.fullmatch(r"docs/.*: (inline script|no trusted build)", p)], [])

    def test_every_page_leads_to_the_hub_the_product_and_the_release(self) -> None:
        for base in self.sites:
            for name in PAGES:
                page = self.page(base, name)
                self.assertIn(f'<a class="finky-logo" href="{base}"', page)
                self.assertIn(f'<a href="{base}#projects">Projects</a>', page)
                self.assertIn(f'<a href="{base}#finkydeck">About Sample &amp; Co</a>', page)
                self.assertIn('<a href="https://github.com/example/sample/tree/v9.8.7">v9.8.7 on GitHub</a>', page)

    def test_nothing_is_loaded_from_another_host(self) -> None:
        for name in PAGES:
            tags = re.findall(r"<(?:link|script|img|source|iframe)\b[^>]*>", self.page("/", name))
            self.assertEqual([tag for tag in tags if "//" in tag and 'rel="canonical"' not in tag], [])

    def test_content_and_guide_navigation_are_in_the_page_itself(self) -> None:
        page = self.page("/preview/", "guide/first-task/index.html")
        for piece in ("<h2 id=", "<h3 id=", "<ol>", "<ul>", "<table>", "<pre>", "sample.png", 'class="admonition warning"'):
            self.assertIn(piece, page)
        for link in ("../..", "../", "././", "../settings/limits/"):
            self.assertIn(f'<a href="{link}" class="md-nav__link', page)

    def test_the_menu_without_scripts_is_a_disclosure_in_the_page_s_flow(self) -> None:
        for name in ("index.html", NESTED):
            page = self.page("/preview/", name)
            menu = re.findall(r'<noscript>\s*<details class="finky-menu">(.*?)</details>\s*</noscript>', page, re.DOTALL)
            self.assertEqual(len(menu), 1)
            self.assertIn("<summary>Menu</summary>", menu[0])
            links = re.findall(r'<a href="([^"]*)"', menu[0])
            targets = [posixpath.normpath(posixpath.join(posixpath.dirname(name), link)) for link in links]
            self.assertEqual(targets, [".", "guide", "guide/first-task", "guide/settings/limits"])
            self.assertLess(page.index('class="md-header'), page.index('class="finky-menu"'))
        styles = (CSS / "docs.css").read_text(encoding="utf-8")
        self.assertRegex(styles, r'\.no-js \.md-sidebar--primary,\s*\.no-js \.md-header__button\[for="__drawer"\] \{\s*display: none;')
        self.assertNotIn("#__drawer", styles)

    def test_the_style_guide_shows_the_menu_with_the_theme_s_own_styles(self) -> None:
        guide = (self.sites["/"] / "styleguide" / "index.html").read_text(encoding="utf-8")
        self.assertRegex(guide, r'<details class="finky-menu[^"]*">\s*<summary>Menu</summary>\s*<nav aria-label=')
        link = '<link rel="stylesheet" href="/assets/css/menu.css">'
        for page in (guide, self.page("/", NESTED)):
            self.assertIn(link, page)
        # The theme alone hides the menu until it is needed, so the style guide shows it.
        self.assertNotIn("display: none", (CSS / "menu.css").read_text(encoding="utf-8"))

    def test_the_sections_of_a_long_page_are_listed_before_it(self) -> None:
        for base in self.sites:
            page = self.page(base, TASK)
            lists = re.findall(r'<details class="finky-menu finky-sections">(.*?)</details>', page, re.DOTALL)
            self.assertEqual(len(lists), 1)
            self.assertIn("<summary>On this page</summary>", lists[0])
            links = re.findall(r'<a href="#([^"]+)">', lists[0])
            self.assertEqual(links, re.findall(r'<h[2-6] id="([^"]+)"', page), "every heading, in the page's order")
            self.assertEqual(lists[0].count("<ul>"), 3, "headings of a lower level are nested")
            self.assertLess(page.index('class="md-header'), page.index("finky-sections"))
            self.assertLess(page.index("finky-sections"), page.index("<article"))

    def test_a_page_without_sections_has_no_control_for_them(self) -> None:
        for name in ("index.html", "404.html"):
            self.assertNotIn("finky-sections", self.page("/", name))

    def test_the_site_s_links_are_inline_where_there_is_room_and_in_a_popover_on_a_phone(self) -> None:
        for base in self.sites:
            for name in PAGES:
                page = self.page(base, name)
                button = re.findall(r'<button type="button" class="finky-open" popovertarget="([^"]+)">(.*?)</button>', page, re.DOTALL)
                self.assertEqual(len(button), 1)
                self.assertRegex(button[0][1], r'<img [^>]*alt="FinkyAgents"[^>]*>\s*v9\.8\.7')
                inline = re.findall(r'<div class="finky-links finky-inline">(.*?)</div>', page, re.DOTALL)
                popover = re.findall(rf'<div class="finky-links" id="{button[0][0]}" popover>(.*?)</div>', page, re.DOTALL)
                self.assertEqual((len(inline), len(popover)), (1, 1))
                for address in (f'href="{base}"', f'href="{base}#projects"', f'href="{base}#finkydeck"', "tree/v9.8.7"):
                    counts = (page.count(address), inline[0].count(address), popover[0].count(address))
                    self.assertEqual(counts, (2, 1, 1), address)

    def media(self, query: str) -> str:
        styles = (CSS / "docs.css").read_text(encoding="utf-8")
        indent, body = re.findall(rf"^( *)@media {re.escape(query)} \{{(\n.*?)^\1\}}$", styles, re.MULTILINE | re.DOTALL)[0]
        return body.replace("\n" + indent, "\n")

    def supports(self, condition: str) -> str:
        styles = (CSS / "docs.css").read_text(encoding="utf-8")
        self.assertIn(f"\n@supports {condition} {{\n", styles)
        return styles.split(f"\n@supports {condition} {{\n")[1].split("\n}\n")[0]

    def test_each_width_shows_one_set_of_the_site_s_links(self) -> None:
        # A popover that is open when the screen widens stays over the page unless it is not shown at all.
        wide = self.media(WIDE)
        self.assertRegex(wide, r"\.finky-bar \.finky-open,\s*\.finky-bar \.finky-links\[popover\],[^{}]*\{\s*display: none;")
        self.assertRegex(wide, r"\.finky-bar \.finky-links \{\s*display: flex;")
        self.assertRegex(self.media(NARROW), r"\.finky-bar \.finky-inline \{\s*display: none;")

    def test_no_width_shows_both_sets_of_the_site_s_links(self) -> None:
        # Zoom gives widths between whole pixels, so the two queries have to meet with nothing between.
        styles = (CSS / "docs.css").read_text(encoding="utf-8")
        queries = [query for query in re.findall(r"@media ([^{]+) \{", styles) if "em)" in query and "76." not in query]
        self.assertEqual((queries[0], set(queries)), (WIDE, {WIDE, NARROW}))

    def test_a_phone_gets_the_popover_s_layout_only_where_there_are_popovers(self) -> None:
        # A browser without them draws the popover as a plain box, and its button does nothing.
        self.assertIn(f"@media {NARROW} {{", self.supports("selector(:popover-open)"))
        fallback = self.supports("not selector(:popover-open)")
        self.assertRegex(
            fallback,
            r"\.finky-bar \.finky-open,\s*\.finky-bar \.finky-links\[popover\],\s*\.finky-top > \.md-top \{\s*display: none;",
        )
        self.assertRegex(fallback, r"\.finky-bar \.finky-links \{\s*display: flex;\s*flex-wrap: wrap;")
        # The section list is there, so the renderer's floating button for the same is not.
        self.assertRegex(fallback, r"@media screen and \(width < 60em\) \{\s*\.md-sidebar--secondary \{\s*display: none;")

    def test_the_popover_ends_inside_the_screen_and_scrolls(self) -> None:
        # On a short or zoomed screen the last link would be below it, and the page does not move the box.
        box = re.findall(r"\n  \.finky-links \{([^{}]*)\}", self.media(NARROW))
        self.assertEqual(len(box), 1)
        top = re.findall(r"inset: ([\d.]+)rem ", box[0])[0]
        self.assertRegex(box[0], rf"max-height: calc\(100% - {top}rem - [\d.]+rem\);")
        self.assertIn("overflow-y: auto;", box[0])
        # The room that the header's row gives back would keep a link scrolled out of the box.
        self.assertRegex(self.media(NARROW), r"\.finky-top \.finky-links a \{\s*scroll-margin-top: 0;")

    def test_the_popover_does_not_cover_what_the_keyboard_has_moved_to(self) -> None:
        # A popover stays open when the Tab key leaves it, over whatever is below the header. It cannot
        # be seen or hit while the keyboard's focus is outside the bar, and its links stay in the Tab order.
        self.assertRegex(
            self.media(NARROW),
            r":root:has\(:focus-visible\):not\(:has\(\.finky-bar :focus-visible\)\) \.finky-links\[popover\] \{\s*opacity: 0;\s*pointer-events: none;\s*\}",
        )

    def test_back_to_top_is_reached_from_the_row_at_the_top_of_a_phone(self) -> None:
        for name in (NESTED, TASK):
            page = self.page("/", name)
            header, rest = page.split('<div class="md-container"')
            self.assertEqual((header.count('data-md-component="top"'), rest.count('data-md-component="top"')), (1, 1))
            self.assertLess(header.index('class="finky-top"'), header.index('data-md-component="top"'))
        self.assertRegex(self.media(NARROW), r"\.md-main > \.md-top \{\s*display: none;")
        self.assertRegex(self.media(WIDE), r"\.finky-top > \.md-top[^{}]*\{\s*display: none;")
        # Without scripts it would only be an unseen stop for the Tab key in that row.
        self.assertRegex((CSS / "docs.css").read_text(encoding="utf-8"), r"\.no-js \.finky-top > \.md-top \{\s*display: none;")

    def test_the_tab_key_passes_the_way_back_to_the_top_while_it_is_not_shown(self) -> None:
        # The renderer only makes the hidden button transparent, so it would still take the focus.
        self.assertRegex(self.media(NARROW), r"\.finky-top > \.md-top\[hidden\] \{\s*visibility: hidden;")

    def test_focus_in_the_header_row_leaves_the_page_where_it_is(self) -> None:
        # The room kept for the row must not apply to what is in it, or the browser scrolls to the top.
        styles = (CSS / "docs.css").read_text(encoding="utf-8")
        padding = re.findall(r"scroll-padding-top: ([\d.]+rem);", styles)
        self.assertEqual(len(padding), 1)
        self.assertIn(f".finky-top * {{\n    scroll-margin-top: -{padding[0]};", self.media(NARROW))

    def test_a_phone_has_one_header_row_that_stays_at_the_top(self) -> None:
        narrow = self.media(NARROW)
        row = re.findall(r"\n  \.finky-top \{([^{}]*)\}", narrow)
        self.assertEqual(len(row), 1)
        for declaration in ("position: sticky;", "top: 0;", "display: flex;"):
            self.assertIn(declaration, row[0])
        self.assertNotRegex(row[0], r"flex-(?:direction|wrap|flow)")
        self.assertRegex(narrow, r"\.finky-top \.md-header \{\s*position: static;\s*flex: 1;\s*min-width: 0;")
        self.assertRegex(narrow, r"\.finky-bar \{\s*order: 1;\s*align-self: center;\s*width: auto;")

    def test_the_site_s_links_and_the_renderer_s_header_are_in_the_row_that_stays(self) -> None:
        for name in (*PAGES, TASK):
            rows = [part for part in Tree(self.page("/", name)).root.iter() if "finky-top" in classes(part)]
            self.assertEqual(len(rows), 1, name)
            parts = [kind for child in rows[0] for kind in classes(child) if kind in ("finky-bar", "md-header")]
            self.assertEqual(parts, ["finky-bar", "md-header"], name)

    def test_no_control_floats_over_the_text_on_a_narrow_screen(self) -> None:
        styles = (CSS / "docs.css").read_text(encoding="utf-8")
        narrow = self.media(NARROW)
        self.assertRegex(narrow, r"\.md-sidebar--secondary \{\s*display: none;")
        # The way back to the top is in the row that stays at the top, beside the guide menu.
        self.assertRegex(narrow, r"\.md-top \{\s*top: [\d.]+rem !important;\s*bottom: auto;")
        self.assertRegex(styles, r"scroll-padding-top: [\d.]+rem;")

    def test_the_style_guide_shows_the_section_list_and_the_site_s_links(self) -> None:
        guide = (self.sites["/"] / "styleguide" / "index.html").read_text(encoding="utf-8")
        self.assertRegex(guide, r'<details class="finky-menu">\s*<summary>On this page</summary>')
        target = re.findall(r'class="finky-open" popovertarget="([^"]+)"', guide)
        self.assertEqual(len(target), 1)
        self.assertIn(f'<div class="finky-links" id="{target[0]}" popover>', guide)

    def test_the_style_guide_s_new_samples_wait_for_approved_wording(self) -> None:
        guide = Tree((self.sites["/"] / "styleguide" / "index.html").read_text(encoding="utf-8")).root
        lists = [part for part in guide.iter("details") if "On this page" in unmarked_text(part)]
        links = [part for part in guide.iter("div") if part.get("id") == "sample-links"]
        self.assertEqual((len(lists), len(links)), (1, 1))
        # "On this page" is the renderer's own title of the list.
        self.assertEqual(unmarked_text(lists[0]), ["On this page"])
        self.assertEqual(unmarked_text(links[0]), [])
        for part in (*lists[0].iter(), *links[0].iter()):
            if "placeholder" in classes(part):
                self.assertTrue("".join(part.itertext()).startswith("Placeholder"))

    def assert_contrast(self, over: str, under: str, least: float) -> None:
        """The tokens behind two of the renderer's variables, or two tokens, differ enough in both themes."""
        styles, tokens = ((CSS / name).read_text(encoding="utf-8") for name in ("docs.css", "tokens.css"))
        names = [re.findall(rf"{name}: var\((--[\w-]+)\);", styles) or [name] for name in (over, under)]
        self.assertEqual([len(name) for name in names], [1, 1])
        for theme, pair in zip(("light", "dark"), zip(*(themes(name[0], tokens) for name in names), strict=True), strict=True):
            self.assertGreaterEqual(contrast(*pair), least, f"{over} on {under} in the {theme} theme")

    def test_text_links_code_and_focus_can_be_seen_in_both_themes(self) -> None:
        for under in ("--md-default-bg-color", "--md-code-bg-color"):
            for over in ("--md-default-fg-color", "--md-default-fg-color--light", "--md-typeset-a-color", "--md-code-fg-color"):
                self.assert_contrast(over, under, 4.5)
            self.assert_contrast("--focus", under, 3)

    def test_icons_and_text_on_the_accent_colour_can_be_seen(self) -> None:
        self.assert_contrast("--md-accent-bg-color", "--md-accent-fg-color", 4.5)

    def test_docs_follow_the_system_s_theme_as_the_site_does(self) -> None:
        styles, tokens = ((CSS / name).read_text(encoding="utf-8") for name in ("docs.css", "tokens.css"))
        self.assertIn("color-scheme: light dark;", tokens)
        self.assertNotIn("color-scheme:", styles.replace("prefers-color-scheme:", ""), "the tokens alone choose the theme")
        for base in self.sites:
            for name in (*PAGES, TASK):
                page = self.page(base, name)
                # The page is drawn in its theme before the stylesheets have arrived, so before a script waits for one.
                declaration = '<meta name="color-scheme" content="light dark">'
                self.assertEqual(page.count(declaration), 1)
                self.assertLess(page.index(declaration), page.index('<link rel="stylesheet"'), name)
                self.assertNotRegex(page, r'data-md-color-scheme=|data-md-component="palette"', "no theme of the renderer's, and no switch")

    def test_each_theme_shows_its_own_logo(self) -> None:
        for base in self.sites:
            for name in PAGES:
                bar = next(part for part in Tree(self.page(base, name)).root.iter("nav") if "finky-bar" in classes(part))
                logos = [(image.get("class"), image.get("src"), image.get("alt")) for image in bar.iter("img")]
                pair = [(f"only-{theme}", f"{base}assets/img/logo-{theme}.png", "FinkyAgents") for theme in ("light", "dark")]
                self.assertEqual(logos, pair * 3, "in the bar, on the button and behind it")
        styles = (CSS / "docs.css").read_text(encoding="utf-8")
        self.assertRegex(styles, r"\n\.finky-bar \.only-dark \{\s*display: none;")
        dark = self.media("(prefers-color-scheme: dark)")
        self.assertRegex(dark, r"\.finky-bar \.only-light \{\s*display: none;")
        self.assertRegex(dark, r"\.finky-bar \.only-dark \{\s*display: block;")

    def test_the_icons_of_notices_are_shaded_with_the_text_colour(self) -> None:
        # The renderer's hues alone are too pale on their tints in the light theme.
        styles = (CSS / "docs.css").read_text(encoding="utf-8")
        rule = re.findall(r"\n\.md-typeset \.admonition-title::before,([^{}]*)\{([^{}]*)\}", styles)
        self.assertEqual(len(rule), 1)
        self.assertRegex(rule[0][0], r"summary::before,\s*\.md-typeset summary::after")
        self.assertIn("var(--foreground)", rule[0][1])
        self.assertIn("background-image:", rule[0][1])

    def test_guides_load_the_site_s_colours_after_the_renderer_s_styles(self) -> None:
        for base in self.sites:
            for name in (*PAGES, TASK):
                sheets = re.findall(r'<link rel="stylesheet" href="([^"]+)">', self.page(base, name))
                self.assertEqual(sheets[-3:], [f"{base}assets/css/{sheet}.css" for sheet in ("tokens", "docs", "menu")], name)
                self.assertTrue(sheets[:-3], "the renderer's own styles come first")

    def bundle(self) -> str:
        """The renderer's script as the site serves it, the styles of its search box among its text."""
        folder = self.sites["/"] / "docs" / "finkydeck" / "assets" / "javascripts"
        return next(folder.glob("bundle.*.js")).read_text(encoding="utf-8")

    def test_the_changed_script_has_a_name_of_its_own_and_every_page_loads_it(self) -> None:
        # A browser may still hold the script under its earlier name, and the pages accept only the new styles.
        for base, site in self.sites.items():
            folder = site / "docs" / "finkydeck"
            (bundle,) = folder.glob("assets/javascripts/bundle.*.js")
            self.assertEqual(bundle.name, f"bundle.{hashlib.sha256(bundle.read_bytes()).hexdigest()[:8]}.min.js", base)
            for page in folder.rglob("*.html"):
                named = re.findall(r'<script src="[^"]*/?(bundle\.[^"/]+\.js)">', page.read_text(encoding="utf-8"))
                self.assertEqual(named, [bundle.name], f"{base} {page.relative_to(folder)}")

    def search_colours(self) -> Iterator[tuple]:
        """For each theme: the text, the search panel over the page and the muted colour, with the box's opacities."""
        tokens = (CSS / "tokens.css").read_text(encoding="utf-8")
        opacity, faint = (float(re.findall(rf"--alpha-{name}:(\.\d+);", self.bundle())[0]) for name in ("light", "lighter"))
        for theme, (text, card, page, muted) in enumerate(zip(*(themes(f"--{n}", tokens) for n in ("foreground", "card", "background", "muted")), strict=True)):
            yield theme, text, over(card, page, opacity), muted, opacity, faint

    def test_the_captions_of_the_search_box_can_be_read_in_both_themes(self) -> None:
        styles = (CSS / "docs.css").read_text(encoding="utf-8")
        squared = " ".join(f"calc({channel} * {channel} / 255)" for channel in "rgb")
        self.assertIn(f"--color-foreground: from var(--foreground) {squared};", styles)
        bundle = self.bundle()
        # The box is a shadow tree on a plain element of the body, and lets the page show through its panel.
        self.assertIn('=document.createElement("div");document.body.appendChild(', bundle)
        self.assertIn('.attachShadow({mode:"open"})', bundle)
        self.assertIn("background-color:rgba(var(--color-background)/var(--alpha-light))", bundle)
        # Over a picture no colour of the captions would do, so behind the open box lies the page's own
        # colour, wherever the focus is.
        self.assertIn(".r[open]::backdrop{background:var(--md-default-bg-color)}", bundle)
        self.assertNotIn("body > div", styles, "nothing about the box waits for it to have the focus")
        for theme, text, panel, muted, _, faint in self.search_colours():
            # The faintest captions lie on the panel; a result's path, at 0.55, also on the muted colour.
            for strength, back in ((faint, panel), (0.55, panel), (0.55, muted)):
                mixed = over([value ** 2 for value in map(encoded, text)], list(map(encoded, back)), strength, linear_input=False)
                self.assertGreaterEqual(contrast(mixed, back), 4.5, f"theme {theme} at {strength}")

    def test_the_tags_label_of_the_filters_can_be_read_in_both_themes(self) -> None:
        rules = "".join(re.findall(r"\.X\{([^{}]*)\}", self.bundle()))
        self.assertIn("margin:4px 0 0", rules, "the label's rule")
        fade = float(next(iter(re.findall(r"opacity:([\d.]+)", rules)), 1))
        for theme, text, panel, muted, opacity, faint in self.search_colours():
            # The filters stand beside the results, or over them on a phone, each with its own opacity.
            for cover in (faint, opacity):
                back = over(muted, panel, cover)
                label = over([value ** 2 for value in map(encoded, text)], list(map(encoded, back)), opacity * fade, linear_input=False)
                self.assertGreaterEqual(contrast(label, back), 4.5, f"theme {theme} on a cover of {cover}")

    def test_a_page_may_load_from_its_own_host_only(self) -> None:
        self.assertIn('src="https://example.com/remote.png"', self.page("/", TASK))
        for name in (*PAGES, TASK):
            page = self.page("/", name)
            found = re.findall(r'<meta http-equiv="Content-Security-Policy" content="([^"]+)">', page)
            self.assertEqual(len(found), 1, name)
            self.assertNotIn("unsafe", found[0])
            first = re.search(r"<(?:link|script|style|body)\b", page)
            self.assertLess(page.index("Content-Security-Policy"), first.start() if first else 0, name)

    def test_search_finds_its_worker_and_index_from_a_nested_page(self) -> None:
        for base, site in self.sites.items():
            config = json.loads(self.page(base, NESTED).split('type="application/json">')[1].split("</script>")[0])
            folder = (site / "docs" / "finkydeck" / NESTED).parent
            self.assertTrue((folder / config["search"]).is_file())
            index = json.loads((folder / config["base"] / "search.json").read_text(encoding="utf-8"))
            hits = [item["location"] for item in index["items"] if "pomegranate" in item["text"]]
            self.assertEqual(hits, ["guide/settings/limits/#largest-values"])

    def test_docs_follow_the_noindex_of_the_site(self) -> None:
        self.assertNotIn(build.NOINDEX, self.page("/", NESTED))
        self.assertIn(build.NOINDEX, self.page("/preview/", NESTED))

    def test_the_not_found_page_of_the_docs_is_never_indexed(self) -> None:
        for base in self.sites:
            self.assertEqual(self.page(base, "404.html").count(build.NOINDEX), 1)

    def test_no_banner_no_version_selector_and_no_version_in_the_theme(self) -> None:
        self.assertNotRegex(self.page("/", "index.html"), r"md-banner|md-version|data-md-component=\"outdated\"")
        for name in ("zensical.toml", "overrides/main.html"):
            self.assertNotRegex((ROOT / "docs-theme" / name).read_text(encoding="utf-8"), r"\d+\.\d+\.\d+")

    def test_stylesheet_uses_the_site_s_tokens_and_fonts_on_names_the_renderer_has(self) -> None:
        styles, menu, tokens = ((CSS / name).read_text(encoding="utf-8") for name in ("docs.css", "menu.css", "tokens.css"))
        styles += menu
        self.assertNotRegex(styles, r"#[0-9a-fA-F]{3,8}\b|\b(?:oklch|hsl|rgb)a?\(")
        self.assertEqual([n for n in re.findall(r"var\((--[\w-]+)", styles) if f"{n}:" not in tokens], [])
        self.assertEqual([f for f in re.findall(r'url\("([^"]+)"\)', styles) if not (CSS / f).is_file()], [])
        assets = self.sites["/"] / "docs" / "finkydeck" / "assets"
        renderer = "".join(path.read_text(encoding="utf-8") for path in assets.rglob("*.min.*s"))
        names = re.findall(r"--(?:md|color)-[\w-]+(?=:)|(?<=\.)(?:md-[\w-]+|no-js)", styles)
        self.assertEqual([name for name in names if name not in renderer], [])


class DocsBuildTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.site, self.docs = Path(folder.name) / "site", Path(folder.name) / "docs"
        self.docs.mkdir()
        (self.docs / "index.md").write_text("# Start\n", encoding="utf-8")

    def refuse(self, message: str, project: dict = PROJECT, tag: str = "v1.2.3", base: str = "/") -> None:
        with self.assertRaisesRegex(build.BuildError, message):
            build_docs.build_docs(project, tag, self.docs, self.site, base, "https://example.org")
        self.assertFalse(self.site.exists(), "a refused build leaves nothing in the site")

    def test_what_cannot_be_built_is_refused(self) -> None:
        self.refuse("release tag", tag="main")
        self.refuse("repository", project={"slug": "one", "name": "One"})
        self.refuse("slash", base="/preview")
        (self.docs / "index.md").write_text("# Start\n\n[Missing](missing.md)\n", encoding="utf-8")
        self.refuse("page does not exist")
        (self.docs / "index.md").unlink()
        self.refuse("index.md")

    def test_a_renderer_that_styles_its_search_box_otherwise_is_refused(self) -> None:
        scripts = self.docs / "assets" / "javascripts"
        scripts.mkdir(parents=True)
        (scripts / "bundle.0.min.js").write_text("var style='.r::backdrop{background:#000}';", encoding="utf-8")
        with self.assertRaisesRegex(build.BuildError, "search box"):
            build_docs.mend_search(self.docs)

    def test_a_renderer_whose_pages_do_not_name_its_script_is_refused(self) -> None:
        scripts = self.docs / "assets" / "javascripts"
        scripts.mkdir(parents=True)
        styles = "".join(old for old, _ in build_docs.SEARCH_STYLES)
        (scripts / "bundle.0.min.js").write_text(f"var style='{styles}';", encoding="utf-8")
        (self.docs / "index.html").write_text("<p>No script</p>", encoding="utf-8")
        with self.assertRaisesRegex(build.BuildError, "no page loads"):
            build_docs.mend_search(self.docs)

    def test_only_the_renderer_s_own_script_tag_takes_the_new_name(self) -> None:
        scripts = self.docs / "assets" / "javascripts"
        scripts.mkdir(parents=True)
        styles = "".join(old for old, _ in build_docs.SEARCH_STYLES)
        (scripts / "bundle.0.min.js").write_text(f"var style='{styles}';", encoding="utf-8")
        # A guide may link a file of the same name on another host, name it in its text or show the tag in a comment.
        kept = (
            '<a href="https://example.com/assets/javascripts/bundle.0.min.js">theirs</a>'
            '<a href="//example.com/assets/javascripts/bundle.0.min.js">theirs</a>'
            '<script src="https://example.com/assets/javascripts/bundle.0.min.js"></script>'
            '<script src="//example.com/assets/javascripts/bundle.0.min.js"></script>'
            '<code>"assets/javascripts/bundle.0.min.js"</code>'
            '<!-- <script src="assets/javascripts/bundle.0.min.js"></script> -->'
        )
        sources = ("assets/javascripts/", "../assets/javascripts/", "/docs/name/assets/javascripts/")
        tags = "".join(f'<script src="{source}bundle.0.min.js"></script>' for source in sources)
        (self.docs / "index.html").write_text(kept + tags, encoding="utf-8")
        build_docs.mend_search(self.docs)
        (bundle,) = scripts.iterdir()
        page = (self.docs / "index.html").read_text(encoding="utf-8")
        self.assertEqual(page, kept + tags.replace("bundle.0.min.js", bundle.name))

    def test_a_link_out_of_the_folder_is_refused(self) -> None:
        for name, target in (("notes.md", ROOT / "README.md"), ("folder", ROOT / "tests"), ("gone.md", "missing")):
            (self.docs / name).symlink_to(target)
            self.refuse(f"symbolic link.*{name}")
            (self.docs / name).unlink()
        self.docs = self.docs.rename(self.docs.with_name("real")).with_name("docs")
        self.docs.symlink_to("real")
        self.refuse("symbolic link")

    def test_docs_link_to_the_product_page_once_there_is_one(self) -> None:
        config = build_docs.configuration({**PROJECT, "page": True}, "v1.2.3", "/preview/", "https://example.org", True)
        self.assertIn('product_url = "/preview/finkydeck/"', config)

    def test_the_locked_sync_installs_the_pinned_renderer(self) -> None:
        # The tests can then run with no network after one `uv sync --locked`.
        project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertIn("docs", project["tool"]["uv"]["default-groups"])
        self.assertRegex(project["dependency-groups"]["docs"][0], r"^zensical==\d+\.\d+\.\d+$")
        lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
        for package in lock["package"]:
            for file in [*package.get("wheels", []), *filter(None, [package.get("sdist")])]:
                self.assertTrue(file["hash"].startswith("sha256:"), file["url"])
        gate = (ROOT / "scripts" / "check.sh").read_text(encoding="utf-8")
        self.assertNotIn("uv pip install", gate)

    def test_the_readme_s_commands_for_a_path_put_the_site_under_it(self) -> None:
        readme = (ROOT / "docs-theme" / "README.md").read_text(encoding="utf-8")
        blocks = [block for block in re.findall(r"```sh\n(.*?)```", readme, re.DOTALL) if "/preview/" in block]
        self.assertEqual(len(blocks), 1)
        lines = blocks[0].replace("\\\n", " ").replace("_site", str(self.site)).splitlines()
        builds = [shlex.split(line) for line in lines if line.startswith("uv run python")]
        self.assertEqual(len(builds), 2)
        for command in builds:
            subprocess.run([sys.executable, *command[3:]], cwd=ROOT, check=True, capture_output=True)
        self.assertIn(f"python3 -m http.server --directory {self.site}", lines)
        for path in ("index.html", "assets/css/docs.css", "docs/finkydeck/index.html"):
            self.assertTrue((self.site / "preview" / path).is_file(), path)

    def test_the_published_site_has_no_docs(self) -> None:
        self.assertNotIn("build_docs", (ROOT / ".github" / "workflows" / "deploy.yml").read_text(encoding="utf-8"))
        build.build(ROOT / "src", ROOT / "projects.toml", self.site, "/", "https://example.org")
        # Only the index of the docs, which leads to each project's repository.
        self.assertEqual([path.name for path in (self.site / "docs").iterdir()], ["index.html"])
