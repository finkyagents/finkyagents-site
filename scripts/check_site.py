"""Check a built site: each page's HTML structure, and that every link inside the site leads somewhere.

    python scripts/check_site.py _site [--base /name/]

Structure: tags open and close in order, ids are unique, there is a language, a title and one <h1>,
every image has an alt text, and nothing is styled or scripted inline (the content policy forbids it).
Links: a link that starts at the root must name a file or folder of the site, and an anchor must
name an id on the page it points to. Links to other hosts are not followed.
"""

from __future__ import annotations

import argparse
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
SVG_SHAPES = {"path", "circle", "rect", "line", "polyline", "polygon", "ellipse"}  # written without an end tag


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


class Page(HTMLParser):
    """Collects what the checks need from one page."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.problems: list[str] = []
        self.open: list[str] = []
        self.ids: set[str] = set()
        self.links: list[str] = []
        self.counts = {"h1": 0, "title": 0}
        self.lang = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        line = self.getpos()[0]
        if tag in self.counts:
            self.counts[tag] += 1
        if tag == "html" and values.get("lang"):
            self.lang = True
        if tag == "img" and "alt" not in values:
            self.problems.append(f"line {line}: <img> without alt")
        self.problems += [f"line {line}: {problem}" for problem in inline_code(tag, values)]
        if "id" in values:
            if values["id"] in self.ids:
                self.problems.append(f"line {line}: id {values['id']!r} is used twice")
            self.ids.add(values["id"] or "")
        self.links += [values[name] or "" for name in ("href", "src") if values.get(name)]
        if tag not in VOID and tag not in SVG_SHAPES:
            self.open.append(tag)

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
        for tag, count in self.counts.items():
            if count != 1:
                self.problems.append(f"{count} <{tag}> elements, expected 1")


def parse(path: Path) -> Page:
    page = Page()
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


def check(site: Path, base: str) -> list[str]:
    pages = {path: parse(path) for path in sorted(site.rglob("*.html"))}
    problems = []
    for path, page in pages.items():
        name = path.relative_to(site).as_posix()
        problems += [f"{name}: {problem}" for problem in page.problems]
        for link in page.links:
            target, anchor = resolve(site, base, path, link)
            if target is None:
                continue
            if not target.is_file():
                problems.append(f"{name}: link {link!r} leads nowhere")
            elif anchor and target in pages and anchor not in pages[target].ids:
                problems.append(f"{name}: link {link!r} names an id that is not on the page")
    if not pages:
        problems.append(f"{site}: no pages")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check the HTML and the links of a built site.")
    parser.add_argument("site", type=Path)
    parser.add_argument("--base", default="/")
    args = parser.parse_args(argv)
    problems = check(args.site, args.base)
    for problem in problems:
        print(f"check_site: {problem}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
