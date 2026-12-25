# finkyagents-site

The source of [finkyagents.ai](https://finkyagents.ai), the home of the Finky open-source projects.

Plain HTML, CSS and one small JavaScript file. A standard-library Python script joins the shared
header and footer into each page; there is no framework and no package to install for the site itself.
Project docs have a theme of their own, rendered by Zensical; see [docs-theme](docs-theme/README.md).
They are not part of the published site yet.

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
| `projects.toml` | The projects and their status. The cards on the home page and `/llms.txt` are built from it. |
| `scripts/build.py` | The build. Output goes to `_site/`, which is not committed. |
| `scripts/llms.py` | Writes `/llms.txt`, an index of the site and the released guides for agents. The build calls it. |
| `docs-theme/` | The theme and the renderer's configuration for project docs. |
| `scripts/build_docs.py` | Renders one project's docs into a built site. The deploy does not use it yet. |
| `scripts/check.sh` | The gate: lint, type check, tests, and a check of the built pages and their links. |

## Moving a project to a new release

A project with a `release_tag` in `projects.toml` and no page of its own has a card that links to
its repository as it was at that release: `https://github.com/<repository>/tree/<release_tag>`.
The link does not follow new releases by itself. After a project publishes a release:

1. Read the tag of its latest release, which is never a draft or a pre-release:

   ```sh
   gh release view --repo finkyagents/finkydeck-vscode --json tagName,isDraft,isPrerelease
   ```

   `https://github.com/finkyagents/finkydeck-vscode/releases/latest` redirects to the same tag.
2. Set `release_tag` to it in `projects.toml`. The build refuses anything but a plain version tag
   such as `v1.2.3`, so a branch name or a pre-release tag cannot be linked.
3. Bring the project's `guides` in line with that release: `/llms.txt` links to each of them at
   `release_tag`. Add the guides that are new in it, take out those that are gone, and keep the
   titles the files have there. A guide that is only on the default branch waits for its release.
4. Run `sh scripts/check.sh`, then open the card's link in a private window to see that it
   answers without signing in.
5. Ask for each guide without signing in. Every line must start with `200`:

   ```sh
   python3 scripts/build.py
   grep -o 'https://[^)#]*' _site/llms.txt | sort -u | while read -r url; do
     curl -sS -o /dev/null -w '%{http_code} %{url}\n' "$url"
   done
   ```

Once the project has a page and `page = true`, the card links to that page; `/llms.txt` still links to
the guides at `release_tag`.

## Checks

```sh
sh scripts/check.sh
```

It needs [uv](https://docs.astral.sh/uv/), which installs the pinned `ruff`, `ty` and `zensical`.

## Licence

The code in this repository is licensed under Apache-2.0; see [LICENSE](LICENSE). The text of the
pages and the FinkyAgents name and logos are not covered by that licence and remain the property of
their owner; see [NOTICE](NOTICE). The fonts in `src/assets/fonts/` are under the SIL Open Font
License, and each licence file is next to its font.

See [AGENTS.md](AGENTS.md) for how changes are made and [SECURITY.md](SECURITY.md) for reporting a
vulnerability.
