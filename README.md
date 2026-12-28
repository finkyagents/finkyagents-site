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
| `scripts/build_docs.py` | Renders one project's docs into a built site. A preview tool: the deploy does not use it. |
| `scripts/check_docs.py` | Compares rendered docs with what the renderer writes on its own, and writes their content policy. The scripts that render docs and `check_site.py` call it. |
| `scripts/stage_docs.py` | Renders the docs of each pinned project from its release's commit into `_staging/`, outside the site. |
| `scripts/check_release.py` | Checks each docs pin and `docs_fallback` against the project's release, signed out. CI runs it. |
| `scripts/promote_docs.py` | Puts the docs of the pinned projects into the built site once all of them are verified. CI and the deploy run it; with no pin it does nothing. |
| `scripts/check.sh` | The gate: lint, type check, tests, and a check of the built pages and their links. |

## Moving a project to a new release

A project with a `release_tag` in `projects.toml` and no page of its own has a card that links to
its repository as it was at that release: `https://github.com/<repository>/tree/<release_tag>`.
The project's own page takes its version, install command and links from the same tag, and its docs link
from `docs_fallback`. Nothing follows new releases by itself. After a project publishes a release:

1. Read the tag of its latest release, which is never a draft or a pre-release:

   ```sh
   gh release view --repo finkyagents/finkydeck-vscode --json tagName,isDraft,isPrerelease
   ```

   `https://github.com/finkyagents/finkydeck-vscode/releases/latest` redirects to the same tag.
2. Set `release_tag` to it in `projects.toml`. The build refuses anything but a plain version tag
   such as `v1.2.3`, so a branch name or a pre-release tag cannot be linked.
3. Set `docs_fallback` to the release's docs folder, `https://github.com/<repository>/tree/<release_tag>/docs`.
   The build refuses any other address. If the release has no such folder, remove the key; the page then
   has no docs link.
4. Bring the project's `guides` in line with that release: `/llms.txt` links to each of them at
   `release_tag`, or at `docs_tag` while the project has a docs pin. Add the guides that are new in it, take out those that are gone, and keep the
   titles the files have there. A guide that is only on the default branch waits for its release.
5. Read the project's page against the release: its requirements, steps, limits and quoted names, and its
   pictures in `src/assets/img/<slug>/` against the release's `docs/images/`. A picture drawn for the page,
   such as FinkyDeck's task page, is drawn again where the release has changed what it shows.
6. Run `sh scripts/check.sh` and `uv run --locked python scripts/check_release.py`, then open the card's link and the page's links in a private window to see
   that they answer without signing in.
7. Ask for each guide without signing in. Every line must start with `200`:

   ```sh
   python3 scripts/build.py
   { grep -o 'https://[^)#]*' _site/llms.txt; python3 scripts/llms.py; } | sort -u | while read -r url; do
     curl -sS -o /dev/null -w '%{http_code} %{url}\n' "$url"
   done
   ```

   The build links the guides at `release_tag`. While a project has a docs pin, `scripts/llms.py` adds its
   guides outside `docs/` at `docs_tag`, which the promoted indexes link.

Once the text of the project's page is approved and `page = true`, the card links to that page;
`/llms.txt` still lists the guides. Until then the page is a draft that no other page links to. A page
asks not to be indexed for as long as it holds the `noindex` line; taking that out is an approval of its own,
as [Search engines and shared links](#search-engines-and-shared-links) describes.

A project's `logo` is one image for the card and the page. It is added only once a release holds it.

## Search engines and shared links

**Search engines are asked not to index any page.** The owner has not approved indexing yet, so the deploy
builds with `--noindex`: every page holds the `noindex` line and `sitemap.xml` is empty. `robots.txt` still
lets crawlers in, because one that cannot read a page cannot see that line.

There are two approvals, and each is the owner's:

| Approved | Change |
|---|---|
| Indexing the site | Take `--noindex` out of both `build.py` and `promote_docs.py` in `deploy.yml` and `ci.yml`, and out of the test in `tests/test_release.py` that names the deploy's steps. The home page is then indexed, and so are the docs of every pinned project. |
| Indexing the FinkyDeck page | Take the `noindex` line out of `src/pages/finkydeck/index.html`, and bring the tests that expect it in line. It has no effect while the deploy uses `--noindex`. |

The 404 pages, the style guide and drafts stay out in every build. The sitemap is written from the pages
that are in the built site without a `noindex` line, so docs are listed only once they are promoted.

After a deploy that changes this, look at the live site signed out. First set `expected` to the addresses
the approvals call for, separated by spaces: the home page; `https://finkyagents.ai/finkydeck/` once that
page is approved; and `https://finkyagents.ai/docs/<project>/` for each project with a docs pin. While the
deploy uses `--noindex`, set it to `''`. The sitemap may list nothing else, except the guides under a docs
address in `expected`.

```sh
sh -eu <<'EOF'
expected='https://finkyagents.ai/'
fail() { echo "$1" >&2; exit 1; }
sitemap=$(curl -fsS https://finkyagents.ai/sitemap.xml) || fail 'no sitemap'
printf '%s\n' "$sitemap" | grep -q '</urlset>' || fail 'the answer is not a sitemap'
listed=$(printf '%s\n' "$sitemap" | sed -n 's|.*<loc>\(.*\)</loc>.*|\1|p')
for url in $expected; do
  printf '%s\n' "$listed" | grep -qxF "$url" || fail "not in the sitemap: $url"
done
for url in $listed; do
  approved=''
  for page in $expected; do
    case $page in
      */docs/*) case $url in "$page"*) approved=1 ;; esac ;;
      "$url") approved=1 ;;
    esac
  done
  [ -n "$approved" ] || fail "in the sitemap but not expected: $url"
  curl -fsS -o /dev/null -w '%{http_code} %{url}\n' "$url" || fail "does not answer: $url"
  curl -fsS "$url" | grep -E 'noindex|rel="canonical"|name="description"|property="og:' || fail "no metadata: $url"
done
echo 'sitemap checked'
EOF
```

It must end with `sitemap checked`. Every address must answer `200`, name itself as canonical and hold no
`noindex`. An address in `og:image` must answer `200` too.

A shared link shows a page's `og:` tags, whether or not the page is indexed. The description repeats the
sentence under the page's heading, so change both together. The image is a PNG of 1200×630 in
`src/assets/img/`, because the services that show links do not draw SVG.

## When a release or its repository goes away

The docs of a pinned project are built again at every deploy, from the release's commit on GitHub. The
site keeps no copy of them. So when a project has a docs pin and its release, tag, commit or repository is
gone, private, renamed or changed, its `docs_fallback` does not answer, or GitHub does not answer:

- **What is deployed stays up**, docs included. A deploy replaces the site only after its build has passed.
- **Every later deploy fails**, also one that only changes another page. `promote_docs` names the project
  and what is wrong.

If GitHub was only away, or answered 403 or 429 because of its hourly limit, run the failed deploy again.
If only the `docs_fallback` is refused and the pin's release is still there, set `release_tag` and
`docs_fallback` to a release that is there, or remove `docs_fallback`, and keep the pin. When you set
`release_tag`, follow the steps in [Moving a project to a new release](#moving-a-project-to-a-new-release):
the guide list goes with that tag, so it is reconciled and checked too. While the pin is there, the
deployed `/llms.txt` still links the guides at `docs_tag`. Otherwise, in one pull request:

1. Remove `docs_tag` and `docs_commit` from the project in `projects.toml`. Leave `docs_fallback`: the
   project's page links to it.
2. Run `uv run --locked python scripts/check_release.py`. If it refuses the `docs_fallback` too, set
   `release_tag` and `docs_fallback` to a release that is still there, or remove `docs_fallback`; the page
   then has no docs link. When you set `release_tag`, follow the steps in
   [Moving a project to a new release](#moving-a-project-to-a-new-release), which bring the guide links in
   line with that release and check them.
3. Merge. The site is deployed again without that project's docs.

To take back a docs version that was a mistake, revert the pull request that pinned it. The deploy then
builds the docs of the release before it, which must still be there.

A project without a pin cannot stop a deploy: the deploy asks nothing about its `docs_fallback`. CI does,
so an address that stops answering fails the next pull request until the key is corrected or removed.

## Checks

```sh
sh scripts/check.sh
uv run --locked python scripts/check_release.py
```

The second one asks GitHub, so it is not part of the first; CI runs both.

They need [uv](https://docs.astral.sh/uv/), which installs the pinned `ruff`, `ty` and `zensical`.

## Licence

The code in this repository is licensed under Apache-2.0; see [LICENSE](LICENSE). The text of the
pages and the FinkyAgents name and logos are not covered by that licence and remain the property of
their owner; see [NOTICE](NOTICE). The fonts in `src/assets/fonts/` are under the SIL Open Font
License, and each licence file is next to its font.

See [AGENTS.md](AGENTS.md) for how changes are made and [SECURITY.md](SECURITY.md) for reporting a
vulnerability.
