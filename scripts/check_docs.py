"""Compare rendered docs with their trusted build, and write the content policy of their pages.

The trusted build has the same pages with none of the project's text and files, so all it holds was written
by the renderer and the site's theme. Docs pass when they add nothing to it that can run:

    files   a page is one the trusted build has; any other file is the trusted build's byte for byte, its
            search index, or a raster image
    frame   the elements that plain text does not use, scripts with their text among them, are those of
            the trusted page, in its order
    text    has no event handler, no inline style, no address of another scheme than the web's or mail's,
            no attribute twice, and only markup that every reader splits in the same way

The policy of a page names the scripts of its trusted page, never those of the page itself.
"""

from __future__ import annotations

import base64
import hashlib
import re
from html import unescape
from pathlib import Path
from typing import NamedTuple

# The one style rule the renderer's search box inserts. It moves with the renderer; a test looks for it there.
STYLE = "sha256-zV3MQ6fgtrLsb57hODGckspIoXP1cxpLFmTHZ7TV13k="
# How each kind of image starts. The name alone does not say what a file is.
RASTER = {
    ".png": rb"\x89PNG\r\n\x1a\n",
    ".jpg": rb"\xff\xd8\xff",
    ".jpeg": rb"\xff\xd8\xff",
    ".gif": rb"GIF8[79]a",
    ".webp": rb"RIFF....WEBP",
    ".avif": rb"....ftyp",
}
# What Markdown is rendered to, and elements a guide may write as HTML. None of them runs or loads anything
# but an image. Any other element belongs to the page's frame.
TEXT = {
    "a", "abbr", "b", "blockquote", "br", "caption", "code", "col", "colgroup", "dd", "del",
    "details", "div", "dl", "dt", "em", "figcaption", "figure", "h1", "h2", "h3", "h4", "h5", "h6",
    "hr", "i", "img", "input", "ins", "kbd", "label", "li", "mark", "nav", "ol", "p", "picture",
    "pre", "q", "s", "samp", "small", "source", "span", "strong", "sub", "summary", "sup", "table",
    "tbody", "td", "tfoot", "th", "thead", "tr", "u", "ul", "var",
}
ADDRESSES = {"href", "src", "srcset", "cite", "action", "formaction", "poster", "background"}
SCHEMES = {"http", "https", "mailto"}
# Strict on purpose: where browsers repair markup, this reader and a browser could see different elements. So a
# value is quoted and holds no "<", and a comment ends in one way and cannot close the <noscript> around it.
ATTRIBUTE = r"""[ \t\n\f\r]+([a-z][\w:.-]*)(?:=("[^"<]*"|'[^'<]*'))?"""
TOKEN = re.compile(
    r"[^<]+|<!--(?!-?>)(?:(?!--!?>|</noscript).)*-->"
    rf"|<(?P<name>!doctype|/?[a-z][a-z0-9]*)(?P<attributes>(?:{ATTRIBUTE})*)[ \t\n\f\r]*/?>",
    re.ASCII | re.IGNORECASE | re.DOTALL,
)
# Elements whose content is text up to their end tag, whatever it looks like. The renderer does not escape titles.
RAW = {name: re.compile(rf"</{name}[ \t\n\f\r/>]", re.IGNORECASE) for name in ("script", "title")}


class Element(NamedTuple):
    """A start or end tag of a page's frame, with the text of a script."""

    name: str
    attributes: tuple[tuple[str, str], ...]
    text: str = ""


def digest(text: str) -> str:
    return "sha256-" + base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode("ascii")


def attribute_problems(tag: str, attributes: tuple[tuple[str, str], ...]) -> list[str]:
    problems = []
    if len(dict(attributes)) != len(attributes):
        problems.append(f"<{tag}> names an attribute twice")
    for name, value in attributes:
        # A browser skips spaces and control characters in an address, or before it.
        scheme = re.match(r"[a-z][a-z0-9+.-]*(?=:)", re.sub(r"[\x00-\x20]", "", value).lower())
        if name.startswith("on") or name == "style":
            problems.append(f"{name} is not allowed")
        elif name in ADDRESSES and scheme and scheme[0] not in SCHEMES:
            problems.append(f"{name} holds a '{scheme[0]}:' address")
    return problems


def read(page: str) -> tuple[list[tuple[int, Element]], list[tuple[int, str]]]:
    """The frame of a page and the problems of its markup, each with its position."""
    frame, problems, position = [], [], 0
    while position < len(page):
        start, token = position, TOKEN.match(page, position)
        if not token:
            problems.append((start, "markup that cannot be read for certain"))
            position = page.find("<", start + 1) if "<" in page[start + 1 :] else len(page)
            continue
        position = token.end()
        if not token["name"]:
            continue
        name = token["name"].lower()
        found = re.findall(ATTRIBUTE, token["attributes"], re.ASCII | re.IGNORECASE)
        attributes = tuple((key.lower(), unescape(value[1:-1])) for key, value in found)
        problems += [(start, problem) for problem in attribute_problems(name, attributes)]
        text = ""
        if name in RAW:
            end = RAW[name].search(page, position)
            text = page[position : end.start() if end else len(page)]
            position += len(text)
        if name.removeprefix("/") not in TEXT:
            # A title is the project's own; it cannot run.
            frame.append((start, Element(name, attributes, text if name == "script" else "")))
    return frame, problems


def page_problems(page: str, trusted: str) -> list[str]:
    frame, problems = read(page)
    own = [element for _, element in read(trusted)[0]]
    added = [(start, element.name) for start, element in frame if element not in own]
    problems += [(start, f"<{name}> is not the renderer's") for start, name in added if not name.startswith("/")]
    if not problems and [element for _, element in frame] != own:
        return ["the renderer's own elements are not all there, once and in order"]
    return [f"line {page.count(chr(10), 0, start) + 1}: {problem}" for start, problem in sorted(problems)]


def file_problems(path: Path, trusted: Path) -> list[str]:
    if not path.is_file():
        return ["missing"]
    if path.suffix == ".html":
        if not trusted.is_file():
            return ["the trusted build has no such page"]
        return page_problems(path.read_text(encoding="utf-8"), trusted.read_text(encoding="utf-8"))
    content = path.read_bytes()
    if trusted.is_file() and (path.name == "search.json" or content == trusted.read_bytes()):
        return []
    if path.suffix in RASTER and re.match(RASTER[path.suffix], content, re.DOTALL):
        return []
    return ["neither the renderer's file nor a raster image"]


def check(docs: Path, trusted: Path) -> list[str]:
    """What the rendered docs of one project add to their trusted build, or lack, by file."""
    names = {path.relative_to(folder).as_posix() for folder in (docs, trusted) for path in folder.rglob("*") if not path.is_dir()}
    return [f"{name}: {problem}" for name in sorted(names) for problem in file_problems(docs / name, trusted / name)]


def policy(trusted: str) -> str:
    """The content policy of a page, from its trusted page. A script of another type is data."""
    scripts = [element for _, element in read(trusted)[0] if element.name == "script" and not {"src", "type"} & dict(element.attributes).keys()]
    hashes = " ".join(f"'{digest(element.text)}'" for element in scripts)
    return (
        f"default-src 'self'; script-src 'self' {hashes}; style-src 'self' '{STYLE}'; "
        "img-src 'self' data:; base-uri 'self'; form-action 'none'; object-src 'none'"
    )


def write_policies(docs: Path, trusted: Path) -> None:
    """Put the policy of each trusted page into it and into the page of the docs, before all it covers."""
    for twin in trusted.rglob("*.html"):
        content = policy(twin.read_text(encoding="utf-8"))
        for page in (twin, docs / twin.relative_to(trusted)):
            text = page.read_text(encoding="utf-8")
            meta = f'<head>\n  <meta http-equiv="Content-Security-Policy" content="{content}">'
            page.write_text(text.replace("<head>", meta, 1), encoding="utf-8")
