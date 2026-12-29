"""Put the docs of each pinned project into a built site, at docs/<project>/, once all of them are verified.

    python scripts/promote_docs.py [--site _site] [--base /name/ --site-url URL] [--noindex] [--unavailable FILE]

Give it the --base, --site-url, --noindex and --unavailable the site was built with. The steps, for every pin together:

    1. check_release.py's checks of the pinned project: a published, immutable release whose tag is on the
       commit, and its docs_fallback if it has one
    2. stage_docs.py renders that commit into a folder of its own, beside a trusted build without the
       project's text, and refuses docs that add anything that runs to it; each page gets a content policy
       that names the scripts of its trusted page
    3. the docs are put into a copy of the site; build.py writes the site's own pages, sitemap and indexes
       again, now with links to these docs, and check_site.py checks that copy as a whole, its docs against
       their trusted build
    4. the copy takes the site's place

A failure at any step leaves the site as it was. With no pin the site is left alone and nothing is asked
of any other host.
"""

from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
from pathlib import Path

import check_site
from build import ROOT, BuildError, load_projects, write_pages
from check_release import GITHUB, Source, check
from stage_docs import SOURCES, stage


def candidate(site: Path, staging: Path, slugs: list[str], copy: Path) -> Path:
    """A copy of the site with the staged docs in it. Its pages are still the ones of the site."""
    shutil.copytree(site, copy)
    for slug in slugs:
        if not (staging / slug / "site" / "index.html").is_file():
            raise BuildError(f"{slug}: the rendered docs have no index.html")
        shutil.rmtree(copy / "docs" / slug, ignore_errors=True)
        # The site has one sitemap. The renderer's own also lists pages that ask not to be indexed.
        for part in ("site", "trusted"):
            (staging / slug / part / "sitemap.xml").unlink(missing_ok=True)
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


def promote(
    projects: list[dict], site: Path, base: str, site_url: str, noindex: bool = False, source: Source = GITHUB, src: Path = ROOT / "src"
) -> list[str]:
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
        pins = {project["slug"]: project["docs_tag"] for project in pinned}
        sources = {slug: (Path(staging) / slug / SOURCES).read_text(encoding="utf-8").splitlines() for slug in slugs}
        write_pages(src, projects, new, base, site_url, noindex, pins, sources)
        for slug in slugs:
            # The index is the site's own too, so the comparison of the docs expects this very file.
            shutil.copyfile(new / "docs" / slug / "llms.txt", Path(staging) / slug / "trusted" / "llms.txt")
        if problems := check_site.check(new, base, Path(staging)):
            raise BuildError("the site does not pass its check with the docs in it:\n" + "\n".join(problems))
        swap(site, new, work / "old")
    return slugs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Put the verified docs of the pinned projects into a built site.")
    parser.add_argument("--site", type=Path, default=ROOT / "_site", help="the built site (default: _site)")
    parser.add_argument("--base", default="/", help="path the site is served under, with both slashes (default: /)")
    parser.add_argument("--site-url", default="https://finkyagents.ai", help="scheme and host of the site")
    parser.add_argument("--noindex", action="store_true", help="ask search engines not to index any page")
    parser.add_argument("--unavailable", type=Path, help="guides to leave off the docs index, as check_release.py writes them")
    args = parser.parse_args(argv)
    try:
        slugs = promote(load_projects(ROOT / "projects.toml", args.unavailable), args.site, args.base, args.site_url, args.noindex)
    except BuildError as error:
        print(f"promote_docs: {error}", file=sys.stderr)
        return 1
    print(f"promote_docs: promoted {', '.join(slugs)}" if slugs else "promote_docs: no project pins its docs, so the site is unchanged")
    return 0


if __name__ == "__main__":
    sys.exit(main())
