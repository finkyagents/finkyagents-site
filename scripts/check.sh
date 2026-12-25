#!/bin/sh
# The gate. Run it before every commit; CI runs the same parts.
#   sh scripts/check.sh          everything
#   sh scripts/check.sh lint     ruff, ty and the repository lint
#   sh scripts/check.sh test     the unit tests of the scripts
#   sh scripts/check.sh site     build the site twice (at the root and under a path) and check each
#                                build's HTML and links
set -eu
cd "$(dirname "$0")/.."

lint() {
  uv run --locked ruff check
  uv run --locked ty check --error-on-warning
  sh scripts/lint-public.sh
}

tests() {
  # The docs renderer has its own pins; --inexact keeps a sync from removing it again.
  uv sync --locked --inexact
  uv pip install --require-hashes --python .venv -r docs-theme/requirements.txt
  uv run --locked python -m unittest discover -s tests
}

site() {
  out=$(mktemp -d)
  trap 'rm -rf "$out"' EXIT
  uv run --locked python scripts/build.py --out "$out/root"
  uv run --locked python scripts/check_site.py "$out/root"
  uv run --locked python scripts/build.py --out "$out/preview" --base /preview/ --site-url https://example.org
  uv run --locked python scripts/check_site.py "$out/preview" --base /preview/
}

case ${1:-all} in
  lint) lint ;;
  test) tests ;;
  site) site ;;
  all) lint; tests; site ;;
  *) echo "usage: sh scripts/check.sh [lint|test|site]" >&2; exit 2 ;;
esac
