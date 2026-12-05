#!/bin/sh
# Text that must not appear in this repository. Exits 1 and prints each hit.
# Searches tracked and untracked files; ignored files are skipped.
set -eu
cd "$(git rev-parse --show-toplevel)"

fail=0
self=':!scripts/lint-public.sh'

# check <label> <git grep options> <extended regex> <pathspec>...
check() {
  label=$1
  options=$2
  pattern=$3
  shift 3
  status=0
  git grep --untracked "$options" -E "$pattern" -- "$@" "$self" || status=$?
  case $status in
    0) echo "lint-public: $label" >&2; fail=1 ;;
    1) ;;
    *) echo "lint-public: git grep failed for $label" >&2; fail=1 ;;
  esac
}

check "private names" -nIi \
  'finky[-_ ]?(fund|models|ops)|agent[-_ ]?deck|[a-z]-planning|finkyagents-(marketing|backend|frontend|infra|docs)' .
check "links to the hosted product" -nIi \
  '(app|docs)\.finkyagents\.ai' .
check "home paths" -nIi \
  '/Users/[a-z][a-z0-9._-]+/|/home/[a-z][a-z0-9._-]+/' .
# Task, decision and phase labels of a plan, such as a letter, a hyphen and a number.
check "plan references" -nI \
  '(^|[^[:alnum:]_-])([A-G]-[0-9]{1,2}|[OD][0-9]{1,2})([^[:alnum:]_-]|$)|Phase [0-9]|research_notes/|reports/|ADR-[0-9]+' \
  . ':!LICENSE' ':!src/assets/fonts'
check "history narration" -nIi \
  'predates the gate|seen on [0-9]+\.[0-9]|Measured:' \
  scripts src tests
check "review-process residue" -nIi \
  'as requested|per (the )?review|review finding|addressed (the )?feedback' \
  scripts src tests
check "assistant trailers" -nIi \
  'Co-Authored-By: Claude|Generated with \[Claude' .

exit "$fail"
