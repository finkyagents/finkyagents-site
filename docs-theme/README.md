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

The renderer is installed apart from the other tools. A `uv sync` without `--inexact` removes it again.

```sh
uv sync --locked --inexact
uv pip install --require-hashes --python .venv -r docs-theme/requirements.txt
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

## Docs are not published yet

The deploy does not call `build_docs.py`. The renderer writes inline scripts into each page, and
`scripts/check_site.py` refuses them, so a site with docs in it does not pass the gate. Docs can be
published once a check of those scripts and a content policy that names them exist.

## The overridden template

`main.html` extends the renderer's `base.html` and fills three of its blocks. No template is copied.

- `site_meta`: a content policy, then what the renderer puts there.
- `extrahead`: the `noindex` tag, `tokens.css`, `docs.css` and `menu.css`.
- `header`: a bar with the links to the site, the project and the release the docs were taken from,
  then the renderer's own header, through `super()`, and, for a browser without scripts, a menu of
  the pages: a `details` element built from `nav`.

The policy lets a page load from its own host only, so an image or a script that a project's Markdown
names on another host does not load. It allows the scripts and styles the renderer writes into the page,
and so also those a project writes there.

It uses `nav`, `config.site_name` and the values under `[project.extra]` in `zensical.toml`.

## Moving to another version of the renderer

`requirements.txt` pins Zensical and everything it needs, the templates among them, with their hashes. To move:

```sh
echo 'zensical==<version>' | uv pip compile - --universal --generate-hashes --python-version 3.11 \
  --no-header --no-annotate -o docs-theme/requirements.txt
```

The command drops the comment at the top of the file; put it back. Then:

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
- HTML and scripts written in a project's Markdown reach the page unchanged.
