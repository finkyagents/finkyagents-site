import hashlib
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from xml.etree import ElementTree

from test_components import ROOT, Tree, build, classes, text

REPOSITORY = "https://github.com/finkyagents/finkydeck-vscode"
LISTING = "https://marketplace.visualstudio.com/items?itemName=finkyagents.finkydeck"
# docs/images/finkydeck-mark.svg as v0.4.0 has it.
MARK = "3faff96d5c63667d76b93de6954c4a1869f7577cd64a02012c1b0578b91ad695"
# The prompt of docs/first-task.md, whose starting files and expected result go with these words.
PROMPT = (
    "Add tests to test_slug.py for slugify in slug.py: an empty string, leading and trailing spaces, and repeated "
    "separators. Do not change slug.py. Run `python3 -m unittest -v` and make it pass."
)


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

    def section(self, name: str) -> ElementTree.Element:
        return next(part for part in self.main.iter("section") if part.get("aria-labelledby") == name)

    def commands(self, name: str) -> list[str]:
        return [text(code) for block in self.section(name).iter("pre") for code in block]

    def test_page_is_kept_out_of_search_engines(self) -> None:
        # Being linked from the home page and being indexed are two approvals.
        self.assertIn(build.NOINDEX, self.source)
        self.assertNotIn("https://example.com/finkydeck/", self.listed)

    def test_page_that_no_card_links_to_is_not_linked(self) -> None:
        if self.project.get("page"):
            self.skipTest("the card links to the page")
        for path in self.out.rglob("*.html"):
            if path.parent.name != "finkydeck":
                self.assertNotIn('href="/finkydeck/', path.read_text(encoding="utf-8"), path.name)

    def test_no_placeholder_wording_and_no_branch_name_is_promised(self) -> None:
        self.assertNotIn("placeholder", self.source.lower())
        # The name takes a prefix the reader can set, and a title unless the repository is public.
        self.assertNotIn("deck/<id>", text(self.main))

    def test_the_only_version_named_is_the_release(self) -> None:
        version = self.project["release_tag"].removeprefix("v")
        self.assertEqual(set(re.findall(r"\d+\.\d+\.\d+", text(self.main))), {version})

    def test_the_build_asks_no_one_what_is_new(self) -> None:
        # So a commit or a release that is newer than release_tag cannot change a page.
        with tempfile.TemporaryDirectory() as folder, mock.patch("socket.socket", side_effect=AssertionError("network")):
            build.build(ROOT / "src", ROOT / "projects.toml", Path(folder) / "site", "/", "https://example.com")
            again = (Path(folder) / "site" / "finkydeck" / "index.html").read_text(encoding="utf-8")
        self.assertEqual(again, self.source)

    def test_the_systems_are_those_of_the_release(self) -> None:
        self.assertNotIn("macOS only", text(self.main))
        for name in ("need", "limits"):
            self.assertRegex(text(self.section(name)), r"macOS (and|or) Windows.*Linux and WSL are not supported")
        self.assertIn("no sandbox", text(self.section("limits")), "a test command holds a task on Windows")

    def test_the_first_task_is_the_one_of_the_released_guide(self) -> None:
        self.assertEqual(self.commands("first-task"), [PROMPT])
        guide = f"{REPOSITORY}/blob/{self.project['release_tag']}/docs/first-task.md"
        self.assertIn(guide, [link.get("href") for link in self.section("first-task").iter("a")])
        steps = text(next(self.section("first-task").iter("ol")))
        for part in ("python3 -m unittest -v", "Cover three slugify cases", "Passed", "exit code 0", "test_slug.py"):
            self.assertIn(part, steps)

    def test_the_first_task_link_leads_to_submitting_and_reviewing_a_task(self) -> None:
        target = next(link.get("href", "") for link in self.main.iter("a") if text(link) == "Your first task")
        section = next(part for part in self.main.iter("section") if f"#{part.get('aria-labelledby')}" == target)
        steps = " ".join(text(step) for step in next(section.iter("ol")))
        for part in ("title", "What should the agent do?", "Add to queue", "Accept: open pull request"):
            self.assertIn(part, steps)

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
        self.assertEqual(self.commands("install"), [f"code --install-extension {what}" for what in ("finkyagents.finkydeck", f"finkydeck-{version}.vsix")])

    def test_the_released_mark_stands_beside_the_name_on_the_card_and_the_page(self) -> None:
        logo = self.project["logo"]
        self.assertEqual(hashlib.sha256((ROOT / "src" / logo.removeprefix("/")).read_bytes()).hexdigest(), MARK)
        home = Tree((self.out / "index.html").read_text(encoding="utf-8")).root
        cards = {card.get("id", ""): card for card in home.iter("li") if "card" in classes(card)}
        for place, heading in ((self.main, "h1"), (cards.pop("finkydeck"), "h3")):
            with self.subTest(heading):
                name = next(part for part in place.iter("div") if "product-name" in classes(part))
                self.assertEqual([text(part) for part in name.findall(heading)], ["FinkyDeck"])
                # The name is beside it, so the image has none of its own.
                self.assertEqual([(image.get("src"), image.get("alt")) for image in name.iter("img")], [(logo, "")])
        self.assertEqual([slug for slug, card in cards.items() if any(card.iter("img"))], [])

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
