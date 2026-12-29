"""Render the docs of each project pinned in projects.toml into a staging folder, outside the published site.

    python scripts/stage_docs.py [--out _staging] [--base /name/ --site-url URL] [--noindex]

The commit a project's docs_commit names is fetched without credentials and read from Git's own objects:
nothing is checked out, and no file of the project is run or read as configuration. Each project gets

    <out>/<project>/site     its docs, as they would be served at docs/<project>/ of the site
    <out>/<project>/trusted  the same pages with none of its text and files: what the renderer writes itself
    <out>/<project>/sources.txt  the Markdown files that the pages were made from, one on each line

Docs that add anything that runs to their trusted pages are refused. A failure leaves no staging folder, and no
copy of the source is kept. promote_docs.py stages the docs the same way, in a folder of its own, before it puts
them into a site.
"""

from __future__ import annotations

import argparse
import codecs
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath

from build import ROOT, BuildError, load_projects
from build_docs import configuration, render_checked

KEPT = {".md", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif"}
# Images a project keeps beside its docs that belong to no page: the card GitHub shows for the repository.
NOT_DOCS = {"images/social-preview.png"}
# Marks a staging folder: the next run may replace it.
MARKER = ".staged-docs"
# Names, beside a project's two folders, the files its pages were made from.
SOURCES = "sources.txt"
# A Git tree may hold any name, ".." too, so a name is checked before it becomes a path on this machine.
NAME = re.compile(r"([A-Za-z0-9_-][\w.-]*/)*[A-Za-z0-9_-][\w.-]*", re.ASCII)
# What a project writes under the title of docs/index.md for readers of its main branch: a block quote
# between two comments. Text of any other shape between them is not the notice, and is never dropped.
NOTICE = re.compile(
    rb"\A(# [^\n]*\n\r?\n)<!-- development-notice:start -->\r?\n(?:>[^\n]*\n)+<!-- development-notice:end -->(?:\r?\n|\Z)"
)
MARKS = re.compile(rb"<!--\s*development-notice:(?:start|end)\s*-->")
# The first line that starts front matter for the pinned renderer, which may then name a template.
# A longer row of dashes is a horizontal rule.
FRONT_MATTER = re.compile(rb"---[ \t]*\r?\n")


def git(folder: Path, *command: str) -> bytes:
    """Run Git without the settings and credentials of whoever builds; HOME counts, for its .netrc."""
    env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": str(folder), "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"}
    # A redirect means that the repository was renamed or moved: it is no longer the one that was reviewed.
    run = subprocess.run(["git", "-c", "http.followRedirects=false", *command], cwd=folder, env=env, capture_output=True)  # noqa: S603, S607  no shell, checked arguments
    if run.returncode:
        raise BuildError(f"git {command[0]} failed:\n{run.stderr.decode('utf-8', 'replace')}")
    return run.stdout


def read_docs(project: dict, folder: Path, source: str) -> tuple[dict[str, bytes], list[str]]:
    """The Markdown and raster images of the pinned docs folder, and the names of the files left out."""
    commit = project["docs_commit"]
    git(folder, "init", "--quiet", "--bare")
    git(folder, "fetch", "--quiet", "--no-tags", "--depth", "1", f"{source}{project['repository']}.git", commit)
    if git(folder, "cat-file", "-t", commit).strip() != b"commit":
        raise BuildError(f"docs_commit {commit} is not a commit")
    files, left_out = {}, []
    # Not `git archive`: it follows the attributes the project has set.
    for entry in git(folder, "ls-tree", "-r", "-z", commit, "--", "docs").decode("utf-8", "backslashreplace").split("\0")[:-1]:
        about, path = entry.split("\t", 1)
        mode, _, blob = about.split(" ")
        if mode not in ("100644", "100755"):
            raise BuildError(f"{path} is not a file but a symbolic link or a submodule")
        name = path.removeprefix("docs/")
        if name in NOT_DOCS or PurePosixPath(name).suffix not in KEPT:
            left_out.append(name)
        elif not NAME.fullmatch(name):
            raise BuildError(f"{path!r}: a name may only have ASCII letters, digits, hyphens, dots and underscores")
        else:
            files[name] = git(folder, "cat-file", "blob", blob)
    check_case(files)
    check_front_matter(files)
    if "index.md" not in files:
        raise BuildError("no index.md in docs/, the page the docs start on")
    return files, left_out


def check_case(names: dict[str, bytes]) -> None:
    """Refuse names that a filesystem which ignores case would merge, as files or as the folders of pages."""
    seen: dict[str, str] = {}
    for name in names:
        for path in (name, name.removesuffix(".md"), *map(str, PurePosixPath(name).parents)):
            if (other := seen.setdefault(path.lower(), path)) != path:
                raise BuildError(f"{other} and {path} differ only in case")


def check_front_matter(files: dict[str, bytes]) -> None:
    """Refuse front matter: the renderer lets it name a template that replaces the site's on that page."""
    opening = (name for name, content in files.items() if FRONT_MATTER.match(content.removeprefix(codecs.BOM_UTF8)))
    if opened := [name for name in opening if name.endswith(".md")]:
        raise BuildError(f"{', '.join(opened)}: front matter is not allowed, as it can select the page's template")


def without_notice(files: dict[str, bytes]) -> dict[str, bytes]:
    """The files without the index's development notice; every other byte stays as it is."""
    files = {**files, "index.md": NOTICE.sub(rb"\1", files["index.md"])}
    if marked := [name for name, content in files.items() if name.endswith(".md") and MARKS.search(content)]:
        raise BuildError(f"{', '.join(marked)}: only one development notice, right under the title of index.md, can be left out")
    return files


def page_sources(files: dict[str, bytes]) -> list[str]:
    """The Markdown files that get a page of their own. A README.md beside an index.md gets none: the folder's
    page is made of the index."""
    pages = (name for name in files if name.endswith(".md"))
    shadowed = {name for name in files if PurePosixPath(name).name == "README.md" and name.removesuffix("README.md") + "index.md" in files}
    return sorted(f"docs/{name}" for name in pages if name not in shadowed)


def write(files: dict[str, bytes], folder: Path) -> Path:
    for name, content in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(content)
    return folder


def stage_project(project: dict, out: Path, base: str, site_url: str, noindex: bool, source: str) -> list[str]:
    """Render one pinned project into its two folders. Returns the names of the files left out."""
    config = configuration(project, project["docs_tag"], base, site_url, noindex)
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        (work / "git").mkdir()
        files, left_out = read_docs(project, work / "git", source)
        render_checked(project["name"], config, write(without_notice(files), work / "docs"), out / "site", out / "trusted")
    (out / SOURCES).write_text("\n".join(page_sources(files)), encoding="utf-8")
    return left_out


def clear(out: Path) -> None:
    """Delete the last staging. A folder that holds anything else is somebody's, and is refused."""
    if out.exists():
        if not out.is_dir() or (any(out.iterdir()) and not (out / MARKER).is_file()):
            raise BuildError(f"{out}: not a staging folder, so it is not replaced")
        shutil.rmtree(out)


def stage(projects: list[dict], out: Path, base: str, site_url: str, noindex: bool = False, source: str = "https://github.com/") -> dict:
    """Stage every pinned project, or none. Returns the names of the files left out, by the project's slug."""
    published, target = (ROOT / "_site").resolve(), out.resolve()
    if target.is_relative_to(published) or published.is_relative_to(target):
        raise BuildError(f"{out}: staged docs stay out of the published site")
    clear(out)
    staged = {}
    for slug, project in ((project["slug"], project) for project in projects if "docs_commit" in project):
        out.mkdir(parents=True, exist_ok=True)
        (out / MARKER).touch()
        try:
            staged[slug] = stage_project(project, out / slug, base, site_url, noindex, source)
        except BuildError as error:
            raise BuildError(f"{slug}: {error}") from error
        finally:
            if slug not in staged:
                shutil.rmtree(out, ignore_errors=True)
    return staged


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render the pinned docs into a staging folder.")
    parser.add_argument("--out", type=Path, default=ROOT / "_staging", help="staging folder (default: _staging)")
    parser.add_argument("--base", default="/", help="path the site is served under, with both slashes (default: /)")
    parser.add_argument("--site-url", default="https://finkyagents.ai", help="scheme and host of the site")
    parser.add_argument("--noindex", action="store_true", help="ask search engines not to index any page")
    args = parser.parse_args(argv)
    try:
        staged = stage(load_projects(ROOT / "projects.toml"), args.out, args.base, args.site_url, args.noindex)
    except BuildError as error:
        print(f"stage_docs: {error}", file=sys.stderr)
        return 1
    for slug, left_out in staged.items():
        print(f"stage_docs: wrote {args.out / slug}; left out: {', '.join(left_out) or 'nothing'}")
    if not staged:
        print("stage_docs: no project pins its docs, so nothing is staged")
    return 0


if __name__ == "__main__":
    sys.exit(main())
