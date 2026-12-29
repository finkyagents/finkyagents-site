"""Build the site into _site/: copy the assets, join the partials into the pages, fill the project
cards and the project pages from projects.toml, and write sitemap.xml, robots.txt and llms.txt.
The site it builds holds no project docs and links to none. promote_docs.py puts them in, and writes
the pages again with links to them.

    python scripts/build.py                                  the site as served at its own domain
    python scripts/build.py --base /name/ --site-url URL     the same site under a path of another host
    python scripts/build.py --noindex                        the site with every page kept out of search engines
    python scripts/build.py --unavailable FILE               the docs index without the guides that FILE, written by
                                                             check_release.py, says the releases lack

Pages are written with links from the root ("/assets/...", "/#projects"); --base puts a prefix in
front of them. A build under a prefix is a preview, so its pages ask not to be indexed; --noindex
asks the same of a build at the root.
"""

from __future__ import annotations

import argparse
import contextlib
import html
import json
import re
import shutil
import sys
import tomllib
from collections.abc import Collection, Mapping
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote

import llms

ROOT = Path(__file__).resolve().parent.parent
STATUSES = {"available": "Available", "preview": "Preview", "in development": "In development"}
INCLUDE = re.compile(r"<!-- include: ([a-z0-9-]+) -->")
# A value of the page, or a link to one guide: {{ guide docs/first-task.md#on-windows }}.
FIELD = re.compile(r"\{\{ ([a-z_]+|guide [^{}]+) \}\}")
# One attribute of a start tag. It is matched whole, so nothing inside a value is read as another one.
# Only HTML's own white space parts attributes: a no-break space belongs to the name or value around it.
ATTRIBUTE = re.compile(r"""([^ \t\n\f\r/>=]+)([ \t\n\f\r]*=[ \t\n\f\r]*)?("[^"]*"|'[^']*'|[^ \t\n\f\r>]+)?""")
# The attributes that hold an address, by their whole names: a data-src is the page's own data.
ADDRESS_ATTRIBUTES = {"href", "xlink:href", "src", "srcset", "poster"}
# One image of a srcset: its address, then its descriptor. An address ends at white space, so it may
# hold commas; only a comma at its end separates it from the next one. Only HTML's own white space ends
# it, and a comma in the parentheses of a descriptor does not separate anything.
CANDIDATE = re.compile(r"([^ \t\n\f\r,](?:[^ \t\n\f\r]*[^ \t\n\f\r,])?)((?:[^,(]|\([^)]*\)?)*)")
# A character reference of an attribute value, or else one character of it.
WRITTEN = re.compile(r"&(?:#[xX][0-9a-fA-F]+|#[0-9]+|[a-zA-Z0-9]+);?|(?s:.)")
# A published release is tagged with a plain version. Anything else, such as a branch name or a
# pre-release, would send readers to something that was never released.
RELEASE_TAG = re.compile(r"v?\d+\.\d+\.\d+", re.ASCII)
# An image of this site: a picture of another host would be refused by the pages' content policy.
LOGO = re.compile(r"/assets/img/(?:[\w-]+/)*[\w-]+\.(?:svg|png|webp)")
# A Markdown file of a repository and, after a #, one of its headings. No part of the path starts with a
# dot, so the address cannot climb out of the release it is put under.
GUIDE_PATH = re.compile(r"([A-Za-z0-9_-][\w.-]*/)*[A-Za-z0-9_-][\w.-]*\.md(#[\w-]+)?", re.ASCII)
NOINDEX = '<meta name="robots" content="noindex">'
CHARSET = '<meta charset="utf-8">'
# The page that lists the projects' docs. It is built only when some are hosted or have a docs_fallback.
DOCS_INDEX = "/docs/"


class BuildError(Exception):
    """A mistake in the sources that the build refuses to publish."""


def load_projects(path: Path, unavailable: Path | None = None) -> list[dict]:
    """Read projects.toml and refuse a project the cards could not show. `unavailable` is a file of the guides that
    each project's release lacks, by slug: the docs index does not offer them."""
    projects = tomllib.loads(path.read_text(encoding="utf-8")).get("project", [])
    seen = set()
    for project in projects:
        for key in ("slug", "name", "status", "summary"):
            if not project.get(key):
                raise BuildError(f"projects.toml: a project has no {key}")
        if not re.fullmatch(r"[a-z0-9-]+", project["slug"]):
            raise BuildError(f"projects.toml: slug {project['slug']!r} must be lower-case letters, digits and hyphens")
        if project["slug"] in seen:
            raise BuildError(f"projects.toml: slug {project['slug']!r} is used twice")
        seen.add(project["slug"])
        if project["status"] not in STATUSES:
            raise BuildError(f"projects.toml: {project['name']} has the unknown status {project['status']!r}")
        check_repository(project)
        check_docs_fallback(project)
        check_docs_pin(project)
        if "logo" in project and not (isinstance(project["logo"], str) and LOGO.fullmatch(project["logo"])):
            raise BuildError(f"projects.toml: logo {project['logo']!r} must be an image under /assets/img/")
        check_guides(project)
        check_offered(project)
    check_featured(projects)
    if unavailable:
        leave_out(projects, json.loads(unavailable.read_text(encoding="utf-8")))
    return projects


def leave_out(projects: list[dict], unavailable: Mapping[str, Collection[str]]) -> None:
    """Take these guides out of what the docs index offers. They stay in the guides."""
    for project in projects:
        lacking = unavailable.get(project["slug"], ())
        if project.get("docs_start") in lacking:
            del project["docs_start"]
        project["docs_shortcuts"] = [path for path in project.get("docs_shortcuts", []) if path not in lacking]


def check_featured(projects: list[dict]) -> None:
    """Refuse a list that leaves open which project the home page opens with, or whose choice has no page
    to lead to or cannot be tried yet. Which one to promote is written down, never worked out here."""
    for project in projects:
        if not isinstance(project.get("featured", False), bool):
            raise BuildError(f"projects.toml: {project['name']}: featured must be true or false")
    featured = [project for project in projects if project.get("featured")]
    if len(featured) > 1:
        raise BuildError(f"projects.toml: {', '.join(project['name'] for project in featured)} are all featured; keep one")
    for project in featured:
        if project.get("page") is not True or project["status"] == "in development":
            raise BuildError(f"projects.toml: {project['name']} cannot be featured without a page or while in development")


def check_repository(project: dict) -> None:
    """Refuse a repository or a release tag that the card could not link to."""
    repository = project.get("repository", "")
    if repository and not re.fullmatch(r"[\w.-]+/[\w.-]+", repository):
        raise BuildError(f"projects.toml: repository {repository!r} must be owner/name")
    if "release_tag" not in project:
        return
    tag = project["release_tag"]
    if not repository:
        raise BuildError(f"projects.toml: {project['name']} has a release_tag but no repository")
    if not (isinstance(tag, str) and RELEASE_TAG.fullmatch(tag)):
        raise BuildError(f"projects.toml: release_tag {tag!r} must be a version tag such as v1.2.3")


def check_docs_fallback(project: dict) -> None:
    """Refuse an address that is not the docs folder of the project's release. The whole address is
    written down, so moving release_tag alone stops the build until the new one has been looked at."""
    if "docs_fallback" not in project:
        return
    if "release_tag" not in project:
        raise BuildError(f"projects.toml: {project['name']} has a docs_fallback but no release_tag")
    address = f"https://github.com/{project['repository']}/tree/{project['release_tag']}/docs"
    if project["docs_fallback"] != address:
        raise BuildError(f"projects.toml: docs_fallback {project['docs_fallback']!r} must be {address}")


def check_docs_pin(project: dict) -> None:
    """Refuse a pin that does not name one release and the one commit its docs are read from."""
    tag, commit = project.get("docs_tag"), project.get("docs_commit")
    if tag is None and commit is None:
        return
    if tag is None or commit is None:
        raise BuildError(f"projects.toml: {project['name']} must have both docs_tag and docs_commit, or neither")
    if not project.get("repository"):
        raise BuildError(f"projects.toml: {project['name']} has a docs_tag but no repository")
    if not (isinstance(tag, str) and RELEASE_TAG.fullmatch(tag)):
        raise BuildError(f"projects.toml: docs_tag {tag!r} must be a version tag such as v1.2.3")
    if not (isinstance(commit, str) and re.fullmatch(r"[0-9a-f]{40}", commit)):
        raise BuildError(f"projects.toml: docs_commit {commit!r} must be a full commit ID of 40 hexadecimal digits")


def check_guides(project: dict) -> None:
    """Refuse a guide that llms.txt could not link to at a release."""
    guides = project.get("guides", [])
    if guides and not project.get("repository"):
        raise BuildError(f"projects.toml: {project['name']} has guides but no repository")
    for guide in guides:
        title, path = (guide.get("title"), guide.get("path")) if isinstance(guide, dict) else (None, None)
        if not (isinstance(title, str) and re.fullmatch(r"[^\[\]\\\n]+", title)):
            raise BuildError(f"projects.toml: a guide of {project['name']} needs a title without brackets: {guide!r}")
        if not (isinstance(path, str) and GUIDE_PATH.fullmatch(path)):
            raise BuildError(f"projects.toml: guide {path!r} must be a Markdown file of the repository, such as docs/a.md")


def offered(project: dict) -> list[str]:
    """The guides that the docs index offers for the project: where to start, then the shortcuts."""
    return [*([project["docs_start"]] if "docs_start" in project else []), *project.get("docs_shortcuts", [])]


def check_offered(project: dict) -> None:
    """Refuse a start or a shortcut that is no entry of the guides, where its title and its file are."""
    listed = [guide["path"] for guide in project.get("guides", [])]
    if "docs_start" in project and project["docs_start"] not in listed:
        raise BuildError(f"projects.toml: {project['name']}: docs_start {project['docs_start']!r} must be the path of one of its guides")
    shortcuts = project.get("docs_shortcuts", [])
    if not isinstance(shortcuts, list) or any(path not in listed for path in shortcuts):
        raise BuildError(f"projects.toml: {project['name']}: docs_shortcuts {shortcuts!r} must be a list of paths of its guides")


def fill(template: str, values: dict[str, str]) -> str:
    """Replace each {{ name }} in the template; a name without a value is an error."""

    def value(match: re.Match[str]) -> str:
        if match.group(1) not in values:
            raise BuildError(f"no value for {match.group(0)}")
        return values[match.group(1)]

    return FIELD.sub(value, template)


def card_link(project: dict, style: str = "card-link") -> str:
    """The one link a card carries: the project's page if it has one, otherwise its public repository,
    at the release tag when one is given. `style` is the link's class."""
    name = html.escape(project["name"])
    if project.get("page"):
        return f'<a class="{style}" href="/{project["slug"]}/">About {name}</a>'
    if project.get("repository"):
        url = f"https://github.com/{project['repository']}"
        if project.get("release_tag"):
            url += f"/tree/{project['release_tag']}"
        return f'<a class="{style}" href="{url}">{name} on GitHub</a>'
    return ""


def project_values(project: dict) -> dict[str, str]:
    """What the card and the project's page both show. A project without a logo shows no image."""
    logo = project.get("logo")
    return {
        "name": html.escape(project["name"]),
        "status_class": project["status"].replace(" ", "-"),
        "status_label": STATUSES[project["status"]],
        "logo": f'<img class="product-logo" src="{logo}" alt="" width="64" height="64">' if logo else "",
    }


def page_values(project: dict, partials: dict[str, str], pin: str | None) -> dict[str, str]:
    """What the project's page can name. The release is there only when the project has one, so a page
    that names a release it does not have stops the build. `pin` is the release of its hosted docs."""
    values = {**project_values(project), "docs_link": ""}
    if tag := project.get("release_tag"):
        values |= {"repository": project["repository"], "release_tag": tag, "release_version": tag.removeprefix("v")}
    if address := f"{DOCS_INDEX}{project['slug']}/" if pin else project.get("docs_fallback"):
        shown = {**values, "docs_url": address, "release_tag": pin or project["release_tag"]}
        values["docs_link"] = fill(partials["docs-link"], shown).strip()
    return values


def guide_address(project: dict, path: str, tag: str, pin: str | None, site: Path, sources: Collection[str] | None = None) -> str:
    """Where to read a guide of the project as of the release `tag`: its page in the hosted docs if those are of the same release, `pin`,
    and the file on GitHub otherwise. Refused: a guide or #heading that is not there, and a hosted page not made from the guide, of `sources`."""
    file, _, anchor = path.partition("#")
    listed = {guide["path"].partition("#")[0] for guide in project.get("guides", [])}
    if not GUIDE_PATH.fullmatch(path) or file not in listed:
        raise BuildError(f"{path} is not in a file that the guides of {project['name']} in projects.toml name")
    if pin != tag or not file.startswith("docs/"):
        return f"https://github.com/{project['repository']}/blob/{tag}/{path}"
    made = sources is None or file in sources
    if made and (route := llms.hosted_address(project["slug"], file, anchor, site)):
        return f"/{route}"
    raise BuildError(f"the hosted docs of {tag} have no {path}")


def guide_values(page: str, project: dict, pin: str | None, site: Path, sources: Collection[str] | None) -> dict[str, str]:
    """The address of each guide that the project's page names. The page describes release_tag, so without one it has none."""
    if not (tag := project.get("release_tag")):
        return {}
    named = [field for field in FIELD.findall(page) if field.startswith("guide ")]
    return {field: guide_address(project, field.removeprefix("guide "), tag, pin, site, sources) for field in named}


def docs_entry(project: dict, partials: dict[str, str], pin: str | None, site: Path, sources: Collection[str] | None) -> str:
    """What the docs index shows of a project: the release of its docs, where to start, shortcuts and the link to all of its guides.
    Nothing without docs, hosted or on GitHub. The guides are listed as of release_tag, so older hosted docs may lack one: it is left out."""
    values = page_values(project, partials, pin)
    if not values["docs_link"]:
        return ""
    tag, addresses = pin or project["release_tag"], {}
    titles = {guide["path"]: html.escape(guide["title"]) for guide in project.get("guides", [])}
    for path in offered(project):
        with contextlib.suppress(BuildError):
            addresses[path] = guide_address(project, path, tag, pin, site, sources)
    start = project.get("docs_start")
    shortcuts = "".join(f'<li><a href="{addresses[path]}">{titles[path]}</a></li>' for path in project.get("docs_shortcuts", []) if path in addresses)
    shown = {
        "slug": project["slug"],
        "docs_tag": tag,
        "start": f'<a class="button button-primary" href="{addresses[start]}">{titles[start]}</a>' if start in addresses else "",
        "shortcuts": f'<ul class="link-list shortcuts">{shortcuts}</ul>' if shortcuts else "",
    }
    return fill(partials["docs-entry"], values | shown).strip()


def card_values(project: dict) -> dict[str, str]:
    """What the card shows, and the opening of the home page for the featured project."""
    placeholder = project["summary"].startswith("Placeholder")
    return {
        **project_values(project),
        "slug": project["slug"],
        "summary": html.escape(project["summary"]),
        "summary_attributes": ' class="placeholder"' if placeholder else "",
        "link": card_link(project),
    }


def render_cards(template: str, projects: list[dict]) -> str:
    return "\n".join(fill(template, card_values(project)).strip() for project in projects)


def opening_action(projects: list[dict], partials: dict[str, str]) -> str:
    """What the home page opens with: the featured project, or the way to the list when there is none."""
    for project in projects:
        if project.get("featured"):
            shown = {**card_values(project), "link": card_link(project, "button button-primary")}
            return fill(partials["featured-project"], shown).strip()
    return partials["browse-projects"].strip()


def expand_includes(page: str, partials: dict[str, str]) -> str:
    """Put each partial where its <!-- include: name --> comment stands."""

    def partial(match: re.Match[str]) -> str:
        if match.group(1) not in partials:
            raise BuildError(f"no partial named {match.group(1)!r}")
        return partials[match.group(1)].strip()

    return INCLUDE.sub(partial, page)


def mark_current(page: str, url_path: str) -> str:
    """Mark the links to the page itself, so the navigation can show where the visitor is."""
    return page.replace(f'<a href="{url_path}">', f'<a href="{url_path}" aria-current="page">')


def is_noindex(tag: str, attributes: Mapping[str, str | None]) -> bool:
    """Whether a start tag in a page's head asks search engines to leave the page out."""
    values = {name: (value or "").lower() for name, value in attributes.items()}
    return tag == "meta" and values.get("name") == "robots" and "noindex" in (part.strip() for part in values.get("content", "").split(","))


class Robots(HTMLParser):
    """Reads whether the head of a page asks search engines not to index it. A comment asks nothing."""

    def __init__(self, page: str) -> None:
        super().__init__()
        self.in_head, self.noindex = False, False
        self.feed(page)
        self.close()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("head", "body"):
            self.in_head = tag == "head"
        self.noindex |= self.in_head and is_noindex(tag, dict(attrs))

    def handle_endtag(self, tag: str) -> None:
        if tag == "head":
            self.in_head = False


class StartTags(HTMLParser):
    """Finds where each start tag of a page is written. Comments and text are not tags."""

    def __init__(self, page: str) -> None:
        super().__init__()
        self.line_starts = [0, *(match.end() for match in re.finditer("\n", page))]
        self.spans: list[tuple[int, int]] = []
        self.feed(page)
        self.close()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        line, column = self.getpos()
        start = self.line_starts[line - 1] + column
        self.spans.append((start, start + len(self.get_starttag_text() or "")))


def prefix(address: str, base: str) -> str:
    """The address under the base, if it starts at the root of this site."""
    if address.startswith("/") and not address.startswith("//"):
        return base + address.removeprefix("/")
    return address


def prefix_srcset(value: str, base: str) -> str:
    """Prefix each image of a srcset that starts at the root. A browser parts the value after reading its
    character references, so it is parted that way here, and the prefix goes into the value as written."""
    read, written_at = "", []
    for piece in WRITTEN.finditer(value):
        characters = html.unescape(piece[0])
        read += characters
        written_at += [piece.start()] * len(characters)
    starts = [written_at[image.start(1)] for image in CANDIDATE.finditer(read) if prefix(image[1], base) != image[1]]
    for start in reversed(starts):
        # The image's own slash stays, written as it was.
        value = value[:start] + base.removesuffix("/") + value[start:]
    return value


def prefix_attribute(match: re.Match[str], base: str) -> str:
    name, equals, value = match.groups()
    if not (name in ADDRESS_ATTRIBUTES and equals and value and value[0] in "\"'"):
        return match.group(0)
    quote, inner = value[0], value[1:-1]
    inner = prefix_srcset(inner, base) if name == "srcset" else prefix(inner, base)
    return f"{name}{equals}{quote}{inner}{quote}"


def apply_base(page: str, base: str) -> str:
    """Prefix every link and image that starts at the root. Links to other hosts and to anchors stay as they are."""
    pieces, done = [], 0
    for start, end in StartTags(page).spans:
        pieces.append(page[done:start])
        pieces.append(ATTRIBUTE.sub(lambda match: prefix_attribute(match, base), page[start:end]))
        done = end
    return "".join(pieces) + page[done:]


def url_path(relative: Path) -> str:
    """The address of a page: a folder for index.html, the file itself otherwise."""
    if relative.name == "index.html":
        parent = relative.parent.as_posix()
        return "/" if parent == "." else f"/{parent}/"
    return f"/{relative.as_posix()}"


def render_page(
    source: str, path: str, partials: dict[str, str], cards: str, values: dict[str, str], base: str, noindex: bool
) -> str:
    page = fill(expand_includes(source, partials).replace("<!-- projects -->", cards), values)
    page = mark_current(page, path)
    if noindex and not Robots(page).noindex:
        # The same characters in a comment are no tag, and what is put after them stays in the comment.
        end = next((end for start, end in StartTags(page).spans if page[start:end] == CHARSET), None)
        if end is None:
            raise BuildError(f"{path}: no {CHARSET} to put the preview's noindex after")
        page = f"{page[:end]}\n{NOINDEX}{page[end:]}"
    page = apply_base(page, base)
    if "<!-- include" in page or "<!-- projects" in page:
        raise BuildError(f"{path}: an include comment was left in the page")
    return page


def sitemap(urls: list[str]) -> str:
    entries = "".join(f"  <url><loc>{html.escape(url)}</loc></url>\n" for url in sorted(urls))
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{entries}</urlset>\n'


def write_sitemap(site: Path, base: str, site_url: str) -> list[str]:
    """Write sitemap.xml for the pages a built site holds and lets search engines index, and return their
    addresses. Docs are listed only once they are in the site."""
    pages = [path for path in site.rglob("*.html") if path.is_file() and not Robots(path.read_text(encoding="utf-8")).noindex]
    root = f"{site_url.rstrip('/')}{base}"
    listed = sorted(root + quote(url_path(path.relative_to(site)).removeprefix("/")) for path in pages)
    (site / "sitemap.xml").write_text(sitemap(listed), encoding="utf-8")
    return listed


def build(
    src: Path, projects_file: Path, out: Path, base: str, site_url: str, noindex: bool = False, unavailable: Path | None = None
) -> list[str]:
    """Write the whole site to `out` and return the addresses listed in the sitemap."""
    if not (base.startswith("/") and base.endswith("/")):
        raise BuildError("--base must start and end with a slash")
    projects = load_projects(projects_file, unavailable)
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(src / "assets", out / "assets")
    return write_pages(src, projects, out, base, site_url, noindex, {})


def write_pages(
    src: Path, projects: list[dict], out: Path, base: str, site_url: str, noindex: bool, pins: Mapping[str, str], sources: Mapping[str, Collection[str]] | None = None
) -> list[str]:
    """Write the site's own pages and the files that list its pages, and return the addresses in the sitemap.
    `pins` maps a project's slug to the release of its docs, which must be in `out` already: every link to
    hosted docs is written for these projects and no other. The docs index is written when there are some, or a project has a
    docs_fallback. `sources` maps a pinned project's slug to the Markdown files its docs have pages of."""
    root = f"{site_url.rstrip('/')}{base}"
    noindex = noindex or base != "/"
    partials = {path.stem: path.read_text(encoding="utf-8") for path in sorted((src / "partials").glob("*.html"))}
    cards = render_cards(partials.pop("project-card"), projects)
    values = {f"/{project['slug']}/": page_values(project, partials, pins.get(project["slug"])) for project in projects}
    owners = {f"/{project['slug']}/": project for project in projects}
    values["/"] = {"opening_action": opening_action(projects, partials)}
    has_docs = bool(pins) or any("docs_fallback" in project for project in projects)
    if has_docs:
        entries = (docs_entry(project, partials, pins.get(project["slug"]), out, (sources or {}).get(project["slug"])) for project in projects)
        values[DOCS_INDEX] = {"docs_list": "\n".join(entries)}

    for source in sorted((src / "pages").rglob("*.html")):
        relative = source.relative_to(src / "pages")
        path = url_path(relative)
        if path == DOCS_INDEX and not has_docs:
            continue
        try:
            # A canonical link and a share image are read outside the site, so they need whole addresses.
            addresses = {"site_root": root, "canonical": root + quote(path.removeprefix("/"))}
            shared = {**addresses, "docs_index": DOCS_INDEX if has_docs else "#"}
            text, filled = source.read_text(encoding="utf-8"), {**values.get(path, {}), **shared}
            if project := owners.get(path):
                slug = project["slug"]
                filled |= guide_values(text, project, pins.get(slug), out, (sources or {}).get(slug))
            page = render_page(text, path, partials, cards, filled, base, noindex)
        except BuildError as error:
            raise BuildError(f"{relative}: {error}") from error
        target = out / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(page, encoding="utf-8")

    listed = write_sitemap(out, base, site_url)
    robots = f"User-agent: *\nAllow: /\n\nSitemap: {root}sitemap.xml\n"
    (out / "robots.txt").write_text(robots, encoding="utf-8")
    llms.write(out, projects, base, pins, sources)
    return listed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the site into a folder.")
    parser.add_argument("--base", default="/", help="path the site is served under, with both slashes (default: /)")
    parser.add_argument("--site-url", default="https://finkyagents.ai", help="scheme and host of the site")
    parser.add_argument("--out", type=Path, default=ROOT / "_site", help="output folder (default: _site)")
    parser.add_argument("--noindex", action="store_true", help="ask search engines not to index any page")
    parser.add_argument("--unavailable", type=Path, help="guides to leave off the docs index, as check_release.py writes them")
    args = parser.parse_args(argv)
    try:
        listed = build(ROOT / "src", ROOT / "projects.toml", args.out, args.base, args.site_url, args.noindex, args.unavailable)
    except BuildError as error:
        print(f"build: {error}", file=sys.stderr)
        return 1
    print(f"build: wrote {args.out} ({len(listed)} pages in the sitemap)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
