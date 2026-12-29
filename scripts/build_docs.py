"""Render one project's docs folder with the theme in docs-theme/ and put it into a built site.

    python scripts/build_docs.py --project finkydeck --tag v1.2.3 --docs FOLDER [--site _site]
                                 [--base /name/ --site-url URL] [--noindex]

The folder holds Markdown and raster images, with an index.md. The pages go to docs/<project>/ of the
site; --base, --site-url and --noindex must be the ones the site itself was built with. Docs that add
anything that runs to what the renderer writes are refused, and the site stays as it was. This is a preview:
promote_docs.py publishes docs.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

import check_docs
from build import RELEASE_TAG, ROOT, BuildError, fill, load_projects

THEME = ROOT / "docs-theme"
# Run by the process that renders, so the versions it checks are those of the renderer it imports.
RENDERER = """
import runpy, sys
from importlib.metadata import version
for name, pin in (argument.split("==") for argument in sys.argv[1:]):
    if version(name) != pin:
        sys.exit(f"{name} {version(name)} is installed, but uv.lock pins {pin}")
sys.argv = ["zensical", "build", "--clean", "--strict"]
runpy.run_module("zensical", run_name="__main__")
"""
# The search box's styles are text inside the renderer's script, in a shadow tree that no stylesheet of the
# site reaches. Behind the open box its panel lets the page through, and over a picture its captions would be
# lost, so there the page's own colour lies behind it. The label of the tags is faded twice over.
SEARCH_STYLES = (
    (
        ".r::backdrop{background:#0000}",
        ".r::backdrop{background:#0000}.r[open]::backdrop{background:var(--md-default-bg-color)}",
    ),
    (".X{margin:4px 0 0;opacity:.5}", ".X{margin:4px 0 0}"),
)


def configuration(project: dict, tag: str, base: str, site_url: str, noindex: bool) -> str:
    """The renderer's configuration for one project."""
    if not (base.startswith("/") and base.endswith("/")):
        raise BuildError("--base must start and end with a slash")
    if not RELEASE_TAG.fullmatch(tag):
        raise BuildError(f"{tag!r} is not a release tag such as v1.2.3")
    if not project.get("repository"):
        raise BuildError(f"{project['name']} has no repository for its docs to link to")
    slug = project["slug"]
    values = {
        "site_url": f"{site_url.rstrip('/')}{base}docs/{slug}/",
        "name": project["name"],
        "overrides": str(THEME / "overrides"),
        "favicon": f"{base}assets/img/favicon.png",
        "hub_url": base,
        # The project's own page, or its card on the home page until it has one.
        "product_url": f"{base}{slug}/" if project.get("page") else f"{base}#{slug}",
        "release_tag": tag,
        "release_url": f"https://github.com/{project['repository']}/tree/{tag}",
        "noindex": noindex or base != "/",
    }
    # A JSON string or boolean is written the same way in TOML.
    fields = {name: json.dumps(value, ensure_ascii=False) for name, value in values.items()}
    return fill((THEME / "zensical.toml").read_text(encoding="utf-8"), fields)


def pinned_renderer() -> list[str]:
    """The versions uv.lock pins, the ones that were looked at: nothing else may render."""
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    pins = {package["name"]: package.get("version") for package in lock["package"]}
    names = ("zensical", "zensical-ui")
    if unpinned := [name for name in names if not pins.get(name)]:
        raise BuildError(f"uv.lock does not pin {', '.join(unpinned)}")
    return [f"{name}=={pins[name]}" for name in names]


def build_docs(
    project: dict, tag: str, docs: Path, site: Path, base: str, site_url: str, noindex: bool = False, staging: Path | None = None
) -> Path:
    """Render the docs into the site and return their folder there. A staging folder keeps their trusted build."""
    config = configuration(project, tag, base, site_url, noindex)
    # The copy would follow a link and publish a file of the machine that builds.
    if links := [str(path) for path in (docs, *docs.rglob("*")) if path.is_symlink()]:
        raise BuildError(f"symbolic link in the docs: {', '.join(links)}")
    if not (docs / "index.md").is_file():
        raise BuildError(f"{docs}: no index.md, the page the docs start on")
    with tempfile.TemporaryDirectory() as folder:
        trusted = (staging or Path(folder)) / project["slug"] / "trusted"
        return render_checked(project["name"], config, docs, site / "docs" / project["slug"], trusted)


def render_checked(name: str, config: str, docs: Path, target: Path, trusted: Path) -> Path:
    """Render the docs and their trusted build, the same pages with none of the project's text or files.
    Both reach their folders only if the docs add nothing that can run, with a content policy in each page."""
    with tempfile.TemporaryDirectory() as folder:
        stubs, rendered, own = (Path(folder) / part for part in ("stubs", "site", "trusted"))
        for page in (path for path in docs.rglob("*.md") if path.is_file()):
            stub = stubs / page.relative_to(docs)
            stub.parent.mkdir(parents=True, exist_ok=True)
            stub.write_text("# Page\n", encoding="utf-8")
        render(name, config, stubs, own)
        render(name, config, docs, rendered)
        # The renderer's sitemap lists its pages whether or not they may be indexed. The site's own lists the docs.
        for folder in (own, rendered):
            (folder / "sitemap.xml").unlink(missing_ok=True)
        check_docs.write_policies(rendered, own)
        if problems := check_docs.check(rendered, own):
            raise BuildError("\n  ".join([f"the docs of {name} hold what the renderer does not write:", *problems]))
        replace(own, trusted)
        return replace(rendered, target)


def replace(source: Path, target: Path) -> Path:
    """Make the target a copy of the source folder and return it."""
    shutil.rmtree(target, ignore_errors=True)
    return shutil.copytree(source, target)


def mend_search(site: Path) -> None:
    """Change the search box's styles in a rendered site. A renderer that writes them otherwise is refused.

    The changed script is named after what it holds. Under its earlier name a browser could still have the
    unchanged one, whose styles the pages' policy refuses."""
    bundles = list(site.glob("assets/javascripts/bundle.*.js"))
    for bundle in bundles:
        script = bundle.read_bytes()
        for old, new in SEARCH_STYLES:
            if script.count(old.encode()) != 1:
                raise BuildError(f"{bundle.name}: the search box is not styled as expected, at {old}")
            script = script.replace(old.encode(), new.encode())
        renamed = bundle.with_name(f"bundle.{hashlib.sha256(script).hexdigest()[:8]}.min.js")
        bundle.unlink()
        renamed.write_bytes(script)
        rename_script(site, bundle.name, renamed.name)
    if not bundles:
        raise BuildError("the renderer wrote no script for the search box")


def rename_script(site: Path, old: str, new: str) -> None:
    """Make the pages that load the script by its old name load it by the new one."""
    loading = 0
    for path in (path for path in site.rglob("*.html") if path.is_file()):
        page = path.read_bytes().decode("utf-8")
        if (changed := renamed_page(page, old, new)) != page:
            path.write_bytes(changed.encode("utf-8"))
            loading += 1
    if not loading:
        raise BuildError(f"{old}: no page loads the script of the search box")


def renamed_page(page: str, old: str, new: str) -> str:
    """The page with the new name in the tag that loads the site's own script.

    The page is read tag by tag, so what a guide shows in a comment or in its text stays as its author wrote
    it. An address with a scheme or a host is not the site's."""
    local = re.compile(r"(?![A-Za-z][A-Za-z0-9+.-]*:|//)(?:.*/)?assets/javascripts/" + re.escape(old))
    # The last tag first, so that the positions of those before it stay true.
    for start, element in reversed(check_docs.read(page)[0]):
        names = [name for name, _ in element.attributes]
        if element.name == "script" and names == ["src"] and local.fullmatch(element.attributes[0][1]):
            at = page.index(old, start)
            page = page[:at] + new + page[at + len(old) :]
    return page


def render(name: str, config: str, docs: Path, target: Path) -> Path:
    """Render a folder of docs into the target and return it."""
    pins = pinned_renderer()
    # A failed strict build leaves half a site behind, so only a finished one is copied out.
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        shutil.copytree(docs, work / "docs")
        (work / "zensical.toml").write_text(config, encoding="utf-8")
        command = [sys.executable, "-I", "-c", RENDERER, *pins]
        run = subprocess.run(command, cwd=work, capture_output=True, text=True, encoding="utf-8")  # noqa: S603  a fixed command
        if run.returncode:
            raise BuildError(f"the docs of {name} do not build:\n{run.stdout}{run.stderr}")
        mend_search(work / "site")
        return replace(work / "site", target)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render a project's docs into a built site.")
    parser.add_argument("--project", required=True, help="slug of the project in projects.toml")
    parser.add_argument("--tag", required=True, help="the release the docs were taken from")
    parser.add_argument("--docs", type=Path, required=True, help="folder with the project's Markdown and images")
    parser.add_argument("--site", type=Path, default=ROOT / "_site", help="the built site (default: _site)")
    parser.add_argument("--base", default="/", help="path the site is served under, with both slashes (default: /)")
    parser.add_argument("--site-url", default="https://finkyagents.ai", help="scheme and host of the site")
    parser.add_argument("--noindex", action="store_true", help="ask search engines not to index any page")
    args = parser.parse_args(argv)
    try:
        projects = {project["slug"]: project for project in load_projects(ROOT / "projects.toml")}
        if args.project not in projects:
            raise BuildError(f"projects.toml has no project {args.project!r}")
        project = projects[args.project]
        target = build_docs(project, args.tag, args.docs, args.site, args.base, args.site_url, args.noindex)
    except BuildError as error:
        print(f"build_docs: {error}", file=sys.stderr)
        return 1
    print(f"build_docs: wrote {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
