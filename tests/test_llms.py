import html
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from collections.abc import Mapping
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build  # noqa: E402
import check_site  # noqa: E402
import llms  # noqa: E402
from test_build import PAGE, Site  # noqa: E402

GUIDES = """guides = [
  { title = "Install", path = "README.md#install" },
  { title = "Settings", path = "docs/settings.md" },
  { title = "Models", path = "docs/settings.md#models" },
  { title = "First task", path = "docs/guide/index.md" },
  { title = "Skills", path = "docs/skills.md" },
]
"""
ONE = f"""[[project]]
slug = "one"
name = "One"
status = "preview"
summary = "Does one thing."
repository = "owner/one"
{GUIDES}release_tag = "v1.2.3"
"""
TWO = ONE.replace("one", "two").replace("One", "Two").replace("v1.2.3", "v4.5.6")
RAW = "https://raw.githubusercontent.com/owner"
TAGGED = f"""## One v1.2.3

Does one thing.

- [Install]({RAW}/one/refs/tags/v1.2.3/README.md#install)
- [Settings]({RAW}/one/refs/tags/v1.2.3/docs/settings.md)
- [Models]({RAW}/one/refs/tags/v1.2.3/docs/settings.md#models)
- [First task]({RAW}/one/refs/tags/v1.2.3/docs/guide/index.md)
- [Skills]({RAW}/one/refs/tags/v1.2.3/docs/skills.md)
"""
# The hosted docs hold no page for the skills guide.
HOSTED = f"""- [One documentation](BASEdocs/one/)
- [Install]({RAW}/one/refs/tags/v1.3.0/README.md#install)
- [Settings](BASEdocs/one/settings/)
- [Models](BASEdocs/one/settings/#models)
- [First task](BASEdocs/one/guide/)
"""


# The pages of the hosted docs, each with its heading.
BUILT = {page: f'<h1 id="models">{title}</h1>' for page, title in (("", "Docs"), ("settings/", "Settings"), ("guide/", "Guide"))}


class LlmsTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.site = Site(folder.name)

    def index(
        self, projects: str, base: str = "/", pins: dict[str, str] | None = None, built: Mapping[str, str] = BUILT
    ) -> str:
        """The root index of a site with these projects, where each pinned one has its docs built."""
        self.site.write("projects.toml", projects)
        self.site.build(base=base)
        for slug in pins or {}:
            for page, heading in built.items():
                text = re.sub(r"<!--.*?-->", "", PAGE).replace("{{ canonical }}", base)
                text = re.sub(r"<h1>.*?</h1>", lambda _, heading=heading: heading, text, flags=re.DOTALL)
                self.site.write(f"_site/docs/{slug}/{page}index.html", text)
        if pins:
            llms.write(self.site.out, build.load_projects(self.site.projects), base, pins)
        # The stand-in pages have no trusted build; their links and structure are what matters here.
        problems = check_site.check(self.site.out, base)
        self.assertEqual([p for p in problems if not re.fullmatch(r"docs/[a-z]+: no trusted build", p)], [])
        self.assertEqual(list(self.site.out.rglob("llms-full.txt")), [])
        return self.site.read("llms.txt")

    def test_a_project_without_a_release_has_no_entry(self) -> None:
        for base in ("/", "/preview/"):
            with self.subTest(base):
                expected = f"# FinkyAgents\n\n> {llms.SUMMARY}\n\n## Site\n\n- [Home]({base})\n"
                self.assertEqual(self.index(ONE.replace('release_tag = "v1.2.3"', ""), base), expected)

    def test_a_release_without_guides_has_no_entry(self) -> None:
        self.assertNotIn("One", self.index(ONE.replace(GUIDES, "")))

    def test_released_guides_are_linked_at_their_tag(self) -> None:
        for base in ("/", "/preview/"):
            with self.subTest(base):
                index = self.index(ONE, base)
                self.assertTrue(index.endswith(f"- [Home]({base})\n\n{TAGGED}"), index)
                self.assertFalse((self.site.out / "docs").exists())

    def test_a_project_page_is_linked_once_there_is_one(self) -> None:
        page = ONE.replace('slug = "one"', 'slug = "two"\npage = true')
        self.assertIn("Does one thing.\n\n- [About One](/preview/two/)\n- [Install]", self.index(page, "/preview/"))
        without_release = self.index(page.replace('release_tag = "v1.2.3"', ""))
        self.assertTrue(without_release.endswith("## One\n\nDoes one thing.\n\n- [About One](/two/)\n"), without_release)

    def test_a_pinned_project_links_to_its_built_pages_and_their_release(self) -> None:
        for base in ("/", "/preview/"):
            with self.subTest(base):
                hosted = HOSTED.replace("BASE", base)
                index = self.index(ONE, base, {"one": "v1.3.0"})
                self.assertTrue(index.endswith(f"## One v1.3.0\n\nDoes one thing.\n\n{hosted}"), index)
                own = self.site.read("docs/one/llms.txt")
                self.assertEqual(own, f"# One v1.3.0\n\n> Does one thing.\n\n## Guides\n\n{hosted}")

    def test_a_built_page_that_no_guide_names_is_listed_by_its_heading(self) -> None:
        heading = '<h1 id="ports">Ports <code>[a]</code>(b)<a class="headerlink" href="#ports">&para;</a></h1>'
        index = self.index(ONE, pins={"one": "v1.3.0"}, built={**BUILT, "guide/ports/": heading})
        entry = "- [First task](/docs/one/guide/)\n- [Ports \\[a\\]\\(b)](/docs/one/guide/ports/)\n"
        self.assertIn(entry, index)
        self.assertIn(entry, self.site.read("docs/one/llms.txt"))

    def test_a_heading_with_angle_brackets_or_an_entity_stays_literal_text(self) -> None:
        heading = "<h1>Set &lt;project&gt; at &lt;https://x.test&gt; &amp; keep &amp;lt;</h1>"
        index = self.index(ONE, pins={"one": "v1.3.0"}, built={**BUILT, "guide/ports/": heading})
        entry = "- [Set &lt;project&gt; at &lt;https://x.test&gt; & keep &amp;lt;](/docs/one/guide/ports/)\n"
        self.assertIn(entry, index)
        self.assertIn(entry, self.site.read("docs/one/llms.txt"))

    def test_a_heading_with_backticks_reads_as_written_once_rendered(self) -> None:
        for heading in ("Set `<project>` up", "Run ``a & b`` with \\` and `"):
            with self.subTest(heading):
                built = {**BUILT, "guide/ports/": f"<h1>{html.escape(heading)}</h1>"}
                index = self.index(ONE, pins={"one": "v1.3.0"}, built=built)
                line = next(line for line in index.splitlines() if line.endswith("](/docs/one/guide/ports/)"))
                rendered = markdown.markdown(line.removeprefix("- "))
                self.assertEqual(rendered.count("<"), 4, rendered)  # a paragraph and its link, nothing inside
                self.assertEqual(html.unescape(re.sub(r"<[^>]+>", "", rendered)), heading)

    def test_a_section_the_built_page_lacks_leaves_the_page_listed(self) -> None:
        built = {**BUILT, "settings/": "<h1>Settings</h1>"}
        index = self.index(ONE.replace('{ title = "Settings", path = "docs/settings.md" },', ""), pins={"one": "v1.3.0"}, built=built)
        self.assertNotIn("#models", index)
        self.assertIn("- [Settings](/docs/one/settings/)\n", index)

    def test_a_pin_needs_no_release_tag_of_its_own(self) -> None:
        index = self.index(ONE.replace('release_tag = "v1.2.3"', ""), pins={"one": "v1.3.0"})
        self.assertIn("(/docs/one/settings/)", index)

    def test_each_project_follows_its_own_pin(self) -> None:
        index = self.index(TWO + ONE, pins={"two": "v4.5.6"})
        self.assertIn("(/docs/two/settings/)", index)
        self.assertTrue(index.endswith(TAGGED), index)
        self.assertFalse((self.site.out / "docs" / "one").exists())

    def test_removing_a_pin_brings_the_tagged_links_back(self) -> None:
        before = self.index(ONE)
        self.assertNotEqual(self.index(ONE, pins={"one": "v1.3.0"}), before)
        self.assertEqual(self.index(ONE), before)
        self.assertFalse((self.site.out / "docs").exists())

    def test_a_pin_whose_docs_are_not_built_keeps_the_tagged_links(self) -> None:
        before = self.index(ONE)
        llms.write(self.site.out, build.load_projects(self.site.projects), "/", {"one": "v1.3.0"})
        self.assertEqual(self.site.read("llms.txt"), before)
        self.assertFalse((self.site.out / "docs").exists())

    def test_unapproved_text_is_left_out(self) -> None:
        for pins in ({}, {"one": "v1.3.0"}):
            with self.subTest(pins):
                self.index(ONE.replace("Does one", "Placeholder: one"), pins=pins)
                for path in self.site.out.rglob("llms.txt"):
                    self.assertNotIn("Placeholder", path.read_text(encoding="utf-8"))

    def test_a_guide_that_could_leave_the_release_is_refused(self) -> None:
        paths = ("../../heads/main/README.md", "docs/../../x.md", "/docs/settings.md", "docs//settings.md")
        paths += ("https://example.com/a.md", "docs/settings.md?a=b", "docs/a b.md", "docs/%2e%2e/a.md", "config.toml")
        paths += ("docs/.private.md", "docs/settings.md#", "docs/settings.md\\n")
        for path in paths:
            with self.subTest(path), self.assertRaisesRegex(build.BuildError, "guide"):
                self.index(ONE.replace('"docs/settings.md"', f'"{path}"'))

    def test_a_guide_that_cannot_be_written_as_a_link_is_refused(self) -> None:
        for guide in ('{ path = "a.md" }', '{ title = "", path = "a.md" }', '{ title = "a](b", path = "a.md" }', '"a.md"'):
            with self.subTest(guide), self.assertRaisesRegex(build.BuildError, "guide"):
                self.index(ONE.replace(GUIDES, f"guides = [{guide}]\n"))
        with self.assertRaisesRegex(build.BuildError, "guides but no repository"):
            self.index(ONE.replace('repository = "owner/one"', "").replace('release_tag = "v1.2.3"', ""))

    def test_the_site_check_finds_a_dead_link_in_an_index(self) -> None:
        self.index(ONE, "/preview/")
        for link in ("/preview/docs/one/", "/two/", "/preview/two/#gone"):
            with self.subTest(link):
                self.site.write("_site/guides/llms.txt", f"- [Gone]({link})\n- [Home](/preview/)\n")
                problems = check_site.check(self.site.out, "/preview/")
                self.assertEqual(len(problems), 1, problems)
                self.assertIn(f"guides/llms.txt: link {link!r}", problems[0])


class PublishedIndexTest(unittest.TestCase):
    """The index of the site itself, not of a fixture."""

    def test_it_repeats_the_home_page_and_leaves_every_project_only_at_its_release(self) -> None:
        self.assertIn(f">{llms.SUMMARY}<", (ROOT / "src/pages/index.html").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as folder:
            build.build(ROOT / "src", ROOT / "projects.toml", Path(folder) / "site", "/", "https://example.org")
            index = (Path(folder) / "site" / "llms.txt").read_text(encoding="utf-8")
        outside = re.findall(r"\((https?:[^)]+)\)", index)
        self.assertTrue(outside)
        tags = {p["repository"]: p["release_tag"] for p in build.load_projects(ROOT / "projects.toml") if "release_tag" in p}
        released = tuple(f"https://raw.githubusercontent.com/{name}/refs/tags/{tag}/" for name, tag in tags.items())
        released += tuple(f"https://github.com/{name}/tree/{tag}/docs" for name, tag in tags.items())
        for link in outside:
            self.assertTrue(link.startswith(released), link)


class GuideCheckTest(unittest.TestCase):
    """The commands the README gives for asking each guide, run on a copy of the site with a stand-in curl."""

    def asked(self, pin: str) -> list[str]:
        """What the commands print when FinkyDeck has this pin in projects.toml and every address answers 200."""
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            for name in ("scripts", "src"):
                shutil.copytree(ROOT / name, work / name, ignore=shutil.ignore_patterns("__pycache__"))
            projects = re.sub(r"(?m)^docs_(tag|commit) =.*\n", "", (ROOT / "projects.toml").read_text(encoding="utf-8"))
            projects = projects.replace('slug = "finkydeck"\n', f'slug = "finkydeck"\n{pin}')
            (work / "projects.toml").write_text(projects, encoding="utf-8")
            (work / "bin").mkdir()
            (work / "bin" / "curl").write_text('#!/bin/sh\nfor url; do :; done\necho "200 $url"\n', encoding="utf-8")
            (work / "bin" / "curl").chmod(0o755)
            (work / "bin" / "python3").symlink_to(sys.executable)
            readme = (ROOT / "README.md").read_text(encoding="utf-8")
            step = readme.split("Ask for each guide without signing in.")[1]
            commands = textwrap.dedent(step.split("```sh\n")[1].split("```")[0])
            env = {**os.environ, "PATH": f"{work / 'bin'}{os.pathsep}{os.environ['PATH']}"}
            run = subprocess.run(["sh", "-eu", "-c", commands], cwd=work, env=env, capture_output=True, text=True, check=True)
        lines = run.stdout.splitlines()
        return [line.removeprefix("200 ") for line in lines if not line.startswith("build: ")]

    def test_a_pin_adds_the_guides_at_its_release_to_those_at_the_release_tag(self) -> None:
        project = next(p for p in build.load_projects(ROOT / "projects.toml") if p["slug"] == "finkydeck")
        raw = f"https://raw.githubusercontent.com/{project['repository']}/refs/tags"
        unpinned = self.asked("")
        self.assertIn(f"{raw}/{project['release_tag']}/SECURITY.md", unpinned)
        pinned = self.asked(f'docs_tag = "v9.9.9"\ndocs_commit = "{"a" * 40}"\n')
        # The guides under docs/ are pages of the hosted docs, so no index links their files at docs_tag.
        outside = {guide["path"].partition("#")[0] for guide in project["guides"] if not guide["path"].startswith("docs/")}
        self.assertEqual(sorted(set(pinned) - set(unpinned)), sorted(f"{raw}/v9.9.9/{path}" for path in outside))
        self.assertLessEqual(set(unpinned), set(pinned))


if __name__ == "__main__":
    unittest.main()
