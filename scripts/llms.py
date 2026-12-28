"""Write the site's llms.txt: a short Markdown index, for agents, of the pages and guides that are published.

The build calls write() with no pins, so each project's guides are linked at its release_tag on GitHub.
Once docs are in the built site it is called again with a pin for each of those projects, the release its
docs were taken from. The project's guides then lead to its pages under docs/<project>/, the project gets
an index of its own there, and the page that lists the docs is named beside the home page.

Run as a script, it prints the addresses of the guides on GitHub at each project's docs_tag, which the
indexes link once that project's docs are in the site:

    python scripts/llms.py

Names, tags and guides come from projects.toml. The format is the one of https://llmstxt.org/.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path, PurePosixPath

# The sentence under the home page's heading.
SUMMARY = "We build tools we need ourselves, and publish them for anyone to use."


def hosted_route(slug: str, path: str) -> str:
    """Where the docs renderer puts a Markdown file of the project's docs/ folder, from the site's root."""
    page = PurePosixPath(path.removeprefix("docs/"))
    folder = page.parent if page.name == "index.md" else page.with_suffix("")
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


def guide_links(project: dict, tag: str, base: str, site: Path, hosted: bool) -> list[str]:
    """A link to each guide of the project as of the tag. Of the hosted docs, only pages that were built."""
    links = []
    for guide in project.get("guides", []):
        path, mark, anchor = guide["path"].partition("#")
        if hosted and path.startswith("docs/"):
            route = hosted_route(project["slug"], path)
            if not (site / route / "index.html").is_file():
                continue
            address = base + route
        else:
            address = tagged_address(project, tag, path)
        links.append(f"- [{guide['title']}]({address}{mark}{anchor})")
    return links


def approved_summary(project: dict) -> str:
    return "" if project["summary"].startswith("Placeholder") else project["summary"]


def join(*blocks: str) -> str:
    return "\n\n".join(block for block in blocks if block) + "\n"


def write(site: Path, projects: list[dict], base: str, pins: Mapping[str, str] | None = None) -> None:
    """Write llms.txt at the root of a built site and in the docs of each pinned project. `pins` maps a
    project's slug to the release its docs were built from; it has no effect until they are built."""
    listed = f"\n- [Documentation]({base}docs/)" if (site / "docs" / "index.html").is_file() else ""
    sections = [f"## Site\n\n- [Home]({base}){listed}"]
    for project in projects:
        slug, name, summary = project["slug"], project["name"], approved_summary(project)
        docs = site / "docs" / slug
        pin = (pins or {}).get(slug) if (docs / "index.html").is_file() else None
        tag = pin or project.get("release_tag")
        links = guide_links(project, tag, base, site, hosted=bool(pin)) if tag else []
        if pin:
            links.insert(0, f"- [{name} documentation]({base}docs/{slug}/)")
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
