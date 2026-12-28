"""Check a built site: each page's HTML structure, and that every link inside the site leads somewhere.

    python scripts/check_site.py _site [--base /name/] [--staging _staging]

Structure: tags open and close in order, ids are unique, there is a language, one title in the head
and one <h1>, every image has an alt text and valid srcset descriptors, and nothing is styled or
scripted inline (the content policy forbids it).
Links: a link, a poster or a srcset image that starts at the root must name a file or folder of the
site, and an anchor must name an id on the page it points to. The Markdown links of each llms.txt are
held to the same. Links to other hosts are not followed. Each address in the sitemap must be a page of
the site that does not ask to be left out of search engines.
Docs: the renderer writes scripts into the pages under docs/<project>/. With --staging, the folder
stage_docs.py wrote, each project's docs are compared with their trusted build there, scripts included.
Anything else under docs/, a folder without a trusted build or a loose file, is refused, but for
docs/index.html, a page of the site's own. Every other rule holds for docs too, and no other page may have
an inline script.
"""

from __future__ import annotations

import argparse
import html
import math
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

import check_docs
from build import CANDIDATE

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
SVG_SHAPES = {"path", "circle", "rect", "line", "polyline", "polygon", "ellipse"}  # written without an end tag
SITEMAP_ADDRESS = re.compile(r"<loc>([^<]*)</loc>")
MARKDOWN_LINK = re.compile(r"\]\(([^()\s]+)\)")
# A width in pixels or a pixel density, with numbers as HTML writes them: ASCII digits only.
DESCRIPTOR = re.compile(r"0*[1-9][0-9]*w|([0-9]+|[0-9]*\.[0-9]+)([eE][+-]?[0-9]+)?x")


def inline_code(tag: str, values: dict[str, str | None]) -> list[str]:
    """Styles and scripts written into the page, which the content policy would block."""
    found = []
    if "style" in values or tag == "style":
        found.append("inline style")
    if tag == "script" and "src" not in values:
        found.append("inline script")
    if any(name.startswith("on") for name in values):
        found.append("inline event handler")
    return found


def descriptor_value(descriptor: str) -> tuple[float | str, str] | None:
    """The number and unit of a descriptor, or None if a browser cannot read it. A width is kept as
    its digits, so that large ones stay apart; a density too large to be a number is not read."""
    if not DESCRIPTOR.fullmatch(descriptor):
        return None
    number, unit = descriptor[:-1], descriptor[-1]
    if unit == "w":
        return number.lstrip("0"), unit
    density = float(number)
    return (density, unit) if math.isfinite(density) else None


def srcset_problems(descriptors: list[str]) -> list[str]:
    """What is wrong with the descriptors of one srcset: each must be readable, they are all widths
    or all densities, and no value comes twice. An image without one counts as 1x."""
    found = []
    values: set[tuple[float | str, str]] = set()
    for descriptor in descriptors:
        value = descriptor_value(descriptor or "1x")
        if value is None:
            found.append(f"srcset has the bad descriptor {descriptor!r}")
            continue
        descriptor = descriptor or "1x"
        if value in values:
            found.append(f"srcset has the descriptor {descriptor!r} twice")
        values.add(value)
    if len({unit for _, unit in values}) > 1:
        found.append("srcset mixes width and density descriptors")
    return found


class Page(HTMLParser):
    """Collects what the checks need from one page."""

    def __init__(self, compared: bool = False) -> None:
        super().__init__(convert_charrefs=True)
        self.compared = compared  # its scripts are compared with those of a trusted page
        self.problems: list[str] = []
        self.open: list[str] = []
        self.ids: set[str] = set()
        self.links: list[str] = []
        self.counts = {"<h1> elements": 0, "<title> elements in <head>": 0}
        self.lang = False
        self.noindex = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        line = self.getpos()[0]
        self.count(tag)
        if tag == "html" and values.get("lang"):
            self.lang = True
        if tag == "meta" and values.get("name") == "robots" and "noindex" in (values.get("content") or ""):
            self.noindex = True
        if tag == "img" and "alt" not in values:
            self.problems.append(f"line {line}: <img> without alt")
        self.problems += [f"line {line}: {problem}" for problem in inline_code(tag, values) if not (self.compared and problem == "inline script")]
        if "id" in values:
            if values["id"] in self.ids:
                self.problems.append(f"line {line}: id {values['id']!r} is used twice")
            self.ids.add(values["id"] or "")
        self.links += [values[name] or "" for name in ("href", "src", "poster") if values.get(name)]
        self.read_srcset(values.get("srcset") or "")
        if tag not in VOID and tag not in SVG_SHAPES:
            self.open.append(tag)

    def count(self, tag: str) -> None:
        """Count the page's headings and titles. A <title> in the body names a drawing, not the page."""
        if tag == "h1":
            self.counts["<h1> elements"] += 1
        elif tag == "title" and "head" in self.open:
            self.counts["<title> elements in <head>"] += 1

    def read_srcset(self, srcset: str) -> None:
        """Collect the images of a srcset. A browser drops one whose descriptor it cannot read or has
        already seen, and a missing comma turns the next image into a part of the descriptor."""
        candidates = CANDIDATE.findall(srcset)
        self.links += [address for address, _ in candidates]
        line = self.getpos()[0]
        self.problems += [f"line {line}: {problem}" for problem in srcset_problems([rest.strip(" \t\n\f\r") for _, rest in candidates])]

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag not in VOID and tag not in SVG_SHAPES:
            self.open.pop()

    def handle_endtag(self, tag: str) -> None:
        if tag in VOID or tag in SVG_SHAPES:
            return
        if not self.open or self.open[-1] != tag:
            expected = self.open[-1] if self.open else "nothing"
            self.problems.append(f"line {self.getpos()[0]}: </{tag}> closes <{expected}>")
            if tag in self.open:
                while self.open.pop() != tag:
                    pass
            return
        self.open.pop()

    def finish(self) -> None:
        self.close()
        if self.open:
            self.problems.append(f"never closed: {', '.join(self.open)}")
        if not self.lang:
            self.problems.append("<html> has no lang")
        for what, count in self.counts.items():
            if count != 1:
                self.problems.append(f"{count} {what}, expected 1")


def parse(path: Path, compared: bool = False) -> Page:
    page = Page(compared)
    page.feed(path.read_text(encoding="utf-8"))
    page.finish()
    return page


def resolve(site: Path, base: str, page_file: Path, link: str) -> tuple[Path | None, str]:
    """The file a link leads to inside the site (None for another host) and the anchor it names."""
    parts = urlsplit(link)
    if parts.scheme or parts.netloc:
        return None, ""
    if not parts.path:
        return page_file, parts.fragment
    if parts.path.startswith("/"):
        if not parts.path.startswith(base):
            return site / "outside-the-base", parts.fragment
        target = site / parts.path[len(base) :]
    else:
        target = page_file.parent / parts.path
    if parts.path.endswith("/") or target.is_dir():
        target = target / "index.html"
    return target, parts.fragment


def link_problems(site: Path, base: str, pages: dict[Path, Page], source: Path, links: list[str]) -> list[str]:
    """The links of one file that lead nowhere inside the site."""
    name = source.relative_to(site).as_posix()
    problems = []
    for link in links:
        target, anchor = resolve(site, base, source, link)
        if target is None:
            continue
        if not target.is_file():
            problems.append(f"{name}: link {link!r} leads nowhere")
        elif anchor and target in pages and anchor not in pages[target].ids:
            problems.append(f"{name}: link {link!r} names an id that is not on the page")
    return problems


def sitemap_problems(site: Path, base: str, pages: dict[Path, Page]) -> list[str]:
    """The addresses of the sitemap that a search engine should not be sent to."""
    source = site / "sitemap.xml"
    problems = []
    for address in SITEMAP_ADDRESS.findall(source.read_text(encoding="utf-8")) if source.is_file() else []:
        target, _ = resolve(site, base, source, urlsplit(html.unescape(address)).path)
        page = pages.get(target) if target else None
        if page is None:
            problems.append(f"sitemap.xml: {address} leads nowhere")
        elif page.noindex:
            problems.append(f"sitemap.xml: {address} asks not to be indexed")
    return problems


def docs_problems(site: Path, docs: dict[Path, Path]) -> list[str]:
    """What each project's docs add to their trusted build. Anything else under docs/ is not looked at by
    anything that knows what docs may hold."""
    index = site / "docs" / "index.html"
    unmatched = sorted(path for path in site.glob("docs/*") if path not in docs and not (path == index and path.is_file()))
    problems = [f"docs/{path.name}: {'no trusted build' if path.is_dir() else 'not in the docs of a project'}" for path in unmatched]
    return problems + [f"docs/{folder.name}/{problem}" for folder, trusted in docs.items() for problem in check_docs.check(folder, trusted)]


def check(site: Path, base: str, staging: Path | None = None) -> list[str]:
    # The search for pages does not follow a linked folder, so what it holds would go unchecked.
    if links := [path for path in (site / "docs", *sorted(site.glob("docs/*"))) if path.is_symlink()]:
        return [f"{path.relative_to(site).as_posix()}: a symbolic link" for path in links]
    docs = {site / "docs" / folder.parent.name: folder for folder in sorted(staging.glob("*/trusted"))} if staging else {}
    pages = {path: parse(path, any(path.is_relative_to(folder) for folder in docs)) for path in sorted(site.rglob("*.html")) if path.is_file()}
    problems = docs_problems(site, docs) + sitemap_problems(site, base, pages)
    for path, page in pages.items():
        name = path.relative_to(site).as_posix()
        problems += [f"{name}: {problem}" for problem in page.problems]
        problems += link_problems(site, base, pages, path, page.links)
    for path in sorted(site.rglob("llms.txt")):
        links = MARKDOWN_LINK.findall(path.read_text(encoding="utf-8"))
        problems += link_problems(site, base, pages, path, links)
    if not pages:
        problems.append(f"{site}: no pages")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check the HTML and the links of a built site.")
    parser.add_argument("site", type=Path)
    parser.add_argument("--base", default="/")
    parser.add_argument("--staging", type=Path, help="folder with the trusted build of each project's docs")
    args = parser.parse_args(argv)
    problems = check(args.site, args.base, args.staging)
    for problem in problems:
        print(f"check_site: {problem}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
