"""Check that the releases projects.toml names are what they were when the entry was written.

    python scripts/check_release.py [--guides] [--unavailable FILE]

--guides asks only about the guides that the pages and the docs index name; the deploy does, as promote_docs.py checks each pin.
--unavailable writes the guides that only the docs index names and a release lacks, for build.py and promote_docs.py to leave out.

For a docs pin and for a docs_fallback alike: the release is published, immutable and not a pre-release,
its tag exists, and no branch has a name that the address of the docs folder could mean instead. Then

    docs_tag, docs_commit   the tag leads to that commit, and the commit holds docs/index.md
    docs_fallback           the tag's commit holds a docs folder, and the address itself answers
    release_tag             its commit holds each file and heading that the project's page names with a guide
    docs_start, docs_shortcuts  those the docs index opens on GitHub are looked for in the commit of the docs it lists;
                            one that is not there is reported and left off the index, and fails nothing

Everything is asked signed out, as a visitor would. A redirect is refused: it means that the repository
was renamed or moved, and the entry no longer names it.
"""

from __future__ import annotations

import argparse
import http.client
import json
import re
import sys
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from build import FIELD, ROOT, BuildError, load_projects, offered
from stage_docs import git

# What GitHub's API says of a release whose tag and files can no longer change.
STATE = {"draft": False, "prerelease": False, "immutable": True}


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


def read(url: str, accept: str = "*/*") -> bytes:
    """What the address answers with 200, asked without credentials."""
    request = urllib.request.Request(url, headers={"User-Agent": "release-check", "Accept": accept})  # noqa: S310  the addresses of a Source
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


def mode(repository: str, commit: str, path: str, folder: Path, source: Source) -> str:
    """The mode Git keeps for the path in that commit, or nothing when the commit has no such path."""
    git(folder, "init", "--quiet", "--bare")
    git(folder, "fetch", "--quiet", "--no-tags", "--depth", "1", f"{source.git}{repository}.git", commit)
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


def anchors(repository: str, commit: str, path: str, source: Source) -> list[str]:
    """The fragments that lead somewhere in a Markdown file, as GitHub renders it for its readers."""
    url = f"{source.api}repos/{repository}/contents/{path}?ref={commit}"
    page = read(url, "application/vnd.github.html+json").decode("utf-8", "replace")
    return re.findall(r'<a [^<>]*\b(?:id|name)="user-content-([^"]*)"', page)


def named_guides(project: dict, page: Path) -> dict[str, list[str]]:
    """The guides that the site may link on GitHub, by the key whose release must hold them: those the project's page names, and
    those the docs index offers. Hosted docs have the ones under docs/, and the build leaves out what they lack."""
    named = {"release_tag": page_guides(page)}
    if "docs_tag" in project:
        named["docs_tag"] = [path for path in offered(project) if not path.startswith("docs/")]
    elif "docs_fallback" in project:
        named["release_tag"] += offered(project)
    return {key: list(dict.fromkeys(paths)) for key, paths in named.items() if paths and key in project}


def missing_guides(project: dict, named: list[str], tag: str, source: Source) -> dict[str, str]:
    """The named guides that the release lacks, each with what is wrong."""
    repository, found = project["repository"], {}
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        commit = released_commit(repository, tag, folder, source)
        for path in named:
            file, _, anchor = path.partition("#")
            if mode(repository, commit, file, folder, source) not in ("100644", "100755"):
                found[path] = f"{tag} has no {file}"
            elif anchor and anchor not in anchors(repository, commit, file, source):
                found[path] = f"{tag} has no {path}"
    return found


def page_guides(page: Path) -> list[str]:
    """The guides that a project's page names."""
    fields = FIELD.findall(page.read_text(encoding="utf-8")) if page.is_file() else []
    return [field.removeprefix("guide ") for field in fields if field.startswith("guide ")]


def check_pages(projects: list[dict], src: Path, source: Source = GITHUB, unavailable: dict[str, list[str]] | None = None) -> list[str]:
    """What is wrong with the guides that the projects' pages and the docs index name, each with the project's slug and the key.
    A guide that only the docs index names is no problem when the release lacks it: the index can do without it.
    It is printed, and added to `unavailable` under the project's slug."""
    problems, unavailable = [], {} if unavailable is None else unavailable
    for project in projects:
        slug = project["slug"]
        page = src / "pages" / slug / "index.html"
        for key, named in named_guides(project, page).items():
            # The page describes release_tag, so only there does it need what it names.
            needed = page_guides(page) if key == "release_tag" else []
            try:
                for path, problem in missing_guides(project, named, project[key], source).items():
                    if path in needed:
                        problems.append(f"{slug}: {key}: {problem}")
                    else:
                        print(f"check_release: left off the docs index: {slug}: {key}: {problem}")
                        unavailable.setdefault(slug, []).append(path)
            except BuildError as error:
                problems.append(f"{slug}: {key}: {error}")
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


def main(source: Source = GITHUB, guides_only: bool = False, unavailable: Path | None = None) -> int:
    try:
        projects = load_projects(ROOT / "projects.toml")
    except BuildError as error:
        print(f"check_release: {error}", file=sys.stderr)
        return 1
    lacking: dict[str, list[str]] = {}
    problems = ([] if guides_only else check(projects, source)) + check_pages(projects, ROOT / "src", source, lacking)
    if unavailable:
        unavailable.write_text(json.dumps(lacking), encoding="utf-8")
    for problem in problems:
        print(f"check_release: {problem}", file=sys.stderr)
    if not problems and not lacking:
        print("check_release: everything asked about leads to its release")
    return 1 if problems else 0


def command_line(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check the releases that projects.toml names.")
    parser.add_argument("--guides", action="store_true", help="ask only about the guides that the site names")
    parser.add_argument("--unavailable", type=Path, help="write the guides to leave off the docs index to this file")
    args = parser.parse_args(argv)
    return main(guides_only=args.guides, unavailable=args.unavailable)


if __name__ == "__main__":
    sys.exit(command_line())
