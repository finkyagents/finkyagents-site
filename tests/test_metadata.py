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

HOST, PNG = "https://example.org", "\x89PNG\r\n\x1a\n"
PUBLIC = {"index.html": "", "finkydeck/index.html": "finkydeck/"}
NEVER_INDEXED = ("404.html", "styleguide/index.html")


class SiteTest(unittest.TestCase):
    """Builds a copy of the sources, which a test may change."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.src, self.out = Path(folder.name) / "src", Path(folder.name) / "site"
        shutil.copytree(ROOT / "src", self.src)

    def build(self, base: str = "/", noindex: bool = False) -> list[str]:
        """The addresses the build returns, which its sitemap must list too."""
        listed = build.build(self.src, ROOT / "projects.toml", self.out, base, HOST, noindex=noindex)
        locations = ElementTree.parse(self.out / "sitemap.xml").iter(f"{check_live.SITEMAP}loc")
        self.assertEqual([location.text for location in locations], listed)
        return listed

    def kept_out(self) -> set[str]:
        pages = self.out.rglob("*.html")
        return {page.relative_to(self.out).as_posix() for page in pages if build.Robots(page.read_text(encoding="utf-8")).noindex}

    def test_each_public_page_describes_itself_and_shares_an_image_of_the_site(self) -> None:
        for base in ("/", "/preview/"):
            self.build(base)
            for name, path in PUBLIC.items():
                with self.subTest(base=base, page=name):
                    page = Tree((self.out / name).read_text(encoding="utf-8")).root
                    tags: dict[str, list[str]] = {}  # every value, so that a tag written twice shows
                    for meta in page.findall("head/meta"):
                        tags.setdefault(meta.get("name") or meta.get("property") or "", []).append(meta.get("content", ""))
                    lead = next(text(part) for part in page.iter("p") if "text-lead" in classes(part))
                    canonical = [link.get("href") for link in page.findall("head/link") if link.get("rel") == "canonical"]
                    address = f"{HOST}{base}{path}"
                    self.assertEqual(canonical, [address])
                    expected = {"description": lead, "og:description": lead, "og:url": address, "twitter:card": "summary_large_image"}
                    expected |= {"og:title": text(page.findall("head/title")[0]).removesuffix(" · FinkyAgents")}
                    expected |= {"og:type": "website", "og:site_name": "FinkyAgents", "og:image:width": "1200", "og:image:height": "630"}
                    self.assertEqual({tag: tags[tag] for tag in expected}, {tag: [value] for tag, value in expected.items()})
                    self.assertNotIn("placeholder", str(tags).lower())
                    [image] = tags["og:image"]
                    self.assertTrue(image.startswith(f"{HOST}{base}assets/img/"), image)
                    data = (self.out / image.removeprefix(f"{HOST}{base}")).read_bytes()
                    self.assertEqual(data[:8], PNG.encode("latin-1"))
                    self.assertEqual(struct.unpack(">II", data[16:24]), (1200, 630))
                    self.assertTrue(tags["og:image:alt"][0])

    def test_each_mode_offers_only_the_pages_that_may_be_indexed(self) -> None:
        home, page = self.src / "pages" / "index.html", self.src / "pages" / "finkydeck" / "index.html"
        # Tags in a comment stand for none, and nothing put after them there would count.
        comment = f"<!-- {build.CHARSET} {build.NOINDEX} -->\n<!-- include: head -->"
        home.write_text(home.read_text(encoding="utf-8").replace("<!-- include: head -->", comment), encoding="utf-8")
        for offered in (["index.html"], [*PUBLIC]):
            if len(offered) > 1:
                page.write_text(page.read_text(encoding="utf-8").replace(f"{build.NOINDEX}\n", ""), encoding="utf-8")
            for base, noindex in (("/", False), ("/", True), ("/preview/", True), ("/preview/", False)):
                with self.subTest(offered=offered, base=base, noindex=noindex):
                    # The docs index asks for nothing of its own, so it is offered whenever the site may be.
                    paths = PUBLIC | {"docs/index.html": "docs/"}
                    listed = [*offered, "docs/index.html"] if base == "/" and not noindex else []
                    self.assertEqual(self.build(base, noindex), sorted(f"{HOST}/{paths[name]}" for name in listed))
                    self.assertEqual(self.kept_out(), {*NEVER_INDEXED, *paths} - {*listed})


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
        Answers.routes = {"/elsewhere": (200, ""), "/share.png": (200, PNG), "/moved.png": (302, "")}
        Answers.routes["/fallback.png"] = (200, "<h1>Not found</h1>")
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

    def test_the_sitemap_must_hold_the_approved_pages_and_guides_under_approved_docs_only(self) -> None:
        self.page("/docs/finkydeck/")
        self.page("/docs/finkydeck/guide/")
        self.listing(self.home, self.docs, f"{self.docs}guide/")
        self.check(self.home, self.docs)
        index = f"{self.site}/docs/"
        self.page("/docs/")
        self.listing(self.home, index, self.docs)
        self.check(self.home, index, self.docs)
        self.refused(self.home, self.docs)
        self.refused(self.home, index)
        self.listing()
        self.check()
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
                self.page("/", **broken)
                self.refused(self.home)
        Answers.routes["/"] = (200, f'<head></head><body><link rel="canonical" href="{self.home}"></body>')
        self.refused(self.home)


if __name__ == "__main__":
    unittest.main()
