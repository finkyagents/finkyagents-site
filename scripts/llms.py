"""Write the site's llms.txt: a short Markdown index, for agents, of the pages and guides that are published.

The build calls write() with no pins, so each project's guides are linked at its release_tag on GitHub.
A project's documentation entry is its docs_fallback, if it has one. Once docs are in the built site it is
called again with a pin for each of those projects, the release its docs were taken from. The project's
guides and its documentation entry then lead to its pages under docs/<project>/, with every page that no
guide names, the project gets an index of its own there, and the page that lists the docs is named beside
the home page.

Run as a script, it prints the addresses of the guides on GitHub at each project's docs_tag, which the
indexes link once that project's docs are in the site:

    python scripts/llms.py

Names, tags and guides come from projects.toml. The format is the one of https://llmstxt.org/.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath

# The sentence under the home page's heading.
SUMMARY = "We build tools we need ourselves, and publish them for anyone to use."


def hosted_route(slug: str, path: str) -> str:
    """Where the docs renderer puts a Markdown file of the project's docs/ folder, from the site's root."""
    page = PurePosixPath(path.removeprefix("docs/"))
    folder = page.parent if page.name in ("index.md", "README.md") else page.with_suffix("")
    return PurePosixPath("docs", slug, folder).as_posix() + "/"


def tagged_address(project: dict, tag: str, path: str) -> str:
    """A file of the project's repository as Markdown, as of the tag."""
    # "refs/tags/" keeps a branch with the tag's name from answering.
    return f"https://raw.githubusercontent.com/{project['repository']}/refs/tags/{tag}/{path}"


def pinned_addresses(projects: list[dict]) -> list[str]:
    """The guides at docs_tag that stay on GitHub: those outside docs/, which the hosted docs do not hold."""
    return [
        tagged_address(project, project["docs_tag"], guide["path"].partition("#")[0])
        for project in projects
        if "docs_tag" in project
        for guide in project.get("guides", [])
        if not guide["path"].startswith("docs/")
    ]


class Rendered(HTMLParser):
    """The heading of a rendered page, without the link to itself that the renderer puts in it, and the ids
    that a link can name."""

    def __init__(self, page: Path) -> None:
        super().__init__()
        self.heading, self.ids = "", set()
        self.in_heading = self.in_permalink = False
        self.feed(page.read_text(encoding="utf-8"))
        self.close()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        self.ids.add(values.get("id"))
        self.in_heading = self.in_heading or tag == "h1"
        self.in_permalink = self.in_permalink or (tag == "a" and values.get("class") == "headerlink")

    def handle_endtag(self, tag: str) -> None:
        self.in_heading = self.in_heading and tag != "h1"
        self.in_permalink = self.in_permalink and tag != "a"

    def handle_data(self, data: str) -> None:
        if self.in_heading and not self.in_permalink:
            self.heading += data


def link_text(text: str) -> str:
    """The text on one line, read as written: unable to end its link, to start another, to be HTML or code."""
    # Entities for these: not every Markdown renderer takes a backslash before "<", and a code span
    # would show the entities inside it as they are spelled.
    text = re.sub(r"&(?=#?\w+;)", "&amp;", " ".join(text.split())).replace("<", "&lt;").replace(">", "&gt;")
    text = text.replace("`", "&#96;")
    return re.sub(r"[\[\]\\]|(?<=\])\(", r"\\\g<0>", text)


def hosted_address(slug: str, path: str, anchor: str, site: Path) -> str:
    """The route of the built page for a guide, with its #heading, or nothing if the docs have no such
    page or section."""
    route = hosted_route(slug, path)
    page = site / route / "index.html"
    if not page.is_file() or (anchor and anchor not in Rendered(page).ids):
        return ""
    return route + (f"#{anchor}" if anchor else "")


def unnamed_pages(slug: str, base: str, site: Path, links: list[str]) -> list[str]:
    """A link, by its heading, to each built page below the docs' first that no link leads to yet."""
    docs, found = site / "docs" / slug, []
    for page in sorted(docs.rglob("index.html")):
        address = f"{base}{page.parent.relative_to(site).as_posix()}/"
        if page.parent != docs and not any(link.endswith(f"]({address})") for link in links):
            found.append(f"- [{link_text(Rendered(page).heading)}]({address})")
    return found


def guide_links(project: dict, tag: str, base: str, site: Path, hosted: bool, sources: Collection[str] | None) -> list[str]:
    """A link to each guide of the project as of the tag. Of the hosted docs, only what was built, and from the
    guide's own file where `sources` names the files the pages were made from."""
    links = []
    for guide in project.get("guides", []):
        path, mark, anchor = guide["path"].partition("#")
        if hosted and path.startswith("docs/"):
            route = hosted_address(project["slug"], path, anchor, site)
            # The guides are listed as of release_tag, so the pinned docs may have the page from another file.
            if not route or (sources is not None and path not in sources):
                continue
            address = base + route
        else:
            address = tagged_address(project, tag, path) + mark + anchor
        links.append(f"- [{guide['title']}]({address})")
    return links


def approved_summary(project: dict) -> str:
    return "" if project["summary"].startswith("Placeholder") else project["summary"]


def join(*blocks: str) -> str:
    return "\n\n".join(block for block in blocks if block) + "\n"


def write(site: Path, projects: list[dict], base: str, pins: Mapping[str, str] | None = None, sources: Mapping[str, Collection[str]] | None = None) -> None:
    """Write llms.txt at the root of a built site and in the docs of each pinned project. `pins` maps a
    project's slug to the release its docs were built from; it has no effect until they are built. `sources` maps
    it to the Markdown files the built pages were made from."""
    # The docs index is named only with hosted docs: without them it leads only to GitHub, as the links below do.
    listed = f"\n- [Documentation]({base}docs/)" if pins and (site / "docs" / "index.html").is_file() else ""
    sections = [f"## Site\n\n- [Home]({base}){listed}"]
    for project in projects:
        slug, name, summary = project["slug"], project["name"], approved_summary(project)
        docs = site / "docs" / slug
        pin = (pins or {}).get(slug) if (docs / "index.html").is_file() else None
        tag = pin or project.get("release_tag")
        links = guide_links(project, tag, base, site, bool(pin), (sources or {}).get(slug)) if tag else []
        if pin:
            links += unnamed_pages(slug, base, site, links)
        if documentation := f"{base}docs/{slug}/" if pin else project.get("docs_fallback"):
            links.insert(0, f"- [{name} documentation]({documentation})")
        title = f"{name} {tag}" if links else name
        if pin:
            index = join(f"# {title}", summary and f"> {summary}", "## Guides", "\n".join(links))
            (docs / "llms.txt").write_text(index, encoding="utf-8")
        if project.get("page"):
            links.insert(0, f"- [About {name}]({base}{slug}/)")
        if links:
            sections.append(join(f"## {title}", summary, "\n".join(links)).rstrip("\n"))
    (site / "llms.txt").write_text(join("# FinkyAgents", f"> {SUMMARY}", *sections), encoding="utf-8")


if __name__ == "__main__":
    # The build imports this module, so only a run of it as a script imports the build.
    from build import ROOT, load_projects

    for address in pinned_addresses(load_projects(ROOT / "projects.toml")):
        print(address)
