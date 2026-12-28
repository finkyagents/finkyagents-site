"""Compare the projects in projects.toml with their public releases, and propose a newer one for review.

    python scripts/track_releases.py          report, and change nothing
    python scripts/track_releases.py --open   also open a pull request for each newer release

A pull request moves the release keys the project has, once the new release passes check_release.py. It moves no
wording: what no longer fits is listed in it. What is wrong with the release shown now fails the run. A project
has one open pull request at most, and a release is proposed once, so a reverted one does not come back.

The projects are read signed out. Only gh, which is asked about the site's own repository, uses GH_TOKEN and GH_REPO.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
from collections import Counter
from functools import partial
from pathlib import Path

from build import RELEASE_TAG, ROOT, BuildError, fill, load_projects
from check_release import GITHUB, Source, check, read, released_commit, tag_commit
from stage_docs import git

MARKETPLACE_LINK = re.compile(r"marketplace\.visualstudio\.com/items\?itemName=([\w-]+)\.([\w-]+)")
MANIFEST = "_apis/public/gallery/publisher/{}/extension/{}/latest/assetbyname/Microsoft.VisualStudio.Code.Manifest"


def github(method: str, path: str, **fields: object):
    """What GitHub's API answers about the site's own repository."""
    command = ["gh", "api", "--method", method, f"repos/{{owner}}/{{repo}}/{path}", *(["--input", "-"] if fields else [])]
    run = subprocess.run(command, input=json.dumps(fields), capture_output=True, encoding="utf-8")  # noqa: S603  no shell
    if run.returncode:
        raise BuildError(f"{method} {path} failed: {run.stderr.strip()} {run.stdout}")
    return json.loads(run.stdout)


def read_object(url: str, what: str) -> dict:
    found = json.loads(read(url))
    if not isinstance(found, dict):
        raise BuildError(f"{url} is not {what}")
    return found


def version(tag: str) -> tuple[int, ...]:
    return tuple(map(int, tag.removeprefix("v").split(".")))


def shown_tag(project: dict) -> str:
    """The newest release the entry names: docs may be held back at an earlier one."""
    return max((project[key] for key in ("release_tag", "docs_tag") if key in project), key=version)


def newer_tag(project: dict, source: Source) -> str:
    """The latest release's tag if it is newer than the one shown. GitHub names no draft and no pre-release
    here, and a branch or a tag without a release is never looked at."""
    tag = read_object(f"{source.api}repos/{project['repository']}/releases/latest", "a release").get("tag_name")
    if not (isinstance(tag, str) and RELEASE_TAG.fullmatch(tag)):
        raise BuildError(f"the latest release {tag!r} has no plain version, so it is not proposed")
    return tag if version(tag) > version(shown_tag(project)) else ""


def shown_docs(project: dict, folder: Path, source: Source) -> tuple[str, str]:
    """The release the entry links the guides at, and its commit, which is fetched."""
    tag = project.get("docs_tag") or project["release_tag"]
    commit = project.get("docs_commit") or tag_commit(project["repository"], tag, folder, source)
    git(folder, "init", "--quiet", "--bare")
    git(folder, "fetch", "--quiet", "--no-tags", "--depth", "1", f"{source.git}{project['repository']}.git", commit)
    return tag, commit


def sections(text: str) -> dict[str, str]:
    """A Markdown file's headings in their order, each under the fragment that GitHub gives it."""
    found, seen = {}, Counter()
    # A line in a code block is no heading. The block ends at a fence of its own character and at least its
    # length, or with the file.
    fenced = r"(?ms)^ {0,3}(?=(?:```+[^`\n]*$|~~~))((`|~)\2{2,}).*?(?:^ {0,3}\1\2*[ \t]*$|\Z)"
    for title in re.findall(r"(?m)^#+ +(.+?)\s*$", re.sub(fenced, "", text)):
        title = title.replace("`", "")
        fragment = numbered = re.sub(r"[^\w\- ]", "", title.lower()).replace(" ", "-")
        # A fragment belongs to one heading, also when it reads like another heading's numbered one.
        while numbered in found:
            seen[fragment] += 1
            numbered = f"{fragment}-{seen[fragment]}"
        found[numbered] = title
    return found


def stale_guides(project: dict, tag: str, commit: str, folder: Path) -> list[str]:
    """The guides that the fetched commit lacks, or has under another heading than the listed title."""
    found, files = [], git(folder, "ls-tree", "-r", "--name-only", "-z", commit).decode("utf-8", "replace").split("\0")
    for title, path in ((guide["title"], guide["path"]) for guide in project.get("guides", [])):
        file, _, anchor = path.partition("#")
        text = git(folder, "show", f"{commit}:{file}").decode("utf-8", "replace") if file in files else ""
        headings = sections(text)
        if title != (headings.get(anchor) if anchor else next(iter(headings.values()), None)):
            found.append(f"guide {path} has no heading {title!r} in {tag}" if text else f"guide {file} is not in {tag}")
    return found


def marketplace_differences(project: dict, tag: str, src: Path, source: Source) -> list[str]:
    """Where the extension that the project's page links to differs from the release or from the page."""
    page = src / "pages" / project["slug"] / "index.html"
    text = page.read_text(encoding="utf-8") if page.is_file() else ""
    if not (link := MARKETPLACE_LINK.search(text)):
        return []
    try:
        manifest = read_object(source.marketplace.format(publisher=link[1]) + MANIFEST.format(*link.groups()), "a manifest")
    except (BuildError, ValueError) as error:
        return [f"Marketplace: {error}"]
    found, served = [], manifest.get("version")
    if served != tag.removeprefix("v"):
        found.append(f"the Marketplace serves {served!r}, not {tag}")
    engines, stated = manifest.get("engines"), re.search(r"VS Code (\d+\.\d+(\.\d+)?) or later", text)
    needed = engines.get("vscode") if isinstance(engines, dict) else None
    # "Or later" is a lowest version and nothing else: any other range leaves some of those versions out.
    # VS Code ignores space around a range, reads each number in base 10, and "x" for the patch number as 0.
    floor = re.fullmatch(r"(?:\^|>=)(\d+)\.(\d+)\.(\d+|x)", needed.strip()) if isinstance(needed, str) else None
    if stated and (not floor or version(".".join(floor.groups()).replace("x", "0")) != (*version(stated[1]), 0)[:3]):
        found.append(f"the extension needs VS Code {needed!r}, and the page says {stated[1]} or later")
    if (project["status"] == "preview") != (manifest.get("preview") is True):
        found.append(f"the status is {project['status']!r}, and the extension has preview {manifest.get('preview')!r}")
    return found


def comparison(project: dict, commit: str, folder: Path, source: Source) -> str:
    """A link from the commit shown to the fetched one, and the documentation that changed between them."""
    try:
        tag, before = shown_docs(project, folder, source)
    except BuildError:
        return "The commit shown now cannot be read any more, so the two cannot be compared: read the new docs as a whole."
    paths = {"docs", "README.md", *(guide["path"].partition("#")[0] for guide in project.get("guides", []))}
    # Git quotes a name with a line break, so no name can end the block it is shown in.
    changed = git(folder, "diff", "--name-status", before, commit, "--", *paths).decode("utf-8", "replace") or "none\n"
    link = f"[Compare](https://github.com/{project['repository']}/compare/{before}...{commit}) it with {tag}, commit `{before}`."
    return f"{link}\n\nChanged documentation:\n\n```\n{changed}```"


def prepare(project: dict, tag: str, folder: Path, src: Path, source: Source) -> tuple[str, dict[str, str], str]:
    """The tag of a newer release, the keys it changes and the text of its pull request, once it passes its checks."""
    repository = project["repository"]
    commit = released_commit(repository, tag, folder, source)
    keys = {"release_tag": tag, "docs_fallback": f"https://github.com/{repository}/tree/{tag}/docs", "docs_tag": tag, "docs_commit": commit}
    keys = {key: value for key, value in keys.items() if key in project}
    if refused := check([{**project, **keys}], source):
        raise BuildError("\n".join(refused))
    shown_docs({**project, **keys}, folder, source)
    findings = stale_guides(project, tag, commit, folder) + marketplace_differences(project, tag, src, source)
    values = {
        "name": project["name"], "tag": tag, "old_tag": shown_tag(project), "repository": repository, "commit": commit,
        "findings": "\n".join(f"- To review: {finding}." for finding in findings) or "- No difference was found in the guides or the Marketplace.",
        "keys": "\n".join(f"| `{key}` | `{project[key]}` | `{value}` |" for key, value in keys.items()),
        "comparison": comparison(project, commit, folder, source),
    }  # fmt: skip
    return tag, keys, fill((ROOT / ".github/release-update.md").read_text(encoding="utf-8"), values)


def review(project: dict, src: Path, source: Source) -> tuple[list[str], tuple[str, dict[str, str], str] | None]:
    """What is wrong with the release shown now, and what prepare() gives for the next one if there is one."""
    flags, update = check([project], source), None
    flags += [f"{project['slug']}: {problem}" for problem in marketplace_differences(project, shown_tag(project), src, source)]
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        try:
            if tag := newer_tag(project, source):
                update = prepare(project, tag, folder, src, source)
        except (BuildError, ValueError) as error:
            flags.append(f"{project['slug']}: newer release: {error}")
        try:
            if "docs_fallback" not in project and (tag := project.get("release_tag")):
                released_commit(project["repository"], tag, folder, source)
            tag, commit = shown_docs(project, folder, source)
            flags += [f"{project['slug']}: {problem}" for problem in stale_guides(project, tag, commit, folder)]
        except BuildError as error:
            flags.append(f"{project['slug']}: {error}")
    return flags, update


def edited(text: str, slug: str, keys: dict[str, str]) -> str:
    """projects.toml with the new values in the project's own entry, and every other character as it was."""
    entries = re.split(r"(?m)^(?=\[\[project\]\])", text)
    at = next(i for i, entry in enumerate(entries) if tomllib.loads(entry).get("project", [{}])[0].get("slug") == slug)
    for key, value in keys.items():
        # The key bare or quoted, and the value in any of TOML's quotes, which stay as they are, as does the
        # line break that may follow three of them.
        assignment = rf"""(?m)^([ \t]*(["']?){key}\2[ \t]*=[ \t]*)((\"\"\"|'''|"|')\n?)(?s:.*?)\4"""
        entries[at] = re.sub(assignment, rf"\g<1>\g<3>{value}\g<4>", entries[at], count=1)
    # Floats are compared as they are written, since nan is not equal to itself.
    parsed = partial(tomllib.loads, parse_float=str)
    wanted = parsed(text)
    next(project for project in wanted["project"] if project.get("slug") == slug).update(keys)
    result = "".join(entries)
    try:
        if parsed(result) == wanted:
            return result
    except tomllib.TOMLDecodeError:
        pass
    raise BuildError(f"projects.toml cannot be edited so that only {', '.join(keys)} change")


def propose(project: dict, tag: str, keys: dict[str, str], body: str, text: str) -> str:
    """Open the pull request, unless the project has one or the release had one. Returns what was done."""
    title, prefix = f"Move {project['name']} to release {tag}", f"release-update/{project['slug']}/"
    content, branch, base = edited(text, project["slug"], keys).encode(), prefix + tag, os.environ["GITHUB_SHA"]
    branches = {ref["ref"].removeprefix("refs/heads/") for ref in github("GET", f"git/matching-refs/heads/{prefix}")}
    for name in sorted(branches | {branch}):
        for pull in github("GET", f"pulls?state=all&head={{owner}}:{name}"):
            if pull["state"] == "open" or name == branch:
                return f"{tag} is not proposed: {pull['html_url']}, for {name.removeprefix(prefix)}, is {pull['state']}"
    # A branch without a pull request is what a failed run left behind.
    if branch in branches:
        github("PATCH", f"git/refs/heads/{branch}", sha=base, force=True)
    else:
        github("POST", "git/refs", ref=f"refs/heads/{branch}", sha=base)
    blob = github("GET", f"contents/projects.toml?ref={base}")["sha"]
    github("PUT", "contents/projects.toml", message=title, content=base64.b64encode(content).decode(), sha=blob, branch=branch)
    return f"opened {github('POST', 'pulls', title=title, head=branch, base='main', body=body)['html_url']}"


def run(projects_file: Path, src: Path, source: Source, opens: bool) -> tuple[list[str], list[str]]:
    """What is wrong, and a note on each newer release. A project that fails keeps no other back."""
    flags, notes = [], []
    for project in (project for project in load_projects(projects_file) if {"release_tag", "docs_tag"} & project.keys()):
        slug, (found, update) = project["slug"], review(project, src, source)
        flags += found
        if not update:
            continue
        notes.append(f"{slug}: {update[0]} is newer than {shown_tag(project)} and passes its checks\n\n{update[2]}")
        try:
            if opens:
                notes.append(f"{slug}: {propose(project, *update, projects_file.read_text(encoding='utf-8'))}")
        except BuildError as error:
            flags.append(f"{slug}: {update[0]} could not be proposed: {error}")
    return flags, notes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare the projects with their public releases.")
    parser.add_argument("--open", action="store_true", help="open a pull request for each newer release")
    args = parser.parse_args(argv)
    try:
        flags, notes = run(ROOT / "projects.toml", ROOT / "src", GITHUB, args.open)
    except BuildError as error:
        flags, notes = [str(error)], []
    print("\n\n".join([*notes, *(f"To review: {flag}" for flag in flags)] or ["Every project is at its latest release"]))
    # GitHub Actions names a file for what the next job reads.
    if name := os.environ.get("GITHUB_OUTPUT"):
        with Path(name).open("a", encoding="utf-8") as file:
            file.write(f"newer={'true' if notes else 'false'}\n")
    return 1 if flags else 0


if __name__ == "__main__":
    sys.exit(main())
