import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build  # noqa: E402
import check_site  # noqa: E402

PAGE = """<!doctype html>
<html lang="en">
<head>
<!-- include: head -->
<title>T</title>
<link rel="canonical" href="{{ canonical }}">
</head>
<body>
<!-- include: header -->
<main id="main"><h1>T</h1><ul><!-- projects --></ul></main>
</body>
</html>
"""
# Every way a page can name an image or a poster: one candidate or several, with and without a
# descriptor, over several lines, with a comma inside an address, and on another host.
PICTURE = """<picture>
<source media="(prefers-color-scheme: dark)" srcset="/assets/dark.png 1x, /assets/dark-2x.png 2x">
<img src="/assets/light.png" srcset="/assets/light.png 640w,
  /assets/light,wide.png 1280w, https://example.com/light.png 1920w" sizes="100vw" alt="">
</picture>
<video poster="/assets/poster.png"></video>
"""
IMAGES = ("dark.png", "dark-2x.png", "light.png", "light,wide.png", "poster.png")
CARD = '<li id="{{ slug }}"><h3>{{ name }}</h3><span class="badge-{{ status_class }}">{{ status_label }}</span><p{{ summary_attributes }}>{{ summary }}</p>{{ link }}</li>'
PROJECTS = """
[[project]]
slug = "one"
name = "One & Co"
status = "in development"
summary = "Placeholder: text."
repository = "owner/one"

[[project]]
slug = "two"
name = "Two"
status = "preview"
summary = "Does a thing."
page = true
"""


class Site:
    """A small source tree in a temporary folder."""

    def __init__(self, folder: str) -> None:
        self.root = Path(folder)
        self.src = self.root / "src"
        self.out = self.root / "_site"
        self.projects = self.root / "projects.toml"
        self.write("src/partials/head.html", '<meta charset="utf-8">\n<link rel="stylesheet" href="/assets/site.css">')
        self.write("src/partials/header.html", '<nav><a href="/">Home</a><a href="/two/">Two</a><a href="/#main">Top</a></nav>')
        self.write("src/partials/project-card.html", CARD)
        self.write("src/partials/browse-projects.html", '<a href="#main">Projects</a>')
        self.write("src/assets/site.css", "body{}")
        self.write("src/pages/index.html", PAGE)
        self.write("src/pages/two/index.html", PAGE)
        self.write("src/pages/404.html", PAGE.replace("<title>", '<meta name="robots" content="noindex">\n<title>'))
        self.write("projects.toml", PROJECTS)

    def write(self, name: str, text: str) -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def write_picture(self, picture: str = PICTURE) -> None:
        self.write("src/pages/index.html", PAGE.replace("<h1>T</h1>", f"<h1>T</h1>{picture}"))
        for name in IMAGES:
            self.write(f"src/assets/{name}", "")

    def build(self, base: str = "/", site_url: str = "https://example.org", noindex: bool = False) -> list[str]:
        return build.build(self.src, self.projects, self.out, base, site_url, noindex=noindex)

    def read(self, name: str) -> str:
        return (self.out / name).read_text(encoding="utf-8")


class BuildTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.site = Site(folder.name)

    def test_partials_and_assets_reach_the_output(self) -> None:
        self.site.build()
        home = self.site.read("index.html")
        self.assertIn('<meta charset="utf-8">', home)
        self.assertIn("<nav>", home)
        self.assertNotIn("<!-- include", home)
        self.assertEqual(self.site.read("assets/site.css"), "body{}")

    def test_unknown_partial_stops_the_build(self) -> None:
        self.site.write("src/pages/index.html", PAGE.replace("include: header", "include: missing"))
        with self.assertRaisesRegex(build.BuildError, "missing"):
            self.site.build()

    def test_unknown_field_stops_the_build(self) -> None:
        self.site.write("src/pages/index.html", PAGE.replace("<h1>T</h1>", "<h1>{{ nothing }}</h1>"))
        with self.assertRaisesRegex(build.BuildError, "nothing"):
            self.site.build()

    def test_cards_come_from_the_project_list(self) -> None:
        self.site.build()
        home = self.site.read("index.html")
        self.assertIn("<h3>One &amp; Co</h3>", home)
        self.assertIn('<span class="badge-in-development">In development</span>', home)
        self.assertIn('<p class="placeholder">Placeholder: text.</p>', home)
        self.assertIn('href="https://github.com/owner/one">One &amp; Co on GitHub</a>', home)
        self.assertIn("<p>Does a thing.</p>", home)
        self.assertIn('<a class="card-link" href="/two/">About Two</a>', home)

    def test_project_without_page_or_repository_has_no_link(self) -> None:
        self.assertEqual(build.card_link({"slug": "x", "name": "X"}), "")

    def test_repository_without_a_release_tag_links_to_the_repository(self) -> None:
        link = build.card_link({"slug": "x", "name": "X", "repository": "owner/x"})
        self.assertEqual(link, '<a class="card-link" href="https://github.com/owner/x">X on GitHub</a>')

    def test_release_tag_links_to_the_repository_at_that_tag(self) -> None:
        link = build.card_link({"slug": "x", "name": "X", "repository": "owner/x", "release_tag": "v0.3.0"})
        self.assertEqual(link, '<a class="card-link" href="https://github.com/owner/x/tree/v0.3.0">X on GitHub</a>')

    def test_page_comes_before_the_release_tag(self) -> None:
        project = {"slug": "x", "name": "X", "page": True, "repository": "owner/x", "release_tag": "v0.3.0"}
        self.assertEqual(build.card_link(project), '<a class="card-link" href="/x/">About X</a>')

    def test_release_tag_reaches_the_built_page_without_the_base(self) -> None:
        self.site.write("projects.toml", PROJECTS.replace('"owner/one"', '"owner/one"\nrelease_tag = "1.2.3"'))
        for base in ("/", "/preview/"):
            with self.subTest(base):
                self.site.build(base=base)
                home = self.site.read("index.html")
                self.assertIn('href="https://github.com/owner/one/tree/1.2.3">One &amp; Co on GitHub</a>', home)
                self.assertNotIn('href="https://github.com/owner/one"', home)

    def test_release_tags_that_are_not_a_plain_version_are_refused(self) -> None:
        for tag in ('"main"', '"HEAD"', '""', '"v0.3"', '"v0.3.0-rc.1"', '"v0.3.0/../.."', '"v0.3.0 "', '"latest"', "0.3", "true"):
            with self.subTest(tag):
                self.site.write("projects.toml", PROJECTS.replace('"owner/one"', f'"owner/one"\nrelease_tag = {tag}'))
                with self.assertRaisesRegex(build.BuildError, "release_tag"):
                    self.site.build()

    def test_release_tag_needs_a_repository(self) -> None:
        self.site.write("projects.toml", PROJECTS.replace("page = true", 'page = true\nrelease_tag = "v0.3.0"'))
        with self.assertRaisesRegex(build.BuildError, "release_tag but no repository"):
            self.site.build()

    def test_bad_project_lists_are_refused(self) -> None:
        for change, message in (
            (('status = "preview"', 'status = "soon"'), "unknown status"),
            (('slug = "two"', 'slug = "one"'), "used twice"),
            (('slug = "two"', 'slug = "Two!"'), "lower-case"),
            (('summary = "Does a thing."', 'summary = ""'), "no summary"),
            (('repository = "owner/one"', 'repository = "https://github.com/owner/one"'), "owner/name"),
        ):
            with self.subTest(message):
                self.site.write("projects.toml", PROJECTS.replace(*change))
                with self.assertRaisesRegex(build.BuildError, message):
                    self.site.build()

    def test_current_page_is_marked_in_the_navigation(self) -> None:
        self.site.build()
        self.assertIn('<a href="/" aria-current="page">Home</a>', self.site.read("index.html"))
        self.assertIn('<a href="/two/">Two</a>', self.site.read("index.html"))
        self.assertIn('<a href="/two/" aria-current="page">Two</a>', self.site.read("two/index.html"))
        self.assertNotIn("aria-current", self.site.read("404.html"))

    def test_base_prefixes_root_links_only(self) -> None:
        self.site.build(base="/preview/")
        home = self.site.read("index.html")
        self.assertIn('href="/preview/assets/site.css"', home)
        self.assertIn('<a href="/preview/two/">Two</a>', home)
        self.assertIn('href="/preview/#main"', home)
        self.assertIn('href="https://github.com/owner/one"', home)
        self.assertIn('<link rel="canonical" href="https://example.org/preview/">', home)

    def test_base_prefixes_each_local_image_candidate(self) -> None:
        self.site.write_picture()
        self.site.build(base="/preview/")
        home = self.site.read("index.html")
        self.assertIn('srcset="/preview/assets/dark.png 1x, /preview/assets/dark-2x.png 2x"', home)
        self.assertIn(
            'srcset="/preview/assets/light.png 640w,\n'
            "  /preview/assets/light,wide.png 1280w, https://example.com/light.png 1920w\"",
            home,
        )
        self.assertIn('<video poster="/preview/assets/poster.png">', home)

    def test_base_leaves_other_candidates_as_they_are(self) -> None:
        for value in (
            "https://example.com/a.png 1x, //example.com/b.png 2x",
            "data:image/png;base64,/AAA 1x",
            "assets/a.png, ../b.png 2x",
            "",
        ):
            with self.subTest(value):
                self.assertEqual(build.apply_base(f'<img srcset="{value}">', "/preview/"), f'<img srcset="{value}">')
        poster = '<video poster="https://example.com/a.png">'
        self.assertEqual(build.apply_base(poster, "/preview/"), poster)

    def test_base_prefixes_candidates_without_descriptors(self) -> None:
        for value, expected in (
            ("/a.png", "/preview/a.png"),
            ("/a.png, /b.png 2x", "/preview/a.png, /preview/b.png 2x"),
            ("/a.png 1x,/b.png 2x", "/preview/a.png 1x,/preview/b.png 2x"),
            ("https://example.com/a.png, /b.png 2x", "https://example.com/a.png, /preview/b.png 2x"),
        ):
            with self.subTest(value):
                self.assertEqual(
                    build.apply_base(f'<img srcset="{value}">', "/preview/"), f'<img srcset="{expected}">'
                )

    def test_base_parts_a_srcset_after_reading_its_character_references(self) -> None:
        # The browser reads the references first, so a written comma, space or slash is a real one.
        # Everything but the added prefix stays as it was written.
        for value, expected in (
            ("/a.png&#44; (detail.png 2x, /b.png 3x", "/preview/a.png&#44; (detail.png 2x, /preview/b.png 3x"),
            ("/a.png&comma; (d.png 2x, /b.png 3x", "/preview/a.png&comma; (d.png 2x, /preview/b.png 3x"),
            ("/a.png 1x&#x2c;&#32;/b.png 2x", "/preview/a.png 1x&#x2c;&#32;/preview/b.png 2x"),
            ("&#47;a.png?x=1&y=2&amp;z=3 1x", "/preview&#47;a.png?x=1&y=2&amp;z=3 1x"),
            ("&#47;&#47;example.com/a.png 1x", "&#47;&#47;example.com/a.png 1x"),
        ):
            with self.subTest(value):
                self.assertEqual(
                    build.apply_base(f'<img srcset="{value}">', "/preview/"), f'<img srcset="{expected}">'
                )

    def test_base_prefixes_images_in_either_quote_and_with_spaced_equals(self) -> None:
        for written, expected in (
            ("srcset='/a.png 1x, /b.png 2x'", "srcset='/preview/a.png 1x, /preview/b.png 2x'"),
            ('srcset = "/a.png 1x"', 'srcset = "/preview/a.png 1x"'),
            ("srcset=\n'/a.png'", "srcset=\n'/preview/a.png'"),
            ("poster='/a.png'", "poster='/preview/a.png'"),
            ('poster = "/a.png"', 'poster = "/preview/a.png"'),
        ):
            with self.subTest(written):
                self.assertEqual(build.apply_base(f"<video {written}>", "/preview/"), f"<video {expected}>")
                self.assertEqual(build.apply_base(f"<video {written}>", "/"), f"<video {written}>")

    def test_base_rewrites_only_the_attributes_of_start_tags(self) -> None:
        # Text that only looks like an attribute must neither change nor hide the real one after it.
        for before, after in (
            ("""<img alt="Use srcset=' for candidates" srcset='{}a.png 1x'>""", None),
            ("""<img alt='poster="' poster="{}a.png">""", None),
            ("""<!-- srcset=' -->\n<img srcset='{}a.png 1x'>""", None),
            ("""<p>srcset="</p><img\n  title=it's srcset="{}a.png 1x">""", None),
            ("""<img alt='Write href="/a" or srcset="/b 1x"' src="{}a.png">""", None),
            ("""<!-- <img src="/a.png"> --><p>src="/a.png"</p>""", """<!-- <img src="/a.png"> --><p>src="/a.png"</p>"""),
        ):
            with self.subTest(before):
                self.assertEqual(build.apply_base(before.replace("{}", "/"), "/preview/"), after or before.replace("{}", "/preview/"))

    def test_base_splits_attributes_only_at_the_white_space_of_html(self) -> None:
        # A no-break space is a character of an unquoted value, not the gap before the next attribute.
        for before in ('<img alt=\u00a0 srcset="{}a.png 1x">', '<img alt=a\u00a0 src="{}a.png">'):
            with self.subTest(before):
                self.assertEqual(
                    build.apply_base(before.replace("{}", "/"), "/preview/"), before.replace("{}", "/preview/")
                )

    def test_base_rewrites_only_whole_attribute_names(self) -> None:
        kept = 'data-href="/a" data-src="/a.png" data-srcset="/a.png 1x" data-poster="/a.png"'
        self.assertEqual(
            build.apply_base(f'<img {kept} srcset="/b.png 1x">', "/preview/"),
            f'<img {kept} srcset="/preview/b.png 1x">',
        )
        self.assertEqual(
            build.apply_base('<use xlink:href="/a.svg#i"/>', "/preview/"), '<use xlink:href="/preview/a.svg#i"/>'
        )

    def test_root_build_keeps_images_as_written(self) -> None:
        self.site.write_picture()
        self.site.build()
        self.assertIn(PICTURE, self.site.read("index.html"))

    def test_addresses_are_folders(self) -> None:
        self.assertEqual(build.url_path(Path("index.html")), "/")
        self.assertEqual(build.url_path(Path("two/index.html")), "/two/")
        self.assertEqual(build.url_path(Path("404.html")), "/404.html")

    def test_sitemap_lists_indexable_pages_and_robots_points_to_it(self) -> None:
        listed = self.site.build()
        self.assertEqual(listed, ["https://example.org/", "https://example.org/two/"])
        sitemap = self.site.read("sitemap.xml")
        self.assertIn("<loc>https://example.org/two/</loc>", sitemap)
        self.assertNotIn("404", sitemap)
        self.assertIn("Sitemap: https://example.org/sitemap.xml", self.site.read("robots.txt"))

    def test_sitemap_writes_an_address_as_a_link_would(self) -> None:
        self.site.write("src/pages/a b é/index.html", PAGE)
        self.assertIn("https://example.org/a%20b%20%C3%A9/", self.site.build())

    def test_preview_build_is_not_indexed(self) -> None:
        listed = self.site.build(base="/preview/")
        self.assertEqual(listed, [])
        self.assertEqual(self.site.read("index.html").count(build.NOINDEX), 1)
        self.assertEqual(self.site.read("404.html").count(build.NOINDEX), 1)

    def test_noindex_can_be_asked_for_at_the_root(self) -> None:
        listed = self.site.build(noindex=True)
        self.assertEqual(listed, [])
        home = self.site.read("index.html")
        self.assertEqual(home.count(build.NOINDEX), 1)
        self.assertIn('href="/assets/site.css"', home)
        self.assertIn('<link rel="canonical" href="https://example.org/">', home)

    def test_base_needs_both_slashes(self) -> None:
        with self.assertRaisesRegex(build.BuildError, "slash"):
            self.site.build(base="preview")

    def test_old_output_is_removed(self) -> None:
        self.site.write("_site/stale.html", "old")
        self.site.build()
        self.assertFalse((self.site.out / "stale.html").exists())


class ProjectPageTest(unittest.TestCase):
    """What a project's own page takes from the project list."""

    RELEASED = PROJECTS.replace("page = true", 'page = true\nrepository = "owner/two"\nrelease_tag = "v1.2.3"')
    DOCS = "https://github.com/owner/two/tree/v1.2.3/docs"
    LOGO = "/assets/img/two.svg"

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.site = Site(folder.name)
        self.site.write("src/partials/docs-link.html", '<a href="{{ docs_url }}">Guides {{ release_tag }}</a>\n')
        self.site.write("src/partials/docs-entry.html", "")
        self.site.write("src/partials/project-card.html", CARD.replace("<h3>", "{{ logo }}<h3>"))

    def page(self, body: str, base: str = "/") -> str:
        self.site.write("src/pages/two/index.html", PAGE.replace("<h1>T</h1>", f"<h1>T</h1><p>{body}</p>"))
        self.site.build(base=base)
        return self.site.read("two/index.html").split("<p>")[1].split("</p>")[0]

    def test_page_names_the_project_and_only_what_it_has(self) -> None:
        self.site.write("projects.toml", self.RELEASED)
        fields = "{{ name }}|{{ status_label }}|{{ repository }}|{{ release_tag }}|{{ release_version }}"
        self.assertEqual(self.page(fields), "Two|Preview|owner/two|v1.2.3|1.2.3")
        self.site.write("projects.toml", PROJECTS)
        self.assertEqual(self.page("{{ logo }}{{ docs_link }}"), "")
        self.assertNotIn("<img", self.site.read("index.html"))
        with self.assertRaisesRegex(build.BuildError, "release_tag"):
            self.page("{{ release_tag }}")

    def test_docs_link_leads_to_the_docs_of_the_release(self) -> None:
        self.site.write("projects.toml", f'{self.RELEASED}docs_fallback = "{self.DOCS}"\n')
        self.assertEqual(self.page("{{ docs_link }}", base="/preview/"), f'<a href="{self.DOCS}">Guides v1.2.3</a>')

    def test_docs_fallbacks_that_are_not_the_docs_of_the_release_are_refused(self) -> None:
        other = [self.DOCS.replace(*change) for change in (("v1.2.3", "main"), ("v1.2.3", "v1.2.4"), ("owner", "other"), ("https", "http"))]
        for value in ("true", *(f'"{address}"' for address in ("", "docs", f"{self.DOCS}/", *other))):
            with self.subTest(value):
                self.site.write("projects.toml", f"{self.RELEASED}docs_fallback = {value}\n")
                with self.assertRaisesRegex(build.BuildError, "docs_fallback"):
                    self.site.build()
        self.site.write("projects.toml", f'{PROJECTS}repository = "owner/two"\ndocs_fallback = "{self.DOCS}"\n')
        with self.assertRaisesRegex(build.BuildError, "docs_fallback but no release_tag"):
            self.site.build()

    def test_one_logo_is_shown_on_the_card_and_on_the_page(self) -> None:
        self.site.write("projects.toml", f'{PROJECTS}logo = "{self.LOGO}"\n')
        shown = '<img class="product-logo" src="/preview/assets/img/two.svg" alt="" width="64" height="64">'
        self.assertEqual(self.page("{{ logo }}", base="/preview/"), shown)
        self.assertIn(f"{shown}<h3>Two</h3>", self.site.read("index.html"))
        found = "\n".join(check_site.check(self.site.out, "/preview/"))
        self.assertIn(f"two/index.html: link '/preview{self.LOGO}' leads nowhere", found)
        self.site.write("src/assets/img/two.svg", "<svg/>")
        self.site.build(base="/preview/")
        self.assertEqual(check_site.check(self.site.out, "/preview/"), [])

    def test_logos_that_are_not_an_image_of_this_site_are_refused(self) -> None:
        for value in ('""', "true", '"two.svg"', '"//example.org/assets/img/two.svg"', '"https://example.org/two.svg"', '"/assets/img/../two.svg"', '"/assets/img/two.html"'):
            with self.subTest(value):
                self.site.write("projects.toml", f"{PROJECTS}logo = {value}\n")
                with self.assertRaisesRegex(build.BuildError, "logo"):
                    self.site.build()


class ProjectListTest(unittest.TestCase):
    """The list the site is built from, not a fixture."""

    def test_the_finkydeck_card_links_to_its_repository_at_the_release_tag(self) -> None:
        # The default branch describes work that is not released yet, so until FinkyDeck has a
        # page of its own its card shows the repository as it was released. Other projects may
        # link to a repository without a tag.
        projects = {project["slug"]: project for project in build.load_projects(ROOT / "projects.toml")}
        finkydeck = projects["finkydeck"]
        if finkydeck.get("page"):
            self.assertIn('href="/finkydeck/"', build.card_link(finkydeck))
            return
        self.assertEqual(finkydeck.get("repository"), "finkyagents/finkydeck-vscode")
        self.assertRegex(finkydeck.get("release_tag", ""), r"\Av?\d+\.\d+\.\d+\Z")
        self.assertIn(
            f'href="https://github.com/finkyagents/finkydeck-vscode/tree/{finkydeck["release_tag"]}"',
            build.card_link(finkydeck),
        )


class CheckSiteTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.site = Site(folder.name)

    def problems(self, base: str = "/") -> list[str]:
        self.site.build(base=base)
        return check_site.check(self.site.out, base)

    def test_built_site_passes(self) -> None:
        self.assertEqual(self.problems(), [])
        self.assertEqual(self.problems(base="/preview/"), [])

    def test_dead_link_is_found(self) -> None:
        self.site.write("src/partials/header.html", '<nav><a href="/gone/">Gone</a></nav>')
        self.assertTrue(any("'/gone/' leads nowhere" in problem for problem in self.problems()))

    def test_link_outside_the_base_is_found(self) -> None:
        self.site.build(base="/preview/")
        page = self.site.out / "index.html"
        page.write_text(page.read_text(encoding="utf-8").replace('href="/preview/two/"', 'href="/two/"'), encoding="utf-8")
        self.assertTrue(any("'/two/' leads nowhere" in problem for problem in check_site.check(self.site.out, "/preview/")))

    def test_images_pass_at_the_root_and_under_a_path(self) -> None:
        self.site.write_picture()
        self.assertEqual(self.problems(), [])
        self.assertEqual(self.problems(base="/preview/"), [])

    def test_each_missing_image_is_found(self) -> None:
        self.site.write_picture(PICTURE.replace('src="/assets/light.png" ', ""))
        for name in IMAGES:
            for base in ("/", "/preview/"):
                with self.subTest(name, base=base):
                    self.site.build(base=base)
                    (self.site.out / "assets" / name).unlink()
                    self.assertEqual(
                        check_site.check(self.site.out, base),
                        [f"index.html: link '{base}assets/{name}' leads nowhere"],
                    )

    def test_image_outside_the_base_is_found(self) -> None:
        self.site.write_picture()
        self.site.build(base="/preview/")
        page = self.site.out / "index.html"
        built = page.read_text(encoding="utf-8")
        for name in ("dark-2x.png", "poster.png"):
            with self.subTest(name):
                page.write_text(built.replace(f"/preview/assets/{name}", f"/assets/{name}"), encoding="utf-8")
                self.assertEqual(
                    check_site.check(self.site.out, "/preview/"),
                    [f"index.html: link '/assets/{name}' leads nowhere"],
                )

    def test_bad_image_descriptors_are_found(self) -> None:
        # The last two are digits to Python, but not to a browser.
        for descriptor in ("2", "200px", "0w", "1.5w", "-1x", "1.x", "1x 2x", "1x /assets/dark-2x.png 2x", "1\u0662x", "6\u0664w", "1x\u00a0", "\u20031x"):
            with self.subTest(descriptor):
                self.site.write_picture(f'<img srcset="/assets/dark.png {descriptor}" alt="">')
                self.assertTrue(any(f"descriptor {descriptor!r}" in problem for problem in self.problems()))

    def test_densities_too_large_for_a_browser_are_found(self) -> None:
        for descriptor in ("1e309x", "2e308x", "9" * 400 + "x"):
            with self.subTest(descriptor[:8]):
                problems = check_site.srcset_problems([descriptor])
                self.assertEqual(problems, [f"srcset has the bad descriptor {descriptor!r}"])

    def test_large_widths_are_compared_exactly(self) -> None:
        self.assertEqual(check_site.srcset_problems(["9007199254740992w", "9007199254740993w"]), [])
        long = "1" * 5000 + "w"
        self.assertEqual(check_site.srcset_problems([long, "0" + long]), [f"srcset has the descriptor '0{long}' twice"])

    def test_good_image_descriptors_pass(self) -> None:
        for descriptor in ("", " 1x", " 1.5x", " .5x", " 1e0x", " 1.5E+1x", " 20e-1x", " 640w", "  2x "):
            with self.subTest(descriptor):
                self.site.write_picture(f'<img srcset="/assets/dark.png{descriptor}" alt="">')
                self.assertEqual(self.problems(), [])

    def test_descriptors_that_do_not_fit_together_are_found(self) -> None:
        for first, second, message in (
            (" 1x", " 1x", "descriptor '1x' twice"),
            ("", " 1x", "descriptor '1x' twice"),
            (" 2x", " 2.0x", "descriptor '2.0x' twice"),
            (" 640w", " 0640w", "descriptor '0640w' twice"),
            (" 640w", " 2x", "mixes width and density"),
            (" 640w", "", "mixes width and density"),
        ):
            with self.subTest(first=first, second=second):
                self.site.write_picture(f'<img srcset="/assets/dark.png{first}, /assets/light.png{second}" alt="">')
                problems = self.problems()
                self.assertEqual(len(problems), 1, problems)
                self.assertIn(message, problems[0])

    def test_title_of_an_inline_drawing_is_not_a_page_title(self) -> None:
        drawing = '<svg role="img" aria-labelledby="d"><title id="d">Drawing</title><path d="M0 0"/></svg>'
        without_title = PAGE.replace("<title>T</title>", "").replace("<h1>T</h1>", f"<h1>T</h1>{drawing}")
        for base in ("/", "/preview/"):
            with self.subTest(base):
                self.site.write_picture(drawing)
                self.assertEqual(self.problems(base), [])
                self.site.write("src/pages/index.html", without_title)
                self.assertEqual(self.problems(base), ["index.html: 0 <title> elements in <head>, expected 1"])

    def test_missing_anchor_is_found(self) -> None:
        self.site.write("src/partials/header.html", '<nav><a href="/#nowhere">X</a></nav>')
        self.assertTrue(any("names an id" in problem for problem in self.problems()))

    def test_structure_problems_are_found(self) -> None:
        for change, message in (
            (("<h1>T</h1>", "<h1>T</h1><h1>U</h1>"), "2 <h1>"),
            (("<title>T</title>", "<title>T</title><title>U</title>"), "2 <title>"),
            (("<h1>T</h1>", "<h1>T</h1><img src='/assets/site.css'>"), "without alt"),
            (("<h1>T</h1>", "<h1>T</h1><p id='main'></p>"), "used twice"),
            (("<h1>T</h1>", "<h1>T</h1><div><span></div>"), "closes <span>"),
            (("<h1>T</h1>", "<h1 style='x'>T</h1>"), "inline style"),
            (("<h1>T</h1>", "<h1 onclick='x'>T</h1>"), "inline event handler"),
            (("<h1>T</h1>", "<h1>T</h1><script>x</script>"), "inline script"),
            (('<html lang="en">', "<html>"), "no lang"),
        ):
            with self.subTest(message):
                self.site.write("src/pages/index.html", PAGE.replace(*change))
                self.assertTrue(any(message in problem for problem in self.problems()), message)


if __name__ == "__main__":
    unittest.main()
