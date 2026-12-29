"""Check that the releases projects.toml names are what they were when the entry was written.

    python scripts/check_release.py

For a docs pin and for a docs_fallback alike: the release is published, immutable and not a pre-release,
its tag exists, and no branch has a name that the address of the docs folder could mean instead. Then

    docs_tag, docs_commit   the tag leads to that commit, and the commit holds docs/index.md
    docs_fallback           the tag's commit holds a docs folder, and the address itself answers
    release_tag             its commit holds each file and heading that the project's page names with a guide

Everything is asked signed out, as a visitor would. A redirect is refused: it means that the repository
was renamed or moved, and the entry no longer names it.
"""

from __future__ import annotations

import http.client
import json
import re
import sys
import tempfile
import urllib.error
import urllib.request
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from build import FIELD, ROOT, BuildError, load_projects
from stage_docs import git

# What GitHub's API says of a release whose tag and files can no longer change.
STATE = {"draft": False, "prerelease": False, "immutable": True}
# What holds no heading, whichever starts first. A code block ends at a fence of its own character and at least
# its length, or with the file. A comment that opens a line ends at "-->" or with the file; one inside a line ends
# in its own paragraph, or is text. A code span is matched only so that a "<!--" in it opens nothing.
HIDDEN = re.compile(
    r"\A---[ \t]*\n.*?^---[ \t]*$"
    r"|^ {0,3}(?=(?:```+[^`\n]*$|~~~))(?P<fence>(?P<mark>`|~)(?P=mark){2,}).*?(?:^ {0,3}(?P=fence)(?P=mark)*[ \t]*$|\Z)"
    r"|(?P<code>(?<!`)(?P<ticks>`+)(?!`)[^\n]+?(?<!`)(?P=ticks)(?!`))"
    r"|^ {0,3}<!--.*?(?:-->|\Z)"
    r"|<!--(?:(?!\n[ \t]*\n|\n {0,3}#).)*?-->",
    re.MULTILINE | re.DOTALL,
)
BREAK = re.compile(r" {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*")
BLOCK = re.compile(r" {0,3}(?:[>|<]|(?:[-*+]|\d+[.)])(?:[ \t]|$))")


@dataclass(frozen=True)
class Source:
    """The addresses a project is read from."""

    git: str = "https://github.com/"
    api: str = "https://api.github.com/"
    web: str = "https://github.com/"
    # The host that marketplace.visualstudio.com redirects to for a publisher's files.
    marketplace: str = "https://{publisher}.gallery.vsassets.io/"


GITHUB = Source()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Follows nothing, so that a redirect is an answer like any other that is not 200."""

    def redirect_request(self, req, fp, code, msg, headers, newurl) -> None:
        return None


OPENER = urllib.request.build_opener(NoRedirect)


def read(url: str) -> bytes:
    """What the address answers with 200, asked without credentials."""
    request = urllib.request.Request(url, headers={"User-Agent": "release-check"})  # noqa: S310  the addresses of a Source
    try:
        with OPENER.open(request, timeout=30) as response:
            # Another 2xx answer, such as 204, gives a visitor no page.
            if response.status != 200:
                raise BuildError(f"{url} answers {response.status}, not 200")
            return response.read()
    except urllib.error.HTTPError as error:
        error.close()
        hint = "; signed-out requests have an hourly limit, so try again later" if error.code in (403, 429) else ""
        raise BuildError(f"{url} answers {error.code}, not 200{hint}") from error
    except (OSError, http.client.HTTPException) as error:
        raise BuildError(f"{url} cannot be reached: {error}") from error


def check_published(repository: str, tag: str, source: Source) -> None:
    """Refuse a tag without a release, a draft, a pre-release and a release that can still change."""
    url = f"{source.api}repos/{repository}/releases/tags/{tag}"
    try:
        release = json.loads(read(url))
    except ValueError as error:
        raise BuildError(f"{url} is not a release") from error
    if not isinstance(release, dict):
        raise BuildError(f"{url} is not a release")
    for key, wanted in {"tag_name": tag, **STATE}.items():
        if release.get(key) != wanted:
            raise BuildError(f"release {tag} has {key} {release.get(key)!r}, not {wanted!r}")


def tag_commit(repository: str, tag: str, folder: Path, source: Source) -> str:
    """The commit the tag leads to, once nothing else can be meant by the tag's name in an address."""
    name, peeled = f"refs/tags/{tag}", f"refs/tags/{tag}^{{}}"
    branches = [f"refs/heads/{tag}", f"refs/heads/{tag}/docs"]
    listed = git(folder, "ls-remote", f"{source.git}{repository}.git", name, peeled, *branches).decode("utf-8", "replace")
    # Git lists every ref that ends in one of the names, so only the whole name counts.
    refs = {ref: commit for commit, ref in (line.split("\t", 1) for line in listed.splitlines())}
    if name not in refs:
        raise BuildError(f"the repository has no tag {tag}")
    if taken := [branch.removeprefix("refs/heads/") for branch in branches if branch in refs]:
        raise BuildError(f"the repository has a branch {taken[0]} beside the tag {tag}, so an address may lead to either")
    # An annotated tag is an object of its own; the peeled name is the commit it was put on.
    return refs.get(peeled, refs[name])


def released_commit(repository: str, tag: str, folder: Path, source: Source) -> str:
    check_published(repository, tag, source)
    return tag_commit(repository, tag, folder, source)


def fetch(repository: str, commit: str, folder: Path, source: Source) -> None:
    git(folder, "init", "--quiet", "--bare")
    git(folder, "fetch", "--quiet", "--no-tags", "--depth", "1", f"{source.git}{repository}.git", commit)


def mode(repository: str, commit: str, path: str, folder: Path, source: Source) -> str:
    """The mode Git keeps for the path in that commit, or nothing when the commit has no such path."""
    fetch(repository, commit, folder, source)
    return git(folder, "ls-tree", commit, "--", path).decode("utf-8", "replace").partition(" ")[0]


def check_pin(project: dict, source: Source = GITHUB) -> None:
    """Refuse a pin whose tag is not a release, or does not lead to the pinned commit."""
    repository, tag, commit = project["repository"], project["docs_tag"], project["docs_commit"]
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        if (found := released_commit(repository, tag, folder, source)) != commit:
            raise BuildError(f"{tag} is on commit {found}, not on docs_commit {commit}")
        if mode(repository, commit, "docs/index.md", folder, source) not in ("100644", "100755"):
            raise BuildError(f"{tag} has no docs/index.md, the page the docs start on")


def check_fallback(project: dict, source: Source = GITHUB) -> None:
    """Refuse a docs_fallback that does not lead a visitor to the docs folder of the release."""
    repository, tag = project["repository"], project["release_tag"]
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        commit = released_commit(repository, tag, folder, source)
        if mode(repository, commit, "docs", folder, source) != "040000":
            raise BuildError(f"{tag} has no docs folder")
    # load_projects refuses a docs_fallback that is any other address.
    read(f"{source.web}{repository}/tree/{tag}/docs")


def visible(text: str) -> str:
    """A Markdown file without what GitHub shows no heading of: front matter, code blocks and comments."""

    def kept(match: re.Match[str]) -> str:
        return match["code"] or ""

    return HIDDEN.sub(kept, text)


def headings(text: str) -> Iterator[str]:
    """The titles of a Markdown file's headings, written with "#" or underlined, in their order."""
    paragraph: list[str] = []
    # Lines of a list, a quote, a table or HTML, up to a blank line: an underline there makes no heading.
    block = False
    for line in visible(text).splitlines():
        if atx := re.match(r"#+ +(.+?)\s*$", line):
            yield atx[1]
            paragraph, block = [], False
        elif paragraph and re.fullmatch(r" {0,3}(=+|-+)[ \t]*", line):
            yield " ".join(paragraph)
            paragraph = []
        elif not line.strip() or BREAK.fullmatch(line):
            paragraph, block = [], False
        elif block or BLOCK.match(line) or (not paragraph and line.startswith(("    ", "\t"))):
            paragraph, block = [], True
        else:
            paragraph.append(line.strip())


def sections(text: str) -> dict[str, str]:
    """A Markdown file's headings in their order, each under the fragment that GitHub gives it."""
    found, seen = {}, Counter()
    for title in headings(text):
        title = title.replace("`", "")
        fragment = numbered = re.sub(r"[^\w\- ]", "", title.lower()).replace(" ", "-")
        # A fragment belongs to one heading, also when it reads like another heading's numbered one.
        while numbered in found:
            seen[fragment] += 1
            numbered = f"{fragment}-{seen[fragment]}"
        found[numbered] = title
    return found


def missing_guides(project: dict, page: str, source: Source) -> list[str]:
    """The guides the page names that release_tag lacks. A build links them on GitHub there when the hosted docs
    are of another release, or none."""
    named = [field.removeprefix("guide ") for field in FIELD.findall(page) if field.startswith("guide ")]
    if not (named and "release_tag" in project):
        return []
    repository, tag, found = project["repository"], project["release_tag"], []
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        commit = released_commit(repository, tag, folder, source)
        fetch(repository, commit, folder, source)
        files = git(folder, "ls-tree", "-r", "--name-only", "-z", commit).decode("utf-8", "replace").split("\0")
        for path in named:
            file, _, anchor = path.partition("#")
            if file not in files:
                found.append(f"{tag} has no {file}")
                continue
            if anchor and anchor not in sections(git(folder, "show", f"{commit}:{file}").decode("utf-8", "replace")):
                found.append(f"{tag} has no {path}")
            index = file.removesuffix("README.md") + "index.md"
            # Hosted docs of this release show index.md as the folder's page, so a link to the README would open the other file.
            hosted = project.get("docs_tag") == tag and file.startswith("docs/")
            if hosted and file.endswith("/README.md") and index in files:
                found.append(f"{file} is not rendered beside index.md in {tag}")
    return found


def check_pages(projects: list[dict], src: Path, source: Source = GITHUB) -> list[str]:
    """What is wrong with the guides that the projects' pages name, each with the project's slug."""
    problems = []
    for project in projects:
        page = src / "pages" / project["slug"] / "index.html"
        try:
            if page.is_file():
                found = missing_guides(project, page.read_text(encoding="utf-8"), source)
                problems += [f"{project['slug']}: release_tag: {problem}" for problem in found]
        except BuildError as error:
            problems.append(f"{project['slug']}: release_tag: {error}")
    return problems


def check(projects: list[dict], source: Source = GITHUB) -> list[str]:
    """What is wrong with the pins and the fallbacks, each with the project's slug and the key."""
    problems = []
    for project in projects:
        for key, verify in (("docs_commit", check_pin), ("docs_fallback", check_fallback)):
            try:
                if key in project:
                    verify(project, source)
            except BuildError as error:
                problems.append(f"{project['slug']}: {key}: {error}")
    return problems


def main(source: Source = GITHUB) -> int:
    try:
        projects = load_projects(ROOT / "projects.toml")
    except BuildError as error:
        print(f"check_release: {error}", file=sys.stderr)
        return 1
    problems = check(projects, source) + check_pages(projects, ROOT / "src", source)
    for problem in problems:
        print(f"check_release: {problem}", file=sys.stderr)
    if not problems:
        print("check_release: every docs pin, docs_fallback and guide of a page leads to its release")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
