import contextlib
import io
import shutil
import struct
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar
from xml.etree import ElementTree

from test_components import ROOT, Tree, build, classes, text

# isort: split
import check_live  # found through the path that test_components adds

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
        return {page.relative_to(self.out).as_posix() for page in pages if build.Robots(page.read_text(encoding="utf-8")).noindex}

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


    def test_a_commented_out_tag_does_not_stand_in_for_a_real_one(self) -> None:
        page = self.src / "pages" / "index.html"
        source = page.read_text(encoding="utf-8")
        page.write_text(source.replace("<!-- include: head -->", f"<!-- {build.CHARSET} {build.NOINDEX} -->\n<!-- include: head -->"), encoding="utf-8")
        for base, noindex in (("/", True), ("/preview/", False)):
            with self.subTest(base=base):
                self.assertEqual(build_site(self.src, self.out, base, noindex), [])
                self.assertIn("index.html", self.kept_out())


class Answers(BaseHTTPRequestHandler):
    """Answers each path with the status and body set for it, and 404 for any other."""

    routes: ClassVar[dict[str, tuple[int, str]]] = {}

    def do_GET(self) -> None:
        status, body = self.routes.get(self.path, (404, ""))
        self.send_response(status)
        if status in (301, 302):
            self.send_header("Location", "/elsewhere")
        self.end_headers()
        self.wfile.write(body.encode("latin-1"))

    def log_message(self, format: str, *args: object) -> None:
        pass


class LiveCheckTest(unittest.TestCase):
    """The check of the deployed sitemap, its pages and their share images."""

    def setUp(self) -> None:
        server = ThreadingHTTPServer(("127.0.0.1", 0), Answers)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.site = f"http://127.0.0.1:{server.server_port}"
        self.home, self.docs = f"{self.site}/", f"{self.site}/docs/finkydeck/"
        Answers.routes = {"/elsewhere": (200, ""), "/share.png": (200, "\x89PNG\r\n\x1a\n")}
        self.page("/")

    def page(self, path: str, status: int = 200, canonical: str = "", extra: str = "", image: str = "") -> None:
        head = f'<link rel="canonical" href="{canonical or self.site + path}">'
        head += f'<meta property="og:image" content="{image or self.site + "/share.png"}">{extra}'
        Answers.routes[path] = (status, f"<html><head>{head}</head><body></body></html>")

    def listing(self, *addresses: str) -> None:
        entries = "".join(f"<url><loc>{address}</loc></url>" for address in addresses)
        urlset = f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{entries}</urlset>'
        Answers.routes["/sitemap.xml"] = (200, urlset)

    def check(self, *expected: str) -> None:
        with contextlib.redirect_stdout(io.StringIO()):
            check_live.check(list(expected), self.site)

    def refused(self, *expected: str) -> None:
        with self.assertRaises(build.BuildError):
            self.check(*expected)

    def test_the_approved_pages_and_the_guides_under_approved_docs_pass(self) -> None:
        self.page("/docs/finkydeck/")
        self.page("/docs/finkydeck/guide/")
        self.listing(self.home, self.docs, f"{self.docs}guide/")
        self.check(self.home, self.docs)
        self.listing()
        self.check()

    def test_a_sitemap_that_is_not_the_approved_one_is_refused(self) -> None:
        self.page("/finkydeck/")
        for listed in ((), (self.home, f"{self.site}/finkydeck/")):
            with self.subTest(listed=listed):
                self.listing(*listed)
                self.refused(self.home)
        for answer in ((404, ""), (200, "<h1>Not found</h1>"), (200, "not XML")):
            with self.subTest(answer=answer):
                Answers.routes["/sitemap.xml"] = answer
                self.refused()

    def test_a_listed_page_or_share_image_that_is_not_right_is_refused(self) -> None:
        self.listing(self.home)
        self.check(self.home)
        for name, broken in {
            "redirect": {"status": 301, "extra": build.NOINDEX},
            "no content": {"status": 204},
            "noindex": {"extra": build.NOINDEX},
            "canonical": {"canonical": f"{self.site}/other/"},
            "image missing": {"image": f"{self.site}/gone.png"},
            "image is a page": {"image": f"{self.site}/fallback.png"},
            "image redirects": {"image": f"{self.site}/moved.png"},
            "image elsewhere": {"image": "https://example.org/share.png"},
        }.items():
            with self.subTest(name):
                Answers.routes |= {"/moved.png": (302, ""), "/fallback.png": (200, "<h1>Not found</h1>")}
                self.page("/", **broken)
                self.refused(self.home)
        Answers.routes["/"] = (200, f'<head></head><body><link rel="canonical" href="{self.home}"></body>')
        self.refused(self.home)


if __name__ == "__main__":
    unittest.main()
