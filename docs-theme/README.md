# The docs theme

One theme for the documentation of every project. A project's repository supplies a `docs/` folder with
Markdown and raster images, and an `index.md` the docs start on. It holds no renderer configuration.

| File | What it holds |
|---|---|
| `zensical.toml` | The configuration of [Zensical](https://zensical.org/), the renderer. `scripts/build_docs.py` fills in the `{{ marked }}` values for one project. |
| `overrides/main.html` | The one template the site overrides. |
| `../src/assets/css/docs.css` | The colours of `tokens.css` and the site's fonts on the renderer's `--md-*` variables, the site's bar, where the menu without scripts shows, and a fix to focus. |
| `../src/assets/css/menu.css` | The look of that menu, which `/styleguide/` shows too. |

## Try it

`uv sync --locked` installs the renderer with the other tools.

```sh
uv sync --locked
uv run python scripts/build.py
uv run python scripts/build_docs.py --project finkydeck --tag v1.2.3 --docs tests/docs-fixture
python3 -m http.server --directory _site
```

The sample docs are then at http://localhost:8000/docs/finkydeck/.

For a site under a path, build into a folder of that name, give both scripts the same `--base` and
`--site-url`, and serve the folder above it:

```sh
uv run python scripts/build.py --out _site/preview --base /preview/ --site-url http://localhost:8000
uv run python scripts/build_docs.py --project finkydeck --tag v1.2.3 --docs tests/docs-fixture \
  --site _site/preview --base /preview/ --site-url http://localhost:8000
python3 -m http.server --directory _site
```

The sample docs are then at http://localhost:8000/preview/docs/finkydeck/.

## Stage the docs of a release

A project is pinned by two keys in `projects.toml`: `docs_tag`, the release, and `docs_commit`, the full ID
of its commit. The tag is what readers see and the commit is what is read; `scripts/check_release.py`
compares the two.

```sh
uv run python scripts/stage_docs.py
```

It fetches that commit from GitHub without credentials, keeps no copy of it, and writes two folders for each
pinned project: `_staging/<project>/site`, the docs, and `_staging/<project>/trusted`, the same pages with
none of the project's text or files. With no pin it writes nothing, and a failure leaves no `_staging/`.
It replaces only an empty folder or one an earlier run made, which holds a `.staged-docs` file.
The renderer that runs must be the version `uv.lock` pins.

- It takes Markdown and raster images (`.png`, `.jpg`, `.jpeg`, `.gif`, `.webp`, `.avif`, in lower case) from
  `docs/`, and prints the names of the files it leaves out. The repository's social preview is left out too.
- It refuses front matter, a page whose first line is `---`: there a page can name a template in place of
  the site's. A page that opens with a horizontal rule writes it another way, such as `----`.
- It refuses a symbolic link, a submodule, a docs folder without an `index.md`, and names that differ only
  in case.
- It leaves out the notice that `docs/index.md` may hold for readers of the project's main branch: a block
  quote right under the title, between `<!-- development-notice:start -->` and
  `<!-- development-notice:end -->`, each on a line of its own. It refuses the comments anywhere else.

To look at the staged docs, copy a `site` folder to `docs/<project>/` of a site built with the same `--base`.

## Promote the docs into the site

```sh
uv run python scripts/build.py
uv run python scripts/promote_docs.py
```

For every pinned project together, `promote_docs.py` checks the pin, stages the docs, puts them into a copy
of the built site, checks the inline scripts of its pages, rewrites that copy's `llms.txt` files for
`docs_tag` and runs `check_site.py` on it. Only then does the copy take the site's place;
after a failure the site is as it was. The deploy runs it, and
[the README](../README.md#when-a-release-or-its-repository-goes-away) says what to do when it fails there.

A pin is accepted when its release is published, immutable and not a pre-release, its tag leads to
`docs_commit`, no branch is named like the tag or `<tag>/docs`, and the commit holds `docs/index.md`. A
`docs_fallback` of a pinned project must pass its check too. A new release, a draft or a dry run changes
nothing: only an edited pin does.

## The renderer's inline scripts

The renderer writes inline scripts into each page, which the rest of the site does not allow. Promotion
accepts them on a docs page only when they are, attribute for attribute and byte for byte, the ones in the
same page of `trusted`, rendered with none of the project's text. A script a project writes in its Markdown
is therefore refused. In the published page, the content policy names each accepted script by its SHA-256
hash in place of `'unsafe-inline'`, so a browser runs no other. No project is pinned yet, so no docs are
published.

## The overridden template

`main.html` extends the renderer's `base.html` and fills three of its blocks. No template is copied.

- `site_meta`: a content policy, then what the renderer puts there.
- `extrahead`: the `noindex` tag, `tokens.css`, `docs.css` and `menu.css`.
- `header`: a bar with the links to the site, the project and the release the docs were taken from,
  then the renderer's own header, through `super()`, and, for a browser without scripts, a menu of
  the pages: a `details` element built from `nav`.

The policy lets a page load from its own host only, so an image or a script that a project's Markdown
names on another host does not load. It allows the scripts and styles the renderer writes into the page,
and so also those a project writes there, until promotion narrows the scripts to the renderer's own.

It uses `nav`, `config.site_name` and the values under `[project.extra]` in `zensical.toml`.

## Moving to another version of the renderer

`pyproject.toml` pins Zensical, and `uv.lock` pins it and everything it needs, the templates among
them, with their hashes. To move, set the version in the `docs` dependency group and run `uv lock`.
Then:

1. Run `sh scripts/check.sh`. The tests fail when a block, a class or a variable the theme uses is gone.
2. Build the sample docs and open them at 1440×900 and 390×844, in both themes, with scripts on and
   off. Use the search, the copy button and, on the narrow screen, the menu, and go through the page
   with the Tab key.

## Limits of the renderer

- With scripts off there is no search and no copy button. On the wide screen the keyboard cannot fold a
  section of the menu; they all start unfolded. On the narrow screen the menu is the theme's own
  disclosure. The pages, the page's contents and the links work.
- Images on another host do not show. Keep them in the `docs/` folder.
- The pages are light only, whatever the visitor's system asks for, and have no switch. Images marked
  `#only-light` and `#only-dark` both show.
- The tints and the icons of admonitions are the renderer's own colours, not the site's.
- The search box and most tints need a browser that knows `light-dark()` and relative colours.
- Pages are listed in the order of their file names.
- Mermaid diagrams are off, because the renderer loads their script from another host. For the same
  reason `font` is `false`, and `repo_url` is not set: with it, pages ask GitHub's API for figures.
- HTML in a project's Markdown reaches the page unchanged. Promotion refuses inline scripts, styles and
  event handlers there.
