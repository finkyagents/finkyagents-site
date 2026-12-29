# The docs theme

One theme for the documentation of every project. A project's repository supplies a `docs/` folder with
Markdown and raster images, and an `index.md` the docs start on. It holds no renderer configuration.

| File | What it holds |
|---|---|
| `zensical.toml` | The configuration of [Zensical](https://zensical.org/), the renderer. `scripts/build_docs.py` fills in the `{{ marked }}` values for one project. |
| `overrides/main.html` | The one template the site overrides. |
| `../src/assets/css/docs.css` | The colours of `tokens.css` and the site's fonts on the renderer's `--md-*` variables, the site's bar, the one row that a phone gets, where the disclosures show, and fixes to focus. |
| `../src/assets/css/menu.css` | The look of the disclosures: the menu without scripts, the list of a page's sections and the links to the site. `/styleguide/` shows them too. |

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

- It refuses docs that fail the check below.

To look at the staged docs, copy a `site` folder to `docs/<project>/` of a site built with the same `--base`.
`python scripts/check_site.py _site --staging _staging` then checks that site, its docs included.

## What docs may hold

`scripts/check_docs.py` compares the rendered docs with their trusted build, the `trusted` folder, before
they reach a site or the staging folder. Docs that fail are left out whole, and the message names the
project, the file and the line.

- **Files.** A page must be one the trusted build has. Any other file must be the trusted build's byte for
  byte, a search index with the trusted one's settings and entries of the renderer's shape, or a raster
  image, by its name and its first bytes. An `.avif` file names an AVIF brand in its file type box.
- **Elements.** Text, lists, tables, images, code, tabs and folded blocks pass, written as Markdown or as
  HTML. Every other element, such as a script, a frame, a form, a drawing or a `meta`, must be the one the
  trusted page has at that place, a script with the same text.
- **Attributes.** No event handler, no `style`, none named twice, and no address other than a relative one
  or one that starts with `http:`, `https:` or `mailto:`.
- **Opening.** A page starts as its trusted page does, up to and with the content policy, so that nothing
  moves the policy out of the head.
- **HTML in Markdown** is not switched off, so it is read strictly: attribute values are quoted and write
  `<` as `&lt;`, and a comment ends in `-->`. Browsers repair anything else in ways a check could miss.

Each page then gets a content policy as the first element of its head:

```
default-src 'self'; script-src 'self' <hashes>; style-src 'self' <hash>; img-src 'self' data:;
base-uri 'self'; form-action 'none'; object-src 'none'
```

The script hashes are those of the trusted page, never of the page itself. The style hash is `STYLE` in
`check_docs.py`: the one rule the renderer's search box inserts, with the two changes `build_docs.py` makes to it. An image on another host does not load.

## Promote the docs into the site

```sh
uv run python scripts/build.py
uv run python scripts/promote_docs.py
```

For every pinned project together, `promote_docs.py` checks the pin, stages the docs, which holds them to
the check above, puts them into a copy of the built site, rewrites that copy's `llms.txt` files for
`docs_tag` and runs `check_site.py` on it, which compares the docs with their trusted build once more. Only
then does the copy take the site's place;
after a failure the site is as it was. The deploy runs it, and
[the README](../README.md#when-a-release-or-its-repository-goes-away) says what to do when it fails there.

A pin is accepted when its release is published, immutable and not a pre-release, its tag leads to
`docs_commit`, no branch is named like the tag or `<tag>/docs`, and the commit holds `docs/index.md`. A
`docs_fallback` of a pinned project must pass its check too. A new release, a draft or a dry run changes
nothing: only an edited pin does.

Without `--staging`, `scripts/check_site.py` refuses a site that holds docs, and with it, it refuses anything
under `docs/` but the folders of projects that have a trusted build there.

## The overridden template

`main.html` extends the renderer's `base.html` and fills three of its blocks. No template is copied.

- `styles`: the tag that lets the browser draw the page in the visitor's theme, ahead of the renderer's
  stylesheets, which come through `super()`.
- `extrahead`: the `noindex` tag, which the 404 page always has, `tokens.css`, `docs.css` and `menu.css`.
- `header`: a bar with the links to the site, the project and the release the docs were taken from,
  then the renderer's own header, through `super()`, and two `details` elements: for a browser without
  scripts, a menu of the pages, built from `nav`, and the list of the page's sections, built from
  `page.toc`. A page without sections has no list. Beside the header it includes the renderer's
  `partials/top.html` once more.

Below 60em, where the renderer hides the page's contents behind a floating button, `docs.css` puts the bar
and the header in one row that stays at the top. The bar's links are a popover there, which opens and closes
without scripts; its button shows the release, and a panel too tall for the screen scrolls. A browser without popovers keeps two rows there, with the links in the bar. While the keyboard's focus is outside the bar, an open
popover cannot be seen or clicked, so it does not cover what has the focus. The section list takes the place of the floating button, and the
button back to the top is in the row, so nothing lies over the text. From 60em on, the bar shows its links,
and the section list is hidden because the renderer's own stands beside the text.

The links and the button back to the top are each in the page twice, and each width shows one of them. An open
popover would stay over the page when the screen widens, and the Tab key reaches a button where it is in the
page. The renderer's script runs every button back to the top that it finds.

It uses `nav`, `page.toc`, `page.canonical_url`, the renderer's `partials/language.html` for the list's title and
`partials/top.html` for the button,
`config.site_name` and the values under `[project.extra]` in `zensical.toml`.

## Moving to another version of the renderer

`pyproject.toml` pins Zensical, and `uv.lock` pins it and everything it needs, the templates among
them, with their hashes. To move, set the version in the `docs` dependency group and run `uv lock`.
Then:

1. Run `sh scripts/check.sh`. The tests fail when a block, a class or a variable the theme uses is gone,
   and when the search box inserts another style rule than `STYLE` names. The build refuses a search box whose
   styles no longer hold what `SEARCH_STYLES` in `build_docs.py` replaces.
2. Build the sample docs and open them at 1440×900 and 390×844, in both themes, with scripts on and
   off, and read the console: the content policy may refuse only the image on another host. Use the search, the copy button and, on the narrow screen, the menu, the section list, the links behind
   the release and the button back to the top, and go through the page with the Tab key.

## Limits of the renderer

- With scripts off there is no search and no copy button. On the wide screen the keyboard cannot fold a
  section of the menu; they all start unfolded. On the narrow screen the menu is the theme's own
  disclosure. The pages, the page's contents, the links to the site and the other links work.
- Images on another host do not show. Keep them in the `docs/` folder.
- The pages follow the visitor's system, as the site does: light unless it asks for dark, with no switch and
  nothing stored. The renderer's own dark theme is not used, so images marked `#only-light` and `#only-dark`
  both show. Images are never recoloured.
- The tints of admonitions are the renderer's own colours, not the site's. So are their icons, with a layer of
  the site's text colour over them.
- The panel of the search box is translucent, and no stylesheet of the site reaches inside the box.
  `build_docs.py` changes two of its styles in the renderer's script, for the pages and their trusted build alike:
  behind the open box lies the background colour, so the page does not show through, and the label of the tags
  is not faded twice. The changed script is named after what it holds, so that a browser does not use an earlier
  copy of it. A renderer that writes those styles otherwise is refused.
- The search box and most tints need a browser that knows `light-dark()` and relative colours.
- Pages are listed in the order of their file names.
- Mermaid diagrams are off, because the renderer loads their script from another host. For the same
  reason `font` is `false`, and `repo_url` is not set: with it, pages ask GitHub's API for figures.
- The renderer writes HTML in a project's Markdown, and the title of a page, into the page unchanged. The
  check above reads them there.
