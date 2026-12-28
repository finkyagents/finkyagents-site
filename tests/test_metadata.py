import os
import re
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree

from test_components import ROOT, Tree, build, classes, text

HOST = "https://example.org"
PUBLIC = {"index.html": "", "finkydeck/index.html": "finkydeck/"}
NEVER_INDEXED = ("404.html", "styleguide/index.html")
LOC = "{http://www.sitemaps.org/schemas/sitemap/0.9}loc"


def build_site(sources: Path, out: Path, base: str = "/", noindex: bool = False) -> list[str]:
    return build.build(sources, ROOT / "projects.toml", out, base, HOST, noindex=noindex)


def sitemap(site: Path) -> list[str]:
    return [loc.text or "" for loc in ElementTree.parse(site / "sitemap.xml").iter(LOC)]


def head(page: ElementTree.Element) -> dict[str, list[str]]:
    """Every value of each named tag of the page's head, so that a tag written twice shows."""
    found: dict[str, list[str]] = {"title": [text(title) for title in page.findall("head/title")]}
    for meta in page.findall("head/meta"):
        found.setdefault(meta.get("name") or meta.get("property") or "", []).append(meta.get("content", ""))
    found["canonical"] = [link.get("href", "") for link in page.findall("head/link") if link.get("rel") == "canonical"]
    return found


class SharingTest(unittest.TestCase):
    """What a search result or a shared link shows of the home page and the FinkyDeck page."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name) / "site"

    def test_each_public_page_describes_itself_in_its_own_approved_words(self) -> None:
        for base in ("/", "/preview/"):
            build_site(ROOT / "src", self.out, base)
            for name, path in PUBLIC.items():
                with self.subTest(base=base, page=name):
                    page = Tree((self.out / name).read_text(encoding="utf-8")).root
                    tags = head(page)
                    lead = next(text(part) for part in page.iter("p") if "text-lead" in classes(part))
                    self.assertEqual((tags["description"], tags["og:description"]), ([lead], [lead]))
                    self.assertEqual(tags["og:title"], [tags["title"][0].removesuffix(" · FinkyAgents")])
                    self.assertEqual((tags["og:site_name"], tags["og:type"]), (["FinkyAgents"], ["website"]))
                    address = f"{HOST}{base}{path}"
                    self.assertEqual((tags["canonical"], tags["og:url"]), ([address], [address]))
                    self.assertNotIn("placeholder", str(tags).lower())

    def test_the_share_image_is_a_file_of_the_site_with_the_size_it_names(self) -> None:
        for base in ("/", "/preview/"):
            build_site(ROOT / "src", self.out, base)
            for name in PUBLIC:
                with self.subTest(base=base, page=name):
                    tags = head(Tree((self.out / name).read_text(encoding="utf-8")).root)
                    # A service that shows the link reads the image by itself, so its address is a whole one.
                    root = f"{HOST}{base}"
                    [image] = tags["og:image"]
                    self.assertTrue(image.startswith(f"{root}assets/img/"), image)
                    data = (self.out / image.removeprefix(root)).read_bytes()
                    self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
                    size = struct.unpack(">II", data[16:24])
                    self.assertEqual(size, (1200, 630))
                    self.assertEqual((tags["og:image:width"], tags["og:image:height"]), (["1200"], ["630"]))
                    self.assertTrue(tags["og:image:alt"][0])
                    self.assertEqual(tags["twitter:card"], ["summary_large_image"])


class IndexingTest(unittest.TestCase):
    """Which pages search engines are asked to index, with and without --noindex."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.src, self.out = Path(folder.name) / "src", Path(folder.name) / "site"
        shutil.copytree(ROOT / "src", self.src)

    def kept_out(self) -> set[str]:
        pages = self.out.rglob("*.html")
        return {page.relative_to(self.out).as_posix() for page in pages if build.NOINDEX in page.read_text(encoding="utf-8")}

    def test_without_the_flag_only_the_home_page_is_offered(self) -> None:
        self.assertEqual(build_site(self.src, self.out), [f"{HOST}/"])
        self.assertEqual(sitemap(self.out), [f"{HOST}/"])
        self.assertEqual(self.kept_out(), {*NEVER_INDEXED, "finkydeck/index.html"})

    def test_with_the_flag_or_under_a_path_no_page_is_offered(self) -> None:
        for base, noindex in (("/", True), ("/preview/", True), ("/preview/", False)):
            with self.subTest(base=base, noindex=noindex):
                self.assertEqual(build_site(self.src, self.out, base, noindex), [])
                self.assertEqual(sitemap(self.out), [])
                self.assertEqual(self.kept_out(), {*NEVER_INDEXED, *PUBLIC})

    def test_the_finkydeck_page_is_offered_once_its_own_line_is_gone(self) -> None:
        page = self.src / "pages" / "finkydeck" / "index.html"
        page.write_text(page.read_text(encoding="utf-8").replace(f"{build.NOINDEX}\n", ""), encoding="utf-8")
        both = [f"{HOST}/", f"{HOST}/finkydeck/"]
        self.assertEqual(build_site(self.src, self.out), both)
        self.assertEqual(sitemap(self.out), both)
        self.assertEqual(self.kept_out(), {*NEVER_INDEXED})
        self.assertEqual(build_site(self.src, self.out, noindex=True), [])
        self.assertEqual(self.kept_out(), {*NEVER_INDEXED, *PUBLIC})


# Answers as curl would: the sitemap from a file, with the exit status of the request, and a page otherwise.
CURL = """#!/bin/sh
for url; do :; done
case $url in
*/sitemap.xml) cat "$SITEMAP"; exit "$STATUS" ;;
*) echo '<link rel="canonical" href="page">' ;;
esac
"""


class LiveCheckTest(unittest.TestCase):
    """The commands the README gives for looking at the deployed sitemap and its pages."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name)
        (self.work / "curl").write_text(CURL, encoding="utf-8")
        (self.work / "curl").chmod(0o755)
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        section = readme.split("## Search engines and shared links")[1]
        self.commands = re.findall(r"```sh\n(.*?)```", section, re.DOTALL)[0]

    def passes(self, answer: str, status: int = 0, commands: str = "") -> bool:
        (self.work / "answer").write_text(answer, encoding="utf-8")
        path = f"{self.work}{os.pathsep}{os.environ['PATH']}"
        env = {**os.environ, "PATH": path, "SITEMAP": str(self.work / "answer"), "STATUS": str(status)}
        run = subprocess.run(["sh", "-c", commands or self.commands], env=env, capture_output=True, check=False)
        return run.returncode == 0

    def listing(self, *addresses: str) -> str:
        entries = "".join(f"  <url><loc>{address}</loc></url>\n" for address in addresses)
        return f"<urlset>\n{entries}</urlset>\n"

    def test_a_sitemap_without_the_expected_pages_fails_the_check(self) -> None:
        home = "https://finkyagents.ai/"
        self.assertTrue(self.passes(self.listing(home)))
        self.assertFalse(self.passes(self.listing()))
        self.assertFalse(self.passes(self.listing(f"{home}docs/finkydeck/")))
        self.assertFalse(self.passes("<h1>Not found</h1>\n"))
        self.assertFalse(self.passes(self.listing(home), status=22))

    def test_a_sitemap_with_a_page_that_was_not_approved_fails_the_check(self) -> None:
        home = "https://finkyagents.ai/"
        self.assertFalse(self.passes(self.listing(home, f"{home}finkydeck/")))
        self.assertFalse(self.passes(self.listing(home, f"{home}docs/finkydeck/")))

    def test_the_guides_under_approved_docs_pass_the_check(self) -> None:
        home, docs = "https://finkyagents.ai/", "https://finkyagents.ai/docs/finkydeck/"
        approved = self.commands.replace(f"expected='{home}'", f"expected='{home} {docs}'")
        self.assertNotEqual(approved, self.commands)
        self.assertTrue(self.passes(self.listing(home, docs, f"{docs}guide/first-task/"), commands=approved))
        self.assertFalse(self.passes(self.listing(home, docs, f"{home}docs/other/"), commands=approved))

    def test_with_nothing_approved_the_check_expects_an_empty_sitemap(self) -> None:
        none = self.commands.replace("expected='https://finkyagents.ai/'", "expected=''")
        self.assertNotEqual(none, self.commands)
        self.assertTrue(self.passes(self.listing(), commands=none))
        self.assertFalse(self.passes(self.listing("https://finkyagents.ai/"), commands=none))
        self.assertFalse(self.passes("<h1>Not found</h1>\n", commands=none))
