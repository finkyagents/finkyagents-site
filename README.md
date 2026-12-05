# finkyagents-site

The source of [finkyagents.ai](https://finkyagents.ai), the home of the Finky open-source projects.

Plain HTML, CSS and one small JavaScript file. A standard-library Python script joins the shared
header and footer into each page; there is no framework and no package to install for the site itself.

## Build and preview

```sh
python3 scripts/build.py
python3 -m http.server --directory _site
```

The build needs Python 3.11 or newer. The preview is then at http://localhost:8000/.

## Layout

| Path | What it holds |
|---|---|
| `src/pages/` | One HTML file per page. `name/index.html` is served at `/name/`. |
| `src/partials/` | Pieces shared by the pages. `<!-- include: header -->` in a page is replaced by `header.html`. |
| `src/assets/` | Stylesheets, the script, fonts and images, copied as they are. |
| `projects.toml` | The projects and their status. The cards on the home page are built from it. |
| `scripts/build.py` | The build. Output goes to `_site/`, which is not committed. |
| `scripts/check.sh` | The gate: lint, type check, tests, and a check of the built pages and their links. |

## Checks

```sh
sh scripts/check.sh
```

It needs [uv](https://docs.astral.sh/uv/), which installs the pinned `ruff` and `ty`.

## Licence

The code in this repository is licensed under Apache-2.0; see [LICENSE](LICENSE). The text of the
pages and the FinkyAgents name and logos are not covered by that licence and remain the property of
their owner; see [NOTICE](NOTICE). The fonts in `src/assets/fonts/` are under the SIL Open Font
License, and each licence file is next to its font.

See [AGENTS.md](AGENTS.md) for how changes are made and [SECURITY.md](SECURITY.md) for reporting a
vulnerability.
