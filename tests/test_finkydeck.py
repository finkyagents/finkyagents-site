import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from xml.etree import ElementTree

from test_components import ROOT, Tree, build, classes, tab_stops, text

REPOSITORY = "https://github.com/finkyagents/finkydeck-vscode"
LISTING = "https://marketplace.visualstudio.com/items?itemName=finkyagents.finkydeck"
# docs/images/finkydeck-mark.svg as v0.5.0 has it.
MARK = "3faff96d5c63667d76b93de6954c4a1869f7577cd64a02012c1b0578b91ad695"


# docs/images/task-page.png as v0.5.0 has it, and the lines of it that the page writes out as text.
SCREENSHOT = "7c9510f09d3831b5594a9ff453ab0e5e7f8a1af92a2b7f02e4c86894e6aaf126"
SHOWN = {
    "Add rate limiting to the public API",
    "Ready to accept, Codex approved",
    "app · Development",
    "Codex APPROVED, round 2: The limiter is correct; two suggestions on the header and the tests.",
    "suggestion · src/limits.ts:41",
    "Retry-After rounds down to whole seconds",
    "A client that waits exactly that long can arrive just before the refill.",
    "suggestion · src/limits.test.ts:12",
    "No test covers a bucket that refills mid-window",
    "A refill bug would still pass the suite.",
}
PICTURE = "/assets/img/finkydeck/task-page.png"


def as_shown(element: ElementTree.Element) -> str:
    """A line of the page's example as the screenshot has it, without the note that the data is made up."""
    return text(element).removesuffix(" · made-up data")


def png_size(path: Path) -> tuple[str, str]:
    """The width and height in the header of a PNG file, as the attributes of a picture write them."""
    header = path.read_bytes()[:24]
    return str(int.from_bytes(header[16:20])), str(int.from_bytes(header[20:24]))


def built(site: Path) -> tuple[str, str]:
    """The home page and the FinkyDeck page, built from the sources and the project list in a folder."""
    build.build(site / "src", site / "projects.toml", site / "_site", "/", "https://example.com")
    return tuple((site / "_site" / page).read_text(encoding="utf-8") for page in ("index.html", "finkydeck/index.html"))


class NewerCommitTest(unittest.TestCase):
    """A commit that is newer than release_tag, in a checkout of the extension beside the site."""

    def git(self, *command: str) -> None:
        # No configuration of the machine's: a signing key or a hook would get into the fixture.
        env = os.environ | {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        identity = ["-c", "user.name=Fixture", "-c", "user.email=fixture@example.com"]
        subprocess.run(["git", "-C", str(self.checkout), *identity, *command], env=env, check=True, capture_output=True)

    def commit(self, version: str) -> None:
        for path in ("docs/first-task.md", "docs/images/finkydeck-mark.svg", "vscode/package.json"):
            (self.checkout / path).parent.mkdir(parents=True, exist_ok=True)
            (self.checkout / path).write_text(f'{{"version": "{version}"}}', encoding="utf-8")
        self.git("add", ".")
        self.git("commit", "-q", "-m", version)

    def test_a_newer_commit_on_the_development_branch_changes_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            site = Path(folder) / "site"
            shutil.copytree(ROOT / "src", site / "src")
            shutil.copy(ROOT / "projects.toml", site)
            self.checkout = Path(folder) / "finkydeck-vscode"
            self.checkout.mkdir()
            self.git("init", "-q", "-b", "main")
            self.commit("0.5.0")
            self.git("tag", "v0.5.0")
            before = built(site)
            self.commit("0.6.0")
            # The build starts no program and opens no connection, so it has no other way to the commit.
            forbidden = AssertionError("the build reached outside its sources")
            with mock.patch("subprocess.Popen", side_effect=forbidden), mock.patch("socket.socket", side_effect=forbidden):
                after = built(site)
        self.assertEqual(after, before)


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

    def test_the_systems_are_those_of_the_release(self) -> None:
        self.assertNotIn("macOS only", text(self.main))
        for name in ("need", "limits"):
            self.assertRegex(text(self.section(name)), r"macOS (and|or) Windows.*Linux and WSL are not supported")
        self.assertIn("no sandbox", text(self.section("limits")), "a test command holds a task on Windows")

    def stages(self) -> list[ElementTree.Element]:
        return list(next(part for part in self.section("flow").iter("ol") if "flow" in classes(part)))

    def test_three_linked_stages_follow_the_opening(self) -> None:
        self.assertEqual(list(self.main)[1], self.section("flow"))
        self.assertEqual([[text(part) for part in stage.iter("h3")] for stage in self.stages()], [["Queue the task"], ["Read the change"], ["Your decision"]])
        links = [[link.get("href", "") for link in stage.iter("a")] for stage in self.stages()]
        self.assertIn("#first-task", links[0])
        self.assertIn("#inspect", links[1])
        self.assertTrue(links[2][-1].endswith("docs/first-task.md#what-each-button-does"))

    def test_each_stage_has_a_detail_of_the_task_in_the_opening(self) -> None:
        for stage in self.stages():
            details = [as_shown(line) for note in stage.iter("div") if "example-note" in classes(note) for line in note]
            self.assertTrue(details, text(stage))
            self.assertLessEqual(set(details), SHOWN)
        self.assertIn("made-up data", text(self.stages()[0]))

    def test_the_stages_tell_optional_steps_and_separate_decisions_apart(self) -> None:
        _, change, decision = self.stages()
        self.assertIn("Linting, the tests and the review are optional", text(change))
        choices = {text(next(choice.iter("strong"))): text(choice) for choice in next(decision.iter("ul"))}
        self.assertEqual(list(choices), ["Accept: open pull request", "Send back", "Reject, keep branch", "Merge pull request"])
        self.assertTrue(choices["Reject, keep branch"].startswith("Reject, keep branch, under More."), "it has no button of its own")
        self.assertIn("with anything not committed in it", choices["Reject, keep branch"])
        # The deck's App may not push a change to a workflow, so Accept can hold the task.
        held = "If it holds the task over GitHub Actions workflows instead, run the git push it shows, then press Retry and Accept."
        self.assertIn(held, choices["Accept: open pull request"])
        self.assertIn("as a second decision", choices["Merge pull request"])
        # GitHub refuses that merge from the deck's App.
        self.assertIn("changes a GitHub Actions workflow, you merge it on GitHub", choices["Merge pull request"])

    def test_the_summary_names_both_ways_to_start_a_task(self) -> None:
        for way in ("from a GitHub Project board", "or a task you write"):
            self.assertIn(way, self.project["summary"])

    def test_review_is_asked_only_for_what_the_task_has(self) -> None:
        # Skipped tests leave no Tests tab, and a skipped review, also after failed tests, no findings.
        for part in (self.stages()[1], self.section("inspect")):
            self.assertIn("Read the report and the changes.", text(part))
            self.assertIn("Check the test results in the Tests tab and the reviewer's findings, where there are any.", text(part))
            self.assertNotIn("Read the report, the Tests tab", text(part))

    def test_warnings_come_before_what_they_warn_of(self) -> None:
        page = text(self.main)
        for warning in ("Windows has no sandbox", "The worker runs as you", "it is not a sandbox", "Linux and WSL are not supported"):
            self.assertLess(page.index(warning), page.index("code --install-extension"), warning)
        first = text(self.section("first-task"))
        self.assertLess(first.index("On Windows leave it empty"), first.index("Add to queue"))

    def test_the_first_stage_enters_the_example_and_submits_it(self) -> None:
        queue = text(self.stages()[0])
        steps = ("Add rate limiting to the public API", "Enter that as Title.", "Under What should the agent do?, write what you want",
                 "“Limit how often one client may call the public API. Answer 429 with Retry-After.”", "Then press Add to queue.")
        places = [queue.index(step) for step in steps]
        self.assertEqual(places, sorted(places))

    def test_warnings_come_before_a_task_can_be_started(self) -> None:
        # A submitted task may start at once, or be held on Windows. The opening links past the limits.
        worker = ("The worker runs as you", "it is not a sandbox", "Run only issues you have read")
        windows = ("Windows has no sandbox", "Leave test and prepare empty there, or the task is held")
        for part, action, warnings in ((self.stages()[0], "Add to queue", worker + windows), (self.section("first-task"), "Start the deck", worker)):
            for warning in warnings:
                self.assertIn(warning, text(part))
                self.assertLess(text(part).index(warning), text(part).index(action), warning)

    def test_the_first_task_leaves_the_exercise_to_the_released_guide(self) -> None:
        self.assertEqual(self.commands("first-task"), [], "the prompt is kept in one place, the guide")
        guide = f"{REPOSITORY}/blob/{self.project['release_tag']}/docs/first-task.md"
        links = [link.get("href") for link in self.section("first-task").iter("a")]
        headings = ("", "#1-make-the-starting-repository", "#on-windows", "#3-queue-the-task", "#5-read-the-change")
        self.assertLessEqual({"#inspect", *(guide + heading for heading in headings)}, set(links))

    def test_windows_has_its_own_check(self) -> None:
        steps = [text(step) for step in next(self.section("first-task").iter("ol"))]
        check = next(step for step in steps if "exit code 0" in step)
        macos, windows = check.split("On Windows")
        self.assertRegex(macos, r"On macOS, Tests must say Passed")
        for part in ("no Tests tab", "py -m unittest -v", ".claude/worktrees/deck-<id>", "OK", "no sandbox"):
            self.assertIn(part, windows)
        self.assertLess(windows.index("with no sandbox"), windows.index("py -m unittest -v"))

    def test_the_status_column_is_not_said_of_a_failed_lint_run(self) -> None:
        # A failed lint run has a status line of its own, whatever the tests of an earlier round said.
        headings = [text(cell) for head in self.main.iter("thead") for row in head for cell in row]
        self.assertIn("Status line, if lint did not fail", headings)

    def test_the_first_task_link_leads_to_submitting_and_reviewing_a_task(self) -> None:
        target = next(link.get("href", "") for link in self.main.iter("a") if text(link) == "Your first task")
        section = next(part for part in self.main.iter("section") if f"#{part.get('aria-labelledby')}" == target)
        steps = " ".join(text(step) for step in next(section.iter("ol")))
        for part in ("New task", "Add to queue", "Accept: open pull request"):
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
        for base in ("/", "/preview/"):
            with self.subTest(base=base), tempfile.TemporaryDirectory() as folder:
                out = Path(folder) / "site"
                build.build(ROOT / "src", ROOT / "projects.toml", out, base, "https://example.com")
                home = Tree((out / "index.html").read_text(encoding="utf-8")).root
                page = Tree((out / "finkydeck" / "index.html").read_text(encoding="utf-8")).root
                cards = {card.get("id", ""): card for card in home.iter("li") if "card" in classes(card)}
                card = cards.pop("finkydeck")
                for place, heading in ((next(page.iter("main")), "h1"), (card, "h3")):
                    name = next(part for part in place.iter("div") if "product-name" in classes(part))
                    self.assertEqual([text(part) for part in name.findall(heading)], ["FinkyDeck"])
                    # The name is beside it, so the image has none of its own.
                    images = [(image.get("src"), image.get("alt")) for image in name.iter("img")]
                    self.assertEqual(images, [(base + logo.removeprefix("/"), "")])
                self.assertTrue((out / logo.removeprefix("/")).is_file())
                links = [(text(link), link.get("href")) for link in card.iter("a")]
                self.assertEqual(links, [("About FinkyDeck", f"{base}finkydeck/")])
                self.assertEqual([slug for slug, other in cards.items() if any(other.iter("img"))], [])

    def test_pictures_come_from_this_site_with_their_size_and_an_alternative(self) -> None:
        pictures = [image for figure in self.main.iter("figure") for image in figure.iter("img")]
        self.assertTrue(pictures)
        sources = [source for figure in self.main.iter("figure") for source in figure.iter("source")]
        for picture in pictures + sources:
            address = picture.get("src") or picture.get("srcset", "")
            self.assertTrue(address.startswith("/assets/img/finkydeck/"), address)
            file = self.out / address.removeprefix("/")
            self.assertEqual((picture.get("width"), picture.get("height")), png_size(file))
            self.assertLess(file.stat().st_size, 200_000, address)
        for picture in pictures:
            self.assertTrue(picture.get("alt"))

    def test_the_picture_is_the_screenshot_of_the_release_with_a_closer_crop_for_phones(self) -> None:
        self.assertEqual(hashlib.sha256((ROOT / "src" / PICTURE.removeprefix("/")).read_bytes()).hexdigest(), SCREENSHOT)
        frame = next(self.section("inspect").iter("picture"))
        source, image = frame
        self.assertEqual((source.tag, image.tag, image.get("src")), ("source", "img", PICTURE))
        self.assertEqual(source.get("media"), "(width < 41rem)")
        # Narrow enough for the buttons to be read on a phone.
        self.assertLess(int(source.get("width", "0")), int(image.get("width", "0")) / 2)
        self.assertFalse((self.out / "assets/img/finkydeck/task-page.svg").exists(), "the redrawn picture is retired")

    def test_the_opening_shows_the_product_its_install_link_and_an_example(self) -> None:
        opening = next(self.main.iter("section"))
        self.assertTrue([image for image in opening.iter("img") if "product-logo" in classes(image)])
        self.assertEqual([text(part) for part in opening.iter("span") if "notice" in classes(part)], ["Preview", "macOS and Windows"])
        self.assertEqual([link.get("href") for link in opening.iter("a")], [LISTING, "#first-task", "#inspect"])
        self.assertEqual(len([part for part in opening.iter("figure") if "example" in classes(part)]), 1)
        # Nothing in the first view waits for a scroll or for a file as large as the whole picture.
        self.assertEqual([image.get("src") for image in opening.iter("img") if image.get("loading") or "task-page" in image.get("src", "")], [])

    def test_the_example_is_the_task_of_the_full_picture_and_says_it_is_made_up(self) -> None:
        example = next(part for part in self.main.iter("figure") if "example" in classes(part))
        self.assertIn("made-up data", text(example.findall("figcaption")[0]))
        frame = next(part for part in example if "example-frame" in classes(part))
        self.assertEqual(tab_stops(frame), [])
        controls = [part for part in frame.iter() if "example-controls" in classes(part)]
        buttons = {button for row in controls for button in row.iter()}
        shown = {as_shown(part) for part in frame.iter() if part.tag in {"p", "span"} and part not in buttons}
        self.assertLessEqual(shown, SHOWN)
        # The task's title and buttons alone would not show a review.
        self.assertTrue([line for line in shown if line.startswith("Codex APPROVED")])
        self.assertIn("Retry-After rounds down to whole seconds", shown)

    def test_the_example_and_the_picture_have_the_buttons_of_the_release_under_the_task(self) -> None:
        buttons = ["Accept: open pull request", "Send back", "More"]
        frame = next(part for part in self.main.iter("div") if "example-frame" in classes(part))
        head, controls, *_ = frame
        self.assertIn("example-head", classes(head))
        self.assertIn("example-controls", classes(controls), "the buttons are not a part of the task's heading")
        self.assertEqual([text(control) for control in controls], buttons)
        picture = next(image for image in self.main.iter("img") if "task-page" in image.get("src", ""))
        self.assertIn("the Accept, Send back and More buttons", picture.get("alt", ""))

    def test_the_example_does_not_let_ready_pass_for_tested(self) -> None:
        example = next(part for part in self.main.iter("figure") if "example" in classes(part))
        self.assertIn("Ready to accept", text(example))
        self.assertIn("It does not mean that tests passed.", text(example))

    def test_the_full_picture_is_shown_once_and_opens_at_full_size_under_what_to_inspect(self) -> None:
        picture = PICTURE
        inspect = self.section("inspect")
        for part in (self.main, inspect):
            self.assertEqual([image.get("src") for image in part.iter("img")].count(picture), 1)
            self.assertEqual([link.get("href") for link in part.iter("a")].count(picture), 1)

    def test_the_headings_keep_their_anchors(self) -> None:
        anchors = [heading.get("id") for heading in self.main.iter("h2")]
        self.assertEqual(anchors, ["flow", "need", "limits", "install", "first-task", "inspect", "more"])

    def test_a_run_that_did_not_happen_has_rows_of_its_own(self) -> None:
        rows = [[text(cell) for cell in row] for body in self.main.iter("tbody") for row in body]
        self.assertEqual([row[0].split(",")[0] for row in rows], ["Passed", "Failed", "Not run", "Not run"])
        self.assertEqual(len({row[2] for row in rows}), 4, "the Tests tab tells the four apart")
