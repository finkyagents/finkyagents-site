import re
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree

from test_components import ROOT, Tree, build, classes, text

REPOSITORY = "https://github.com/finkyagents/finkydeck-vscode"
LISTING = "https://marketplace.visualstudio.com/items?itemName=finkyagents.finkydeck"


class FinkyDeckPageTest(unittest.TestCase):
    """The FinkyDeck page of the built site."""

    @classmethod
    def setUpClass(cls) -> None:
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.out = Path(folder.name) / "_site"
        cls.listed = build.build(ROOT / "src", ROOT / "projects.toml", cls.out, "/", "https://example.com")
        cls.source = (cls.out / "finkydeck" / "index.html").read_text(encoding="utf-8")
        cls.page = Tree(cls.source).root
        projects = {project["slug"]: project for project in build.load_projects(ROOT / "projects.toml")}
        cls.project = projects["finkydeck"]
        cls.main = next(cls.page.iter("main"))

    def links(self) -> list[str]:
        return [link.get("href", "") for link in self.main.iter("a")]

    def test_page_that_no_card_links_to_is_not_indexed_or_linked(self) -> None:
        if self.project.get("page"):
            self.skipTest("the card links to the page")
        self.assertIn(build.NOINDEX, self.source)
        self.assertNotIn("https://example.com/finkydeck/", self.listed)
        for path in self.out.rglob("*.html"):
            if path.parent.name != "finkydeck":
                self.assertNotIn('href="/finkydeck/', path.read_text(encoding="utf-8"), path.name)

    def test_no_wording_is_left_as_a_placeholder(self) -> None:
        self.assertNotIn("placeholder", self.source.lower())

    def test_the_first_task_link_leads_to_submitting_and_reviewing_a_task(self) -> None:
        target = next(link.get("href", "") for link in self.main.iter("a") if text(link) == "Your first task")
        section = next(part for part in self.main.iter("section") if f"#{part.get('aria-labelledby')}" == target)
        steps = " ".join(text(step) for step in next(section.iter("ol")))
        for part in ("title", "What should the agent do?", "Add to queue", "Accept: open pull request"):
            self.assertIn(part, steps)

    def test_no_branch_name_is_promised(self) -> None:
        # The name takes a prefix the reader can set, and a title unless the repository is public.
        self.assertNotIn("deck/<id>", text(self.main))

    def test_every_link_to_the_repository_names_the_release(self) -> None:
        tag = self.project["release_tag"]
        links = [link for link in self.links() if link.startswith("https://github.com/")]
        self.assertTrue(links)
        for link in links:
            self.assertRegex(link, rf"\A{re.escape(REPOSITORY)}/(tree|blob|releases/tag)/{re.escape(tag)}(/|#|\Z)")
        self.assertIn(f"{REPOSITORY}/tree/{tag}/docs", links)

    def test_both_ways_to_install_are_linked_and_given_as_commands(self) -> None:
        self.assertIn(LISTING, self.links())
        self.assertIn(f"{REPOSITORY}/releases/tag/{self.project['release_tag']}", self.links())
        version = self.project["release_tag"].removeprefix("v")
        commands = [text(code) for block in self.main.iter("pre") for code in block]
        self.assertEqual(
            commands,
            [f"code --install-extension {what}" for what in ("finkyagents.finkydeck", f"finkydeck-{version}.vsix")],
        )

    def test_name_is_the_heading_and_stands_alone_until_there_is_a_logo(self) -> None:
        name = next(part for part in self.main.iter("div") if "product-name" in classes(part))
        self.assertEqual([text(heading) for heading in name.findall("h1")], ["FinkyDeck"])
        logos = [image.get("src") for image in name.iter("img")]
        self.assertEqual(logos, [self.project["logo"]] if "logo" in self.project else [])

    def test_pictures_come_from_this_site_with_their_size_and_an_alternative(self) -> None:
        pictures = [image for figure in self.main.iter("figure") for image in figure.iter("img")]
        self.assertTrue(pictures)
        for picture in pictures:
            self.assertTrue(picture.get("src", "").startswith("/assets/img/finkydeck/"))
            drawing = (self.out / picture.get("src", "").removeprefix("/")).read_text(encoding="utf-8")
            size = ElementTree.fromstring(drawing)
            self.assertEqual((picture.get("width"), picture.get("height")), (size.get("width"), size.get("height")))
            self.assertIn("prefers-color-scheme: dark", drawing)
            self.assertTrue(picture.get("alt"))

    def test_a_run_that_did_not_happen_has_rows_of_its_own(self) -> None:
        rows = [[text(cell) for cell in row] for body in self.main.iter("tbody") for row in body]
        self.assertEqual([row[0].split(",")[0] for row in rows], ["Passed", "Failed", "Not run", "Not run"])
        self.assertEqual(len({row[2] for row in rows}), 4, "the Tests tab tells the four apart")
