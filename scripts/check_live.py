"""Check the deployed site's sitemap, the pages it lists and their share images, signed out.

    python scripts/check_live.py [ADDRESS ...]

Each ADDRESS is a page the sitemap must list. It may list nothing else, except the guides under a docs
address among them. Every listed page must answer 200 without a redirect, name itself as canonical in its
head and not ask to be left out. An image it offers to shared links must be a PNG on the site and answer 200.
"""

from __future__ import annotations

import sys
from xml.etree import ElementTree

from build import BuildError, Robots
from check_release import read

SITE = "https://finkyagents.ai"
SITEMAP = "{http://www.sitemaps.org/schemas/sitemap/0.9}"


class Head(Robots):
    """What the head of a page says of itself to search engines and shared links."""

    def __init__(self, page: str) -> None:
        self.canonical: list[str] = []
        self.shared: list[tuple[str, str]] = []
        super().__init__(page)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        super().handle_starttag(tag, attrs)
        if not self.in_head:
            return
        values = {name: value or "" for name, value in attrs}
        name = values.get("property") or values.get("name", "")
        if tag == "link" and values.get("rel") == "canonical":
            self.canonical.append(values.get("href", ""))
        elif tag == "meta" and (name == "description" or name.startswith("og:")):
            self.shared.append((name, values.get("content", "")))


def listed_pages(site: str) -> list[str]:
    try:
        urlset = ElementTree.fromstring(read(f"{site}/sitemap.xml"))  # noqa: S314  the site's own sitemap
    except ElementTree.ParseError as error:
        raise BuildError(f"the sitemap is not XML: {error}") from error
    if urlset.tag != f"{SITEMAP}urlset":
        raise BuildError("the answer is not a sitemap")
    return [location.text or "" for location in urlset.iter(f"{SITEMAP}loc")]


def check_listing(expected: list[str], listed: list[str]) -> None:
    for address in expected:
        if address not in listed:
            raise BuildError(f"not in the sitemap: {address}")
    docs = tuple(address for address in expected if "/docs/" in address)
    for address in listed:
        if address not in expected and not address.startswith(docs):
            raise BuildError(f"in the sitemap but not expected: {address}")


def check_page(address: str, site: str) -> None:
    head = Head(read(address).decode("utf-8", errors="replace"))
    if head.noindex:
        raise BuildError(f"{address} is listed but asks not to be indexed")
    if head.canonical != [address]:
        raise BuildError(f"{address} must name itself as canonical, and names {head.canonical}")
    print(address)
    for name, content in head.shared:
        print(f"    {name}: {content}")
        if name == "og:image":
            if not content.startswith(f"{site}/"):
                raise BuildError(f"{address}: the share image {content!r} is not an address of this site")
            # A host may answer 200 with a page of its own for a file it does not have.
            if not read(content).startswith(b"\x89PNG\r\n\x1a\n"):
                raise BuildError(f"{address}: the share image {content!r} is not a PNG")


def check(expected: list[str], site: str = SITE) -> None:
    listed = listed_pages(site)
    check_listing(expected, listed)
    for address in listed:
        check_page(address, site)


def main() -> int:
    try:
        check(sys.argv[1:])
    except BuildError as error:
        print(f"check_live: {error}", file=sys.stderr)
        return 1
    print("check_live: sitemap checked")
    return 0


if __name__ == "__main__":
    sys.exit(main())
