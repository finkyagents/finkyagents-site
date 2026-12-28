# Working in this repository

Rules for coding agents and people alike.

## The gate

Run `sh scripts/check.sh` before every commit; it must exit 0. It runs:

- `ruff check` and `ty check --error-on-warning`, pinned in `pyproject.toml` and `uv.lock`
  (`uv sync --locked` installs them);
- the unit tests of the scripts: `unittest` on Python 3.11 or newer;
- `scripts/lint-public.sh`: no private names, home paths or plan references in the repository;
- a build of the site at the root and under a path, each checked by `scripts/check_site.py` for
  HTML structure and for links that lead nowhere.

`sh scripts/check.sh lint`, `test` or `site` runs one part. CI runs all of it,
`scripts/lint-commits.sh` on the pull request's commits, and `scripts/check_release.py`, which asks GitHub
whether the releases in `projects.toml` are still what they were.

## The site

- Plain HTML, CSS and one JavaScript file. No framework, no CSS or JavaScript package, no bundler.
- `scripts/build.py` uses the standard library alone. It joins partials into pages and fills the
  project cards; it is not a templating language, and pages hold no loops or conditions.
- Links inside the site start at the root (`/assets/...`, `/#projects`). The build adds the prefix
  when the site is served under a path.
- Every page reads and navigates with JavaScript off. `src/assets/js/site.js` stays under 150 lines
  and has no dependency.
- Nothing is styled or scripted inline, and nothing is loaded from another host: the pages carry a
  content policy of `default-src 'self'`. Icons are inline SVG elements.
- Colours come from the variables in `src/assets/css/tokens.css`; a stylesheet does not write a
  colour value of its own.
- Project docs are rendered by Zensical with the theme in `docs-theme/`; its README says what the theme
  relies on. The renderer writes inline scripts, the one exception to the rule above. Pages under
  `docs/<project>/` may have those and no other: `scripts/check_docs.py` compares them with a trusted build and
  writes a content policy with their hashes, and `promote_docs.py` publishes only docs that pass.
- `/styleguide/` shows every component. A new component is added there too.

## Wording

- The text of a page is published only once the owner has approved it. Until then it is written
  as a placeholder: text that starts with "Placeholder" inside an element with the class
  `placeholder`.
- A project is never described as doing something it does not do yet. Its status in
  `projects.toml` is `available` only when it can be installed.

## Checking a change in a browser

A change that shows in a browser is opened in one before the pull request: at 1440×900 and
390×844, in the light and the dark theme, with the console read for errors. The pull request says
what was looked at.

## Size and commits

- One issue per pull request, under 400 changed source and test lines.
- Put the tests in their own commit, before the change they cover.
- No tool-attribution lines: no `Co-authored-by` or "Generated with" line naming a coding tool or
  model. `scripts/lint-commits.sh` rejects them.
- An agent does not add `Signed-off-by`; a maintainer's merge certifies the change.

## Pull requests

The description becomes the squash commit message. Use the template's headings, and in
**Change outline** give the smallest view that shows the change's shape.

## Comments

Comments explain why the code is the way it is, in plain words. They do not tell the history of a
change, and they do not name the tools, reviews or tickets behind it.

## Python

- Pass `encoding=` to every `open()`, `read_text()` and `write_text()` of text.
- Functions stay under ruff's complexity limit of 10; split a function rather than silence the rule.
