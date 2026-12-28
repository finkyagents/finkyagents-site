"""Put the docs of each pinned project into a built site, at docs/<project>/, once all of them are verified.

    python scripts/promote_docs.py [--site _site] [--base /name/ --site-url URL] [--noindex]

Give it the --base, --site-url and --noindex the site was built with. The steps, for every pin together:

    1. check_release.py's checks of the pinned project: a published, immutable release whose tag is on the
       commit, and its docs_fallback if it has one
    2. stage_docs.py renders that commit into a folder of its own
    3. the docs are put into a copy of the site, where each page's inline scripts must be the ones the
       renderer wrote into the same page without the project's text, and its content policy is narrowed
       to those scripts; llms.py rewrites the indexes for the release of the docs, and check_site.py
       checks that copy as a whole
    4. the copy takes the site's place

A failure at any step leaves the site as it was. With no pin the site is left alone and nothing is asked
of any other host.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import shutil
import sys
import tempfile
from pathlib import Path

import check_site
import llms
from build import ROOT, BuildError, load_projects
from check_release import GITHUB, Source, check
from stage_docs import stage

# How the policy of a page from docs-theme/overrides/main.html starts. It comes before anything of the project's.
POLICY = '<meta http-equiv="Content-Security-Policy" content="default-src \'self\'; script-src \'self\''


def narrow_policy(page: Path, scripts: list[str], name: str) -> None:
    """Let the page run these inline scripts only, so that a browser blocks any other."""
    hashes = dict.fromkeys(f" 'sha256-{base64.b64encode(hashlib.sha256(text.encode()).digest()).decode()}'" for text in scripts)
    text = page.read_text(encoding="utf-8")
    if f"{POLICY} 'unsafe-inline';" not in text:
        raise BuildError(f"{name}: not the theme's content policy, so its scripts cannot be named in it")
    page.write_text(text.replace(f"{POLICY} 'unsafe-inline';", f"{POLICY}{''.join(hashes)};", 1), encoding="utf-8")


def verify_scripts(docs: Path, trusted: Path, name: str) -> set[Path]:
    """The pages of the docs with inline scripts, once each is known to be the renderer's own."""
    verified = set()
    for page in sorted(docs.rglob("*.html")):
        relative = page.relative_to(docs)
        if not (scripts := check_site.parse(page).scripts):
            continue
        where = f"{name}/{relative.as_posix()}"
        if not (trusted / relative).is_file() or scripts != check_site.parse(trusted / relative).scripts:
            raise BuildError(f"{where}: its inline scripts are not the renderer's own")
        narrow_policy(page, [text for _, text in scripts], where)
        verified.add(page)
    return verified


def candidate(site: Path, staging: Path, slugs: list[str], copy: Path) -> Path:
    """A copy of the site with the staged docs in it. Its indexes are still the ones of the site."""
    shutil.copytree(site, copy)
    for slug in slugs:
        if not (staging / slug / "site" / "index.html").is_file():
            raise BuildError(f"{slug}: the rendered docs have no index.html")
        shutil.rmtree(copy / "docs" / slug, ignore_errors=True)
        shutil.copytree(staging / slug / "site", copy / "docs" / slug)
    return copy


def swap(site: Path, new: Path, old: Path) -> None:
    """Put the new site in place, or the old one back. All three are on one filesystem."""
    site.rename(old)
    try:
        new.rename(site)
    except OSError:
        old.rename(site)
        raise


def promote(projects: list[dict], site: Path, base: str, site_url: str, noindex: bool = False, source: Source = GITHUB) -> list[str]:
    """Promote the docs of every pinned project, or none. Returns the slugs of the projects."""
    pinned = [project for project in projects if "docs_commit" in project]
    if not pinned:
        return []
    if not (site / "index.html").is_file():
        raise BuildError(f"{site}: no built site to put the docs into")
    if problems := check(pinned, source):
        raise BuildError("\n".join(problems))
    slugs = [project["slug"] for project in pinned]
    # The copy is made beside the site, so that the last step only renames folders. The docs are staged
    # elsewhere: a preview is inside the published folder, where nothing is staged.
    with tempfile.TemporaryDirectory() as staging, tempfile.TemporaryDirectory(dir=site.parent, prefix=f"{site.name}.") as folder:
        work = Path(folder)
        stage(pinned, Path(staging), base, site_url, noindex, source.git)
        new = candidate(site, Path(staging), slugs, work / "site")
        verified = set()
        for slug in slugs:
            verified |= verify_scripts(new / "docs" / slug, Path(staging) / slug / "trusted", f"docs/{slug}")
        llms.write(new, projects, base, {project["slug"]: project["docs_tag"] for project in pinned})
        if problems := check_site.check(new, base, frozenset(verified)):
            raise BuildError("the site does not pass its check with the docs in it:\n" + "\n".join(problems))
        swap(site, new, work / "old")
    return slugs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Put the verified docs of the pinned projects into a built site.")
    parser.add_argument("--site", type=Path, default=ROOT / "_site", help="the built site (default: _site)")
    parser.add_argument("--base", default="/", help="path the site is served under, with both slashes (default: /)")
    parser.add_argument("--site-url", default="https://finkyagents.ai", help="scheme and host of the site")
    parser.add_argument("--noindex", action="store_true", help="ask search engines not to index any page")
    args = parser.parse_args(argv)
    try:
        slugs = promote(load_projects(ROOT / "projects.toml"), args.site, args.base, args.site_url, args.noindex)
    except BuildError as error:
        print(f"promote_docs: {error}", file=sys.stderr)
        return 1
    print(f"promote_docs: promoted {', '.join(slugs)}" if slugs else "promote_docs: no project pins its docs, so the site is unchanged")
    return 0


if __name__ == "__main__":
    sys.exit(main())
