import contextlib
import io
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_release
from test_components import ROOT, Tree, build, check_site, text
from test_release import build_docs, check_release, contents, promote_docs

SITE = "https://example.org"
# A project's page that names no guide, for docs that hold no more than their first page.
PAGE = """<!doctype html>
<html lang="en">
<head>
<!-- include: head -->
<title>Other</title>
</head>
<body>
<!-- include: header -->
<main id="main"><h1>{{ name }}</h1><ul>{{ docs_link }}</ul></main>
<!-- include: footer -->
</body>
</html>
"""


# No project of these lists is featured, so the home page opens with the way to all of them.
HERO = [("Projects", "#projects")]
# The Markdown of the FinkyDeck release that is listed: each file's heading, then those of its sections. This
# and the addresses below are written out, not read from projects.toml, so that a wrong path there is noticed.
RELEASED = {
    "docs/getting-started.md": ("Get started", "What each system runs"),
    "docs/getting-started/agent-assisted-setup.md": ("Set up with an agent's help",),
    "docs/first-task.md": ("Your first development task", "1. Make the starting repository", "3. Queue the task", "4. Check the test run", "5. Read the change", "What each button does", "On Windows"),
    "docs/board.md": ("The board",),
    "docs/workflows.md": ("Workflows", "How a task moves"),
    "docs/public-private.md": ("Public code, private issues",),
    "docs/privacy.md": ("What FinkyDeck sends where",),
    "docs/settings.md": ("Settings", "Workflows, models and effort", "Which model and effort runs", "Skills from outside the repository"),
    "docs/api.md": ("The deck's API",),
    "vscode/README.md": ("FinkyDeck", "Troubleshooting"),
    "SECURITY.md": ("Security policy",),
}
# Where each listed guide is in the hosted docs, below /docs/finkydeck/.
HOSTED = {
    "Get started": "getting-started/",
    "Set up with an agent's help": "getting-started/agent-assisted-setup/",
    "Your first development task": "first-task/",
    "The board": "board/",
    "Workflows": "workflows/",
    "Public code, private issues": "public-private/",
    "What FinkyDeck sends where": "privacy/",
    "Settings": "settings/",
    "Workflows, models and effort": "settings/#workflows-models-and-effort",
    "Which model and effort runs": "settings/#which-model-and-effort-runs",
    "Skills from outside the repository": "settings/#skills-from-outside-the-repository",
    "The deck's API": "api/",
}
# The listed guides that the hosted docs do not hold, as files of the repository at the pinned release.
ON_GITHUB = {"Troubleshooting": "vscode/README.md#troubleshooting", "Security policy": "SECURITY.md"}
# The guides that the FinkyDeck page links to, in its order: the words of the link, the file and its place in the
# hosted docs, below /docs/finkydeck/.
NAMED = [
    ("Workflows", "docs/workflows.md#how-a-task-moves", "workflows/#how-a-task-moves"),
    ("What each button does", "docs/first-task.md#what-each-button-does", "first-task/#what-each-button-does"),
    ("What each system runs", "docs/getting-started.md#what-each-system-runs", "getting-started/#what-each-system-runs"),
    ("Security policy", "SECURITY.md", ""),
    ("Your first development task", "docs/first-task.md", "first-task/"),
    ("starting repository", "docs/first-task.md#1-make-the-starting-repository", "first-task/#1-make-the-starting-repository"),
    ("the guide's steps for Windows", "docs/first-task.md#on-windows", "first-task/#on-windows"),
    ("Queue the task", "docs/first-task.md#3-queue-the-task", "first-task/#3-queue-the-task"),
    ("Read the change", "docs/first-task.md#5-read-the-change", "first-task/#5-read-the-change"),
    ("Get started", "docs/getting-started.md", "getting-started/"),
    ("About the board", "docs/board.md", "board/"),
]
# The guides that the docs index offers for FinkyDeck, in its order: where to start, then the shortcuts.
OFFERED = ["Get started", "Set up with an agent's help", "Your first development task", "Settings", "Which model and effort runs", "Troubleshooting"]


def entry(project: dict) -> str:
    """The project as projects.toml has it. TOML writes these values as JSON does, but for the sign after a key."""
    lines = (f"{key} = {json.dumps(value)}\n" for key, value in project.items())
    return "[[project]]\n" + "".join(lines).replace('": ', '" = ')


class RoutesTest(test_release.ReleaseTest):
    """The site's own pages, deployed with the docs of projects that are pinned, or not, in projects.toml."""

    def setUp(self) -> None:
        super().setUp()
        self.src = self.work / "src"
        shutil.rmtree(self.src)
        shutil.copytree(ROOT / "src", self.src)
        (self.src / "pages/finkydeck/index.html").write_text(PAGE, encoding="utf-8")

    def project(self, slug: str = "finkydeck", pin: str = "", fallback: bool = True) -> dict:
        project = {**self.fallback(), "slug": slug, "name": slug.title(), "page": True}
        project["guides"] = [{"title": "Start", "path": "docs/index.md"}, {"title": "Settings", "path": "docs/settings.md"}]
        if not fallback:
            del project["docs_fallback"]
        return project | ({"docs_tag": pin, "docs_commit": self.git("rev-parse", pin)} if pin else {})

    def deploy(self, base: str, *projects: dict, noindex: bool = False, renderer: bool = False) -> dict[str, bytes]:
        """Build, check and promote, as the deploy does. Returns the files of the site."""
        other = self.src / "pages" / "other" / "index.html"
        shutil.rmtree(other.parent, ignore_errors=True)
        if "other" in [project["slug"] for project in projects]:
            other.parent.mkdir()
            other.write_text(PAGE, encoding="utf-8")
        listed = self.work / "projects.toml"
        listed.write_text("".join(map(entry, projects)), encoding="utf-8")
        build.build(self.src, listed, self.site, base, SITE, noindex)
        self.assertEqual(check_site.check(self.site, base), [])
        with mock.patch.object(build_docs, "render", build_docs.render if renderer else test_release.render):
            promote_docs.promote(build.load_projects(listed), self.site, base, SITE, noindex, self.source, self.src)
        return contents(self.site)

    def links(self, page: str, part: str) -> list[tuple[str, str]]:
        """The text and address of each link in the first such element of a page."""
        element = next(Tree((self.site / page).read_text(encoding="utf-8")).root.iter(part))
        return [(text(link), link.get("href", "")) for link in element.iter("a")]

    def headings(self) -> list[str]:
        """The projects that the docs index names, each with a release."""
        return [text(heading) for heading in Tree((self.site / "docs/index.html").read_text(encoding="utf-8")).root.iter("h2")]

    def docs_links(self, page: str) -> list[str]:
        """Where the page's header and footer lead for docs."""
        return [address for part in ("header", "footer") for name, address in self.links(page, part) if name == "Docs"]

    def check_unpinned(self, base: str) -> None:
        """No hosted docs and nothing that names a route of theirs: only the docs index, which leads to GitHub."""
        files = contents(self.site)
        self.assertEqual([name for name in files if name.startswith("docs/")], ["docs/index.html"])
        for name, content in files.items():
            # The addresses on GitHub hold a docs folder too, but do not start with it.
            self.assertNotRegex(content, rf"""["(>]({SITE})?{base}docs/[a-z]""".encode(), name)
        for page in (name for name in files if name.endswith(".html")):
            self.assertEqual(self.docs_links(page), [f"{base}docs/"] * 2, page)
        self.assertNotIn(f"]({base}docs/", files["llms.txt"].decode())
        self.assertEqual(self.links("index.html", "section"), HERO)
        index = files["llms.txt"].decode()
        self.assertIn("- [Finkydeck documentation](https://github.com/example/sample/tree/v0.3.0/docs)\n", index)
        self.assertNotIn("Other documentation", index)

    def second_release(self) -> None:
        self.commit("Guides of 0.4.0")
        self.git("tag", "v0.4.0")
        self.publish("v0.4.0")

    def test_without_a_pin_each_project_keeps_its_fallback(self) -> None:
        for base in ("/", "/preview/"):
            with self.subTest(base):
                self.deploy(base, self.project(), self.project("other", fallback=False))
                self.check_unpinned(base)
                fallback = ("Guides for v0.3.0", "https://github.com/example/sample/tree/v0.3.0/docs")
                self.assertIn(fallback, self.links("finkydeck/index.html", "main"))
                self.assertEqual(self.links("other/index.html", "main"), [])

    def test_fallbacks_alone_have_a_docs_index_and_a_site_without_docs_has_none(self) -> None:
        offered = {"docs_start": "docs/index.md", "docs_shortcuts": ["docs/settings.md"]}
        blob, tree = "https://github.com/example/sample/blob/v0.3.0/docs", "https://github.com/example/sample/tree/v0.3.0/docs"
        for base in ("/", "/preview/"):
            with self.subTest(base):
                self.deploy(base, self.project() | offered, self.project("other", fallback=False))
                expected = [("Start", f"{blob}/index.md"), ("Settings", f"{blob}/settings.md"), ("Guides for v0.3.0", tree)]
                self.assertEqual(self.links("docs/index.html", "main"), expected)
                self.assertEqual(self.headings(), ["Finkydeck · v0.3.0"])
                files = self.deploy(base, self.project(fallback=False) | offered)
                self.assertNotIn("docs/index.html", files)
                self.assertEqual(self.docs_links("index.html"), ["#", "#"])

    def test_a_pin_routes_its_own_project_and_no_other(self) -> None:
        for base in ("/", "/preview/"):
            for fallback in (True, False):
                with self.subTest(base, fallback=fallback):
                    files = self.deploy(base, self.project(pin="v0.3.0", fallback=fallback), self.project("other", fallback=fallback))
                    for page in ("index.html", "404.html", "finkydeck/index.html", "other/index.html", "docs/index.html"):
                        self.assertEqual(self.docs_links(page), [f"{base}docs/"] * 2, page)
                    self.assertEqual(self.links("index.html", "section"), HERO)
                    index = files["docs/index.html"].decode()
                    self.assertEqual(index.count(f'<a href="{base}docs/" aria-current="page">'), 2)
                    self.assertEqual(text(next(Tree(index).root.iter("h1"))), "Documentation")
                    self.assertIn(("Guides for v0.3.0", f"{base}docs/finkydeck/"), self.links("finkydeck/index.html", "main"))
                    self.assertNotIn(b"/tree/v0.3.0/docs", files["finkydeck/index.html"])
                    others = [("Guides for v0.3.0", "https://github.com/example/sample/tree/v0.3.0/docs")] if fallback else []
                    self.assertEqual(self.links("other/index.html", "main"), others)
                    self.assertEqual(self.links("docs/index.html", "main"), [("Guides for v0.3.0", f"{base}docs/finkydeck/"), *others])
                    self.assertEqual(self.headings(), ["Finkydeck · v0.3.0", "Other · v0.3.0"][: 1 + len(others)])
                    self.assertEqual([name for name, content in files.items() if b"docs/other/" in content], [])

    def test_the_agent_index_names_the_docs_that_are_there(self) -> None:
        raw = "https://raw.githubusercontent.com/example/sample/refs/tags/v0.3.0/docs"
        for base in ("/", "/preview/"):
            with self.subTest(base):
                files = self.deploy(base, self.project(pin="v0.3.0"), self.project("other"))
                site, pinned, other = files["llms.txt"].decode().split("\n## ")[1:]
                self.assertIn(f"- [Home]({base})\n- [Documentation]({base}docs/)", site)
                self.assertIn(f"- [Start]({base}docs/finkydeck/)", pinned)
                self.assertNotIn("Settings", pinned, "the hosted docs have no such page")
                fallback = "- [Other documentation](https://github.com/example/sample/tree/v0.3.0/docs)"
                self.assertIn(f"{fallback}\n- [Start]({raw}/index.md)\n- [Settings]({raw}/settings.md)", other)
                self.assertNotIn("/tree/", pinned)
                self.assertEqual([name for name in files if name.endswith("/llms.txt")], ["docs/finkydeck/llms.txt"])

    def test_the_release_shown_is_the_one_of_the_docs(self) -> None:
        self.second_release()
        self.deploy("/", self.project(pin="v0.4.0"), self.project("other", pin="v0.3.0"))
        entries = [("Guides for v0.4.0", "/docs/finkydeck/"), ("Guides for v0.3.0", "/docs/other/")]
        self.assertEqual(self.links("docs/index.html", "main"), entries)
        self.assertEqual(self.headings(), ["Finkydeck · v0.4.0", "Other · v0.3.0"])
        self.assertIn(("Guides for v0.4.0", "/docs/finkydeck/"), self.links("finkydeck/index.html", "main"))

    def test_a_heading_that_the_pinned_release_lacks_is_not_linked(self) -> None:
        self.commit("# Guides\n\n## Added later\n")
        self.git("tag", "v0.4.0")
        self.publish("v0.4.0")
        project = {**self.project(pin="v0.3.0"), **self.fallback("v0.4.0"), "slug": "finkydeck", "name": "Finkydeck"}
        project["guides"] = [{"title": "Added later", "path": "docs/index.md#added-later"}]
        files = self.deploy("/", project)
        for name in ("llms.txt", "docs/finkydeck/llms.txt"):
            self.assertNotIn(b"#added-later", files[name], name)
            self.assertIn(b"- [Finkydeck documentation](/docs/finkydeck/)", files[name], name)

    def test_removing_a_pin_removes_every_trace_of_its_route(self) -> None:
        for base in ("/", "/preview/"):
            with self.subTest(base):
                other = self.project("other", fallback=False)
                before = self.deploy(base, self.project(), other)
                self.assertNotEqual(self.deploy(base, self.project(pin="v0.3.0"), other), before)
                self.assertEqual(self.deploy(base, self.project(), other), before)
                self.check_unpinned(base)
                # The server answers a retired address with this page at any depth, so no link of it is relative.
                missing = [link for part in ("header", "main", "footer") for _, link in self.links("404.html", part)]
                self.assertEqual([link for link in missing if not link.startswith((base, "#", "https://"))], [])

    def listed(self) -> dict:
        """FinkyDeck as the site's own list has it, with its own page, read from a repository here whose releases hold
        the listed guides."""
        shutil.copy(ROOT / "src/pages/finkydeck/index.html", self.src / "pages/finkydeck")
        project = next(project for project in build.load_projects(ROOT / "projects.toml") if project["slug"] == "finkydeck")
        if "docs_tag" not in project:
            self.skipTest("FinkyDeck has no docs pin")
        for path, (title, *sections) in RELEASED.items():
            (self.repository / path).parent.mkdir(parents=True, exist_ok=True)
            self.commit("\n\n".join([f"# {title}", *(f"## {section}" for section in sections)]) + "\n", path)
        for tag in {project["docs_tag"], project["release_tag"]}:
            self.git("tag", "--force", tag)
            self.publish(tag)
        fallback = self.fallback(project["release_tag"])
        moved = {key: fallback[key] for key in ("repository", "docs_fallback") if key in project}
        return {**project, **moved, "docs_commit": self.git("rev-parse", project["docs_tag"])}

    def test_the_listed_pin_hosts_every_guide_and_can_be_taken_out(self) -> None:
        project = self.listed()
        unpinned = {key: value for key, value in project.items() if key not in ("docs_tag", "docs_commit")}
        raw = f"https://raw.githubusercontent.com/{project['repository']}/refs/tags/{project['docs_tag']}/"
        outside = {title: raw + path for title, path in ON_GITHUB.items()}
        for base in ("/", "/preview/"):
            with self.subTest(base):
                before = self.deploy(base, unpinned)
                files = self.deploy(base, project, renderer=True)
                self.assertIn((f"Guides for {project['docs_tag']}", f"{base}docs/finkydeck/"), self.links("finkydeck/index.html", "main"))
                expected = {title: f"{base}docs/finkydeck/{route}" for title, route in HOSTED.items()} | outside
                for name in ("llms.txt", "docs/finkydeck/llms.txt"):
                    links = dict(re.findall(r"(?m)^- \[(.*)\]\((.*)\)$", files[name].decode()))
                    self.assertEqual({guide["title"]: links.get(guide["title"]) for guide in project["guides"]}, expected, name)
                self.assertEqual(self.deploy(base, unpinned), before)
                self.assertEqual([name for name in before if name.startswith("docs/")], ["docs/index.html"])
                self.assertEqual([name for name, content in before.items() if f"{base}docs/finkydeck/".encode() in content], [])

    def guide_links(self) -> list[tuple[str, str]]:
        """The links of the FinkyDeck page to single guides, wherever they are."""
        return [link for link in self.links("finkydeck/index.html", "main") if re.search(r"/blob/|/docs/finkydeck/.", link[1])]

    def at(self, tag: str) -> dict:
        """The keys of a project whose page describes this release."""
        self.publish(tag)
        return {key: self.fallback(tag)[key] for key in ("release_tag", "docs_fallback")}

    def test_the_finkydeck_page_opens_each_guide_where_its_release_is(self) -> None:
        pinned = self.listed()
        pinned |= self.at(pinned["docs_tag"])
        self.git("tag", "v99.0.0")
        newer = pinned | self.at("v99.0.0")
        unpinned = {key: value for key, value in pinned.items() if key not in ("docs_tag", "docs_commit")}
        blob = "https://github.com/example/sample/blob/"
        for base in ("/", "/preview/"):
            hosted = [(name, f"{base}docs/finkydeck/{route}" if route else f"{blob}{pinned['docs_tag']}/{path}") for name, path, route in NAMED]
            for project, expected in (
                (pinned, hosted),
                (unpinned, [(name, f"{blob}{pinned['docs_tag']}/{path}") for name, path, _ in NAMED]),
                (newer, [(name, f"{blob}v99.0.0/{path}") for name, path, _ in NAMED]),
            ):
                with self.subTest(base, release=project["release_tag"], pin=project.get("docs_tag")):
                    self.deploy(base, project, renderer=True)
                    self.assertEqual(self.guide_links(), expected)
            # The hosted docs stay in reach under the release they are of.
            links = self.links("finkydeck/index.html", "main")
            self.assertIn((f"Guides for {pinned['docs_tag']}", f"{base}docs/finkydeck/"), links)
            self.assertIn(("Source of v99.0.0", "https://github.com/example/sample/tree/v99.0.0"), links)
            self.assertIn(("release v99.0.0", "https://github.com/example/sample/releases/tag/v99.0.0"), links)

    def test_the_docs_index_opens_the_start_and_each_shortcut_at_the_release_of_the_docs(self) -> None:
        pinned = self.listed()
        self.git("tag", "v99.0.0")
        # The page has moved on to a newer release than the hosted docs, which the index lists.
        pinned |= self.at("v99.0.0")
        other = {key: value for key, value in pinned.items() if key not in ("docs_tag", "docs_commit")} | {"slug": "other", "name": "Other"}
        del other["featured"]
        paths = {guide["title"]: guide["path"] for guide in pinned["guides"]}
        tag, github = pinned["docs_tag"], "https://github.com/example/sample"
        for base in ("/", "/preview/"):
            with self.subTest(base):
                self.deploy(base, pinned, other, renderer=True)
                hosted = {title: f"{base}docs/finkydeck/{route}" for title, route in HOSTED.items()}
                hosted |= {title: f"{github}/blob/{tag}/{path}" for title, path in ON_GITHUB.items()}
                self.assertEqual(self.links("docs/index.html", "main"), [
                    *((title, hosted[title]) for title in OFFERED), (f"Guides for {tag}", f"{base}docs/finkydeck/"),
                    *((title, f"{github}/blob/v99.0.0/{paths[title]}") for title in OFFERED), ("Guides for v99.0.0", f"{github}/tree/v99.0.0/docs"),
                ])
                self.assertEqual(self.headings(), [f"FinkyDeck · {tag}", "Other · v99.0.0"])
                # The first task leads on to the steps that check its tests and read its change.
                route = dict(self.links("docs/index.html", "main")[: len(OFFERED)])["Your first development task"].removeprefix(base)
                steps = {part.get("id"): text(part) for part in Tree((self.site / route / "index.html").read_text(encoding="utf-8")).root.iter("h2")}
                for step, heading in (("4-check-the-test-run", "4. Check the test run"), ("5-read-the-change", "5. Read the change")):
                    self.assertIn(heading, steps[step])

    def test_the_docs_index_leaves_out_a_guide_that_the_hosted_docs_lack(self) -> None:
        plain = self.project(pin="v0.3.0")
        index = self.deploy("/", plain)["llms.txt"]
        for start, shortcuts, offered in (
            ("docs/index.md", ["docs/settings.md"], ["Start"]),
            ("docs/settings.md", ["docs/index.md"], ["Start"]),
            ("docs/settings.md", ["docs/settings.md"], []),
        ):
            with self.subTest(start, shortcuts=shortcuts):
                files = self.deploy("/", plain | {"docs_start": start, "docs_shortcuts": shortcuts})
                self.assertEqual([name for name, _ in self.links("docs/index.html", "main")], [*offered, "Guides for v0.3.0"])
                page = files["docs/index.html"].decode()
                # A shortcut does not take the place of a start that is missing, and no empty list is left.
                self.assertEqual(page.count("button-primary"), start == "docs/index.md")
                self.assertEqual(page.count("shortcuts"), shortcuts == ["docs/index.md"])
                self.assertEqual(files["llms.txt"], index)

    def test_a_shortcut_that_the_release_lacks_is_left_off_the_docs_index(self) -> None:
        plain = self.project() | {"docs_start": "docs/index.md", "docs_shortcuts": ["docs/settings.md"]}
        listed, unavailable = self.work / "projects.toml", self.work / "unavailable.json"
        for pin in ("", "v0.3.0"):
            with self.subTest(pin=pin):
                # Outside docs/, so that a pinned project opens it on GitHub too.
                project = plain | (self.project(pin=pin) if pin else {})
                project["guides"] = [*plain["guides"], {"title": "Gone", "path": "SECURITY.md"}]
                project["docs_shortcuts"] = ["SECURITY.md", "docs/index.md"]
                listed.write_text(entry(project), encoding="utf-8")
                with mock.patch.object(check_release, "ROOT", self.work), contextlib.redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(check_release.main(self.source, True, unavailable), 0)
                self.assertIn("v0.3.0 has no SECURITY.md", output.getvalue())
                build.build(self.src, listed, self.site, "/", SITE, unavailable=unavailable)
                if pin:
                    with mock.patch.object(build_docs, "render", test_release.render):
                        promote_docs.promote(build.load_projects(listed, unavailable), self.site, "/", SITE, False, self.source, self.src)
                self.assertEqual([name for name, _ in self.links("docs/index.html", "main")], ["Start", "Start", "Guides for v0.3.0"])

    def test_the_command_line_build_and_promotion_leave_out_what_the_check_found(self) -> None:
        unavailable = self.work / "unavailable.json"
        unavailable.write_text(json.dumps({"finkydeck": ["docs/getting-started.md", "docs/first-task.md"]}), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(build.main(["--out", str(self.site), "--unavailable", str(unavailable)]), 0)
        names = [name for name, _ in self.links("docs/index.html", "main")]
        self.assertNotIn("Get started", names)
        self.assertNotIn("Your first development task", names)
        self.assertIn("Settings", names)
        with mock.patch.object(promote_docs, "promote", return_value=[]) as promoted, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(promote_docs.main(["--site", str(self.site), "--unavailable", str(unavailable)]), 0)
        project = next(project for project in promoted.call_args.args[0] if project["slug"] == "finkydeck")
        self.assertNotIn("docs/first-task.md", build.offered(project))

    def test_docs_without_a_heading_that_the_page_names_are_not_promoted(self) -> None:
        project = self.listed()
        headings = (f"## {heading}\n" for heading in RELEASED["docs/first-task.md"][1:] if heading != "On Windows")
        self.commit("\n".join(("# Your first development task\n", *headings)), "docs/first-task.md")
        self.git("tag", "v99.0.0")
        project |= self.at("v99.0.0") | {"docs_tag": "v99.0.0", "docs_commit": self.git("rev-parse", "v99.0.0")}
        with self.assertRaisesRegex(build.BuildError, "finkydeck/index.html: the hosted docs of v99.0.0 have no docs/first-task.md#on-windows"):
            self.deploy("/", project, renderer=True)
        self.assertEqual([name for name in contents(self.site) if name.startswith("docs/")], ["docs/index.html"])
        self.assertTrue(all("/blob/v99.0.0/" in address for _, address in self.guide_links()))

    def test_removing_one_of_two_pins_keeps_the_other(self) -> None:
        self.deploy("/", self.project(pin="v0.3.0"), self.project("other", pin="v0.3.0"))
        files = self.deploy("/", self.project(), self.project("other", pin="v0.3.0"))
        entries = [("Guides for v0.3.0", "https://github.com/example/sample/tree/v0.3.0/docs"), ("Guides for v0.3.0", "/docs/other/")]
        self.assertEqual(self.links("docs/index.html", "main"), entries)
        self.assertEqual([name for name, content in files.items() if b"docs/finkydeck" in name.encode() + content], [])

    def test_only_a_new_pin_changes_the_docs_and_their_address_stays(self) -> None:
        before = self.deploy("/", self.project(pin="v0.3.0"))
        self.second_release()
        self.commit("Guides after 0.4.0")
        self.assertEqual(self.deploy("/", self.project(pin="v0.3.0")), before)
        after = self.deploy("/", self.project(pin="v0.4.0"))
        self.assertEqual(after.keys(), before.keys())
        self.assertIn(b"Guides of 0.4.0", after["docs/finkydeck/index.html"])

    def test_the_sitemap_lists_docs_only_when_they_may_be_indexed(self) -> None:
        (self.repository / "docs" / "guide").mkdir()
        # A comment that quotes the tag keeps nothing out of search engines.
        self.commit(f"# Task\n\n<!-- {build.NOINDEX} -->\n", "docs/guide/task.md")
        self.commit("# Guides\n\n[Task](guide/task.md)\n")
        self.git("tag", "--force", "v0.3.0")
        for base, noindex in (("/", False), ("/", True), ("/preview/", False)):
            with self.subTest(base, noindex=noindex):
                files = self.deploy(base, self.project(pin="v0.3.0"), noindex=noindex, renderer=True)
                self.assertEqual([name for name in files if name.endswith("sitemap.xml")], ["sitemap.xml"])
                listed = re.findall(r"<loc>(.*?)</loc>", files["sitemap.xml"].decode())
                hidden = noindex or base != "/"
                docs = [f"{SITE}/docs/", f"{SITE}/docs/finkydeck/", f"{SITE}/docs/finkydeck/guide/task/"]
                self.assertEqual([address for address in listed if "/docs/" in address], [] if hidden else docs)
                self.assertEqual(bool(listed), not hidden)
                for name in ("docs/index.html", "docs/finkydeck/index.html"):
                    self.assertEqual(build.NOINDEX.encode() in files[name], hidden, name)
                task = files["docs/finkydeck/guide/task/index.html"]
                self.assertEqual(task.count(build.NOINDEX.encode()), 1 + hidden, "the comment, and the tag while hidden")
                for name in ("llms.txt", "docs/finkydeck/llms.txt"):
                    self.assertIn(f"- [Task]({base}docs/finkydeck/guide/task/)", files[name].decode(), name)
                self.assertIn(b"https://github.com/example/sample/tree/v0.3.0", files["docs/finkydeck/index.html"])


class SitemapCheckTest(unittest.TestCase):
    def test_an_address_without_a_page_that_may_be_indexed_is_found(self) -> None:
        site = Path(self.enterContext(tempfile.TemporaryDirectory()))
        page = test_release.PAGE.format("Page")
        (site / "index.html").write_text(page, encoding="utf-8")
        (site / "hidden").mkdir()
        (site / "hidden" / "index.html").write_text(page.replace("<title>", f"{build.NOINDEX}<title>"), encoding="utf-8")
        for base in ("/", "/preview/"):
            for path, message in (("", ""), ("gone/", "leads nowhere"), ("hidden/", "asks not to be indexed")):
                with self.subTest(base, path=path):
                    (site / "sitemap.xml").write_text(build.sitemap([f"{SITE}{base}{path}"]), encoding="utf-8")
                    expected = [f"sitemap.xml: {SITE}{base}{path} {message}"] if message else []
                    self.assertEqual(check_site.check(site, base), expected)


if __name__ == "__main__":
    unittest.main()
