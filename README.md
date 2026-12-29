# finkyagents-site

The source of [finkyagents.ai](https://finkyagents.ai), the home of the Finky open-source projects.

Plain HTML, CSS and one small JavaScript file. A standard-library Python script joins the shared
header and footer into each page; there is no framework and no package to install for the site itself.
Project docs have a theme of their own, rendered by Zensical; see [docs-theme](docs-theme/README.md).
They join the published site once a project pins a release for them; see
[Where the docs links lead](#where-the-docs-links-lead).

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
| `projects.toml` | The projects and their status. The cards on the home page, the project it opens with and `/llms.txt` are built from it. |
| `scripts/build.py` | The build. Output goes to `_site/`, which is not committed. |
| `scripts/llms.py` | Writes `/llms.txt`, an index of the site and the released guides for agents. The build calls it. |
| `docs-theme/` | The theme and the renderer's configuration for project docs. |
| `scripts/build_docs.py` | Renders one project's docs into a built site. A preview tool: the deploy does not use it. |
| `scripts/check_docs.py` | Compares rendered docs with what the renderer writes on its own, and writes their content policy. The scripts that render docs and `check_site.py` call it. |
| `scripts/stage_docs.py` | Renders the docs of each pinned project from its release's commit into `_staging/`, outside the site. |
| `scripts/check_release.py` | Checks each docs pin, `docs_fallback` and guide that a page or the docs index names against the project's release, signed out. CI runs it, and the deploy checks the guides. |
| `scripts/track_releases.py` | Compares the projects with their public releases, and proposes a newer one in a pull request. See [Release updates](#release-updates). |
| `scripts/promote_docs.py` | Puts the docs of the pinned projects into the built site once all of them are verified. CI and the deploy run it; with no pin it does nothing. |
| `scripts/check_live.py` | Checks the deployed sitemap, its pages and share images, signed out. Run by hand after a deploy. |
| `scripts/check.sh` | The gate: lint, type check, tests, and a check of the built pages and their links. |

## Moving a project to a new release

A project with a `release_tag` in `projects.toml` and no page of its own has a card that links to
its repository as it was at that release: `https://github.com/<repository>/tree/<release_tag>`.
The project's own page takes its version, install command and links from the same tag, and its docs link
from `docs_fallback`. Nothing on the site follows a new release by itself. [Release updates](#release-updates)
can open the pull request with the keys of steps 1 to 4; the decision in step 4 and everything from step 5 on
stay with the reviewer. Without it, after a project publishes a release:

1. Read the tag of its latest release, which is never a draft or a pre-release:

   ```sh
   gh release view --repo finkyagents/finkydeck-vscode --json tagName,isDraft,isPrerelease
   ```

   `https://github.com/finkyagents/finkydeck-vscode/releases/latest` redirects to the same tag.
2. Set `release_tag` to it in `projects.toml`. The build refuses anything but a plain version tag
   such as `v1.2.3`, so a branch name or a pre-release tag cannot be linked.
3. Set `docs_fallback` to the release's docs folder, `https://github.com/<repository>/tree/<release_tag>/docs`,
   only if the release passes the fallback's checks: published, immutable, not a pre-release, with a docs folder,
   and no branch named like its tag, or like the tag followed by `/docs`. The address itself also answers `200`
   to a signed-out visitor, without a redirect. The build refuses any other address.
   Otherwise remove the key; the page then has no docs link, unless the project has a docs pin, whose hosted
   docs it links to.
4. If the project has a docs pin, decide whether the hosted docs move to this release. They move only to a
   release that is approved for them and passes the pin's checks: published, immutable, not a pre-release,
   and with `docs/index.md`. Otherwise leave `docs_tag` and `docs_commit` as they are: the hosted docs stay
   at their release, `release_tag` still moves, and `docs_fallback` is set as step 3 says. To move the pin,
   set `docs_tag` to the tag and `docs_commit` to the commit it leads to, which this prints:

   ```sh
   git ls-remote https://github.com/finkyagents/finkydeck-vscode.git 'refs/tags/v1.2.3' 'refs/tags/v1.2.3^{}'
   ```

   With two lines, take the commit of the one that ends in `^{}`. Then put the docs into a site here, and read
   them at http://localhost:8000/docs/ before the pull request:

   ```sh
   uv run --locked python scripts/build.py
   uv run --locked python scripts/promote_docs.py
   python3 -m http.server --directory _site
   ```
5. Bring the project's `guides` in line with that release: `/llms.txt` links to each of them at
   `release_tag`, or at `docs_tag` while the project has a docs pin. If the pin stays at an earlier release,
   a guide outside `docs/` must be in that release too. Add the guides that are new in it, take out those
   that are gone, and keep the titles the files have there. A guide that is only on the default branch waits
   for its release. `docs_start` and `docs_shortcuts` name entries of this list by their paths, so change them with it.
6. Read the project's page against the release: its requirements, steps, limits and quoted names, and its
   pictures in `src/assets/img/<slug>/` against the release's `docs/images/`. A picture drawn for the page,
   such as FinkyDeck's task page, is drawn again where the release has changed what it shows.
7. Run `sh scripts/check.sh` and `uv run --locked python scripts/check_release.py`, then open the card's link and the page's links in a private window to see
   that they answer without signing in.
8. Ask for each guide without signing in. Every line must start with `200`:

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

The home page opens with the one project that has `featured = true`: its logo, status and summary as on its
card, and the link to its page. The build refuses the key on a second project, on one without `page = true` and
on one in development. It never picks a project itself: without the key, the home page opens with a link to the
list of projects.

A project's `logo` is one image for the card and the page. It is added only once a release holds it.

## Release updates

`.github/workflows/release-updates.yml` compares every project that has a `release_tag` or a docs pin with its
public releases, daily and on demand. To see the same report here, which changes nothing:

```sh
uv run --locked python scripts/track_releases.py
```

**A newer release** is proposed in a pull request when it is the project's latest release, has a higher plain
version, and passes the checks of `check_release.py`: published, immutable, not a pre-release, its tag on one commit, and
the docs there and answering. Pushes to `main`, drafts, pre-releases, dry runs and tags without a release propose
nothing. The pull request moves the keys that the project already has, and no other: a `docs_fallback` or a
docs pin that was taken out is put back by hand. It shows the old and new values, a link to the comparison, the
documentation that changed, and what no longer fits the guides, the page or the Marketplace.

**A run fails when something needs a look**, and its summary says what: a release that was withdrawn, a
`docs_fallback` that does not answer, a newer release that fails a check, a listed guide or heading that the
release lacks, or a Marketplace version, VS Code requirement or preview mark that differs from the site. A run
never changes wording, merges or deploys, so the site stays as it is, also when a run fails.

### Turn it on

The daily run and the job that can write do nothing until the repository variable `RELEASE_UPDATES` is `on`. A run
by hand on the Actions page reports without it. Before the owner sets it:

1. In Settings, Actions, General, "Allow GitHub Actions to create and approve pull requests" is on. Without it the
   run says that the pull request was refused.
2. The owner agrees to the permissions: `contents: write` and `pull-requests: write`, only for the job that opens the
   pull request, with the run's own token. No secret is stored, and the projects are read signed out.
3. The owner decides whether a ruleset on `main` requires a pull request, a review by the code owner and the `ci`
   check. Without one, nothing but agreement stops a merge before the checks have passed.

To turn it off, remove the variable.

### Review a proposed release

1. Start the checks: GitHub holds the workflow runs of a pull request that a workflow opened until someone with
   write access selects "Approve workflows to run". The `ci` check also builds and checks the docs of the new release.
2. Read the comparison and the listed documentation. If the hosted docs should stay at their release, take the
   change of `docs_tag` and `docs_commit` out of the branch.
3. Follow [Moving a project to a new release](#moving-a-project-to-a-new-release) from step 5, on the same branch.
4. Merge once the checks pass and the code owner approves. The deploy checks and builds the docs again, and
   replaces the site only if that passes.

A project has one open pull request at most. While it is open, a later release waits; close it to have the later
one proposed by the next run. A release is proposed once: after its pull request is closed or reverted, reopen that
pull request or move the keys by hand.

### When a run is missing or failed

- **No daily runs.** GitHub turns off the schedule of a public repository after 60 days without activity. Turn it on
  again, and start the run that was missed:

  ```sh
  gh workflow enable release-updates.yml
  gh workflow run release-updates.yml
  ```

- **403 or 429 from GitHub.** Signed-out requests have an hourly limit. Start the run again later.
- **The pull request was refused.** Correct the setting and start the run again: it uses the branch that is there.
- **Anything else, or it cannot wait.** Follow [Moving a project to a new release](#moving-a-project-to-a-new-release)
  by hand. It does not need the workflow.

## Search engines and shared links

**Search engines are asked not to index any page.** The owner has not approved indexing yet, so the deploy
builds with `--noindex`: every page holds the `noindex` line and `sitemap.xml` is empty. `robots.txt` still
lets crawlers in, because one that cannot read a page cannot see that line.

There are two approvals, and each is the owner's:

| Approved | Change |
|---|---|
| Indexing the site | Take `--noindex` out of both `build.py` and `promote_docs.py` in `deploy.yml` and `ci.yml`, and out of the test in `tests/test_release.py` that names the deploy's steps. The home page is then indexed, and so are the docs of every pinned project and `/docs/`, which lists them. |
| Indexing the FinkyDeck page | Take the `noindex` line out of `src/pages/finkydeck/index.html`, and bring the tests that expect it in line. It has no effect while the deploy uses `--noindex`. |

The 404 pages, the style guide and drafts stay out in every build. The sitemap is written from the pages
that are in the built site without a `noindex` line, so docs are listed only once they are promoted.

After a deploy that changes this, check the live site signed out. Give `check_live.py` the addresses the
approvals call for: the home page; `https://finkyagents.ai/finkydeck/` once that page is approved; and,
once a project has a docs pin, `https://finkyagents.ai/docs/` and `https://finkyagents.ai/docs/<project>/`
for each project with one. While the deploy uses `--noindex`, give it none.

```sh
uv run --locked python scripts/check_live.py https://finkyagents.ai/
```

It must end with `sitemap checked`. The sitemap may list nothing but those addresses and the guides under a
project's docs address among them. Every listed page must answer `200` without a redirect, name itself as canonical
and not ask to be left out, and an `og:image` must be on the site and answer `200` with a PNG. It prints each page's
description and `og:` tags to read.

A shared link shows a page's `og:` tags, whether or not the page is indexed. The description repeats the
sentence under the page's heading, so change both together. The image is a PNG of 1200×630 in
`src/assets/img/`, because the services that show links do not draw SVG.

## Where the docs links lead

No page holds an address of hosted docs. `build.py` writes a site without any, and `promote_docs.py`
writes the pages again once it has put the verified docs in, so a link is there only when its page is:

| Place | No project has a docs pin | At least one has |
|---|---|---|
| "Docs" in the header and footer | `/docs/` if a project has a `docs_fallback`, otherwise `#`, a placeholder | `/docs/` |
| `/docs/` | Lists each project with a `docs_fallback` at its `release_tag`. Without one it is not built: the site's not-found page answers | Lists each project with a pin at its `docs_tag`, and each with only a `docs_fallback` at its `release_tag` |
| `/llms.txt` | Guides at `release_tag` on GitHub; `/docs/` is not named | Names `/docs/` too |
| `/sitemap.xml` | `/docs/` if a project has a `docs_fallback` and the build may be indexed, otherwise no docs | The docs pages, unless they ask not to be indexed |

A project's page names a guide by its file, `<a href="{{ guide docs/first-task.md#on-windows }}">`, and the build
writes the address. The page describes `release_tag`, so its guides are always those of that release:

| The project's docs pin | A guide under `docs/` | A file outside `docs/`, such as `SECURITY.md` |
|---|---|---|
| At `release_tag` | Its hosted page, with the heading | On GitHub at `release_tag` |
| At another release, or none | On GitHub at `release_tag`, with the heading | On GitHub at `release_tag` |

The build refuses a file that the project's `guides` do not name, and `promote_docs.py` refuses hosted docs that lack
the page or the heading, or made that page from another file. `check_release.py`, which CI runs, refuses a file or heading that a page names and
`release_tag` lacks, so a link to GitHub opens it too. It reads the headings of a file as GitHub renders it. The
deploy asks the same with `--guides`, which leaves the pins and fallbacks out. In `/llms.txt`, a guide leads to a hosted page only if the pinned docs made that page
from the guide's own file.

`/docs/` shows for each project its release, the guide of `docs_start` as a button, those of `docs_shortcuts` and, under a
line, the link to all of its guides. Both keys are optional and take their titles from `guides`. These links follow the
release shown beside them, not the project's page: with a pin, a guide under `docs/` opens its hosted page and any other file
opens on GitHub at `docs_tag`; without one, all open on GitHub at `release_tag`. A guide or heading that the hosted docs lack is
left out. So is one that would open on GitHub and is not in that release: `check_release.py` reports it and fails nothing,
and writes it to the file named by `--unavailable`, which `build.py` and `promote_docs.py` take with the same option.
A guide that the project's page names still fails the check.

The rest follows each project's own pin. With one, the docs link of its page leads to `/docs/<slug>/`, and
its guides in `/llms.txt` and `/docs/<slug>/llms.txt` lead there too, and both list every other page of its
docs by the page's heading. A guide of a page or section that the pinned release lacks is left out. Without a
pin, the docs link of its page and the documentation entry in `/llms.txt` lead to `docs_fallback`, or are left
out when there is none, and its guides stay on GitHub.

`/docs/<slug>/` always holds the release of the pin; earlier ones are read at their tag on GitHub, where
each docs page links to its own.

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
   The deploy also refuses a guide that the project's page names and no release holds, and a release that it cannot
   read for the page or the docs index. With the repository gone, take those links out of the page, and `docs_start`
   and `docs_shortcuts` out of the project.
3. Merge. The site is deployed again without that project's docs, and its links are the ones it has
   [without a pin](#where-the-docs-links-lead).

To take back a docs version that was a mistake, revert the pull request that pinned it. The deploy then
builds the docs of the release before it, which must still be there.

Without a pin, a project can stop a deploy only with a guide that its page names and `release_tag` does not hold, or when
GitHub does not answer for the guides that its page or the docs index names. The deploy asks nothing about its `docs_fallback`. CI does,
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
