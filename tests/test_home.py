import shutil
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from test_components import ROOT, Tree, build, check_site, classes, text

HEADER = ["Projects", "Docs", "GitHub"]
PAGE = """<!doctype html>
<html lang="en">
<head>
<!-- include: head -->
<title>Page</title>
</head>
<body>
<main id="main"><h1>{{ name }}</h1></main>
</body>
</html>
"""
# Two released projects with a page each, and one that is still being built.
PROJECTS = """
[[project]]
slug = "one"
name = "One"
status = "available"
summary = "Does one thing."
page = true

[[project]]
slug = "two"
name = "Two & Co"
status = "preview"
summary = "Placeholder: text."
logo = "/assets/img/favicon.png"
page = true

[[project]]
slug = "three"
name = "Three"
status = "in development"
summary = "Will do a third thing."
repository = "owner/three"
"""


def links(element: ET.Element) -> list[tuple[str, str]]:
    return [(text(link), link.get("href", "")) for link in element.iter("a")]


def with_class(element: ET.Element, name: str) -> list[ET.Element]:
    return [part for part in element.iter() if name in classes(part)]


def shown(block: ET.Element, heading: str) -> tuple:
    """What a card or the opening says of a project: its mark, name, status, and summary with its marking."""
    marks = [image.get("src") for image in block.iter("img")]
    summaries = [(text(part), part.get("class")) for part in block.iter("p")]
    return marks, [text(part) for part in block.iter(heading)], [text(part) for part in with_class(block, "badge")], summaries


def shape(element: ET.Element) -> tuple:
    """The tags and classes of a component, without what depends on the project."""
    names = sorted(name for name in classes(element) if name != "placeholder" and not name.startswith("badge-"))
    return element.tag, names, [shape(child) for child in element]


class HomeTest(unittest.TestCase):
    """The home page, from the site's own sources, for the project list of each test."""

    def setUp(self) -> None:
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.src, self.out = self.work / "src", self.work / "site"
        shutil.copytree(ROOT / "src", self.src)

    def build(self, projects: str, base: str = "/") -> ET.Element:
        """Build and check the site, and return the home page."""
        listed = self.work / "projects.toml"
        listed.write_text(projects, encoding="utf-8")
        if 'slug = "finkydeck"' not in projects:
            shutil.rmtree(self.src / "pages" / "finkydeck", ignore_errors=True)
            for slug in ("one", "two"):
                (self.src / "pages" / slug).mkdir(exist_ok=True)
                (self.src / "pages" / slug / "index.html").write_text(PAGE, encoding="utf-8")
        build.build(self.src, listed, self.out, base, "https://example.org")
        self.assertEqual(check_site.check(self.out, base), [])
        return Tree((self.out / "index.html").read_text(encoding="utf-8")).root

    def opening(self, home: ET.Element) -> ET.Element:
        return next(next(home.iter("main")).iter("section"))

    def featured(self, slug: str, projects: str = PROJECTS) -> str:
        return projects.replace(f'slug = "{slug}"', f'slug = "{slug}"\nfeatured = true')

    @unittest.skip("the home page does not open with the featured project yet")
    def test_the_listed_site_opens_with_one_link_to_finkydeck(self) -> None:
        listed = (ROOT / "projects.toml").read_text(encoding="utf-8")
        for base in ("/", "/preview/"):
            with self.subTest(base):
                home = self.build(listed, base)
                self.assertEqual(links(self.opening(home)), [("About FinkyDeck", f"{base}finkydeck/")])
                self.assertEqual([name for name, _ in links(next(home.iter("nav")))], HEADER)
                self.assertIn(("Projects", f"{base}#projects"), links(next(home.iter("header"))))

    def test_the_listed_projects_keep_their_cards(self) -> None:
        home = self.build((ROOT / "projects.toml").read_text(encoding="utf-8"))
        section = next(part for part in home.iter("section") if part.get("id") == "projects")
        cards = {card.get("id"): (text(with_class(card, "badge")[0]), links(card)) for card in with_class(section, "card")}
        self.assertEqual(
            cards,
            {
                "finkydeck": ("Preview", [("About FinkyDeck", "/finkydeck/")]),
                "finkyguard": ("In development", [("FinkyGuard on GitHub", "https://github.com/finkyagents/finkyguard")]),
                "finkyfund": ("In development", []),
            },
        )

    @unittest.skip("the home page does not open with the featured project yet")
    def test_the_opening_says_what_the_card_says(self) -> None:
        for slug, name in (("one", "One"), ("two", "Two & Co")):
            with self.subTest(slug):
                home = self.build(self.featured(slug))
                opening = self.opening(home)
                self.assertEqual(links(opening), [(f"About {name}", f"/{slug}/")])
                (feature,) = with_class(opening, "feature")
                card = next(part for part in with_class(home, "card") if part.get("id") == slug)
                self.assertEqual(shown(feature, "h2"), shown(card, "h3"))

    @unittest.skip("the home page does not open with the featured project yet")
    def test_without_a_featured_project_none_is_promoted(self) -> None:
        for base in ("/", "/preview/"):
            with self.subTest(base):
                opening = self.opening(self.build(PROJECTS, base))
                self.assertEqual(links(opening), [("Projects", "#projects")])
                self.assertEqual(with_class(opening, "feature"), [])

    @unittest.skip("the home page does not open with the featured project yet")
    def test_a_project_that_cannot_be_featured_stops_the_build(self) -> None:
        one = self.featured("one")
        for projects, message in (
            (self.featured("two", one), "One, Two & Co are all featured"),
            (self.featured("three"), "Three cannot be featured"),
            (self.featured("three").replace('"owner/three"', '"owner/three"\npage = true'), "Three cannot be featured"),
            (one.replace("page = true", "page = false", 1), "One cannot be featured"),
            (one.replace("page = true", 'page = "false"', 1), "One cannot be featured"),
            (one.replace("featured = true", 'featured = "false"'), "featured must be true or false"),
        ):
            with self.subTest(message), self.assertRaisesRegex(build.BuildError, message):
                self.build(projects)

    @unittest.skip("the home page does not open with the featured project yet")
    def test_the_style_guide_shows_the_component_as_the_home_page_has_it(self) -> None:
        home = self.build((ROOT / "projects.toml").read_text(encoding="utf-8"))
        guide = Tree((self.out / "styleguide" / "index.html").read_text(encoding="utf-8")).root
        (used,), (sample,) = with_class(home, "feature"), with_class(guide, "feature")
        self.assertEqual(shape(sample), shape(used))


if __name__ == "__main__":
    unittest.main()
