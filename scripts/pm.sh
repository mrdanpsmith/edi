#!/usr/bin/env bash
#
# The project-management file, `pm.md`, kept on its own orphan branch `pm`.
#
# The branch holds that one file and shares no history with the code, so a
# board edit never becomes a commit on a code branch. This script copies the
# file in and out of the branch without checking it out, so it works the same
# from every clone and worktree: `pm.md` sits gitignored at the root of
# whichever checkout you are in.
#
#   ./scripts/pm.sh init "<message>"   first commit of `pm`, from ./pm.md
#   ./scripts/pm.sh open               write the tip of `pm` to ./pm.md
#   ./scripts/pm.sh save "<message>"   commit ./pm.md onto `pm`
#   ./scripts/pm.sh status             what `open` started from, and the tip now
#
# `save` commits on top of the commit `open` (or the last `save`) started from,
# and refuses if `pm` has moved since then, so two checkouts cannot overwrite
# each other's edits. That starting point is recorded per worktree.
#
# `pm` is kept off the public GitHub repository: it is pushed only to the
# private remote. See docs/development.md, Project management.
#
set -euo pipefail

BRANCH=refs/heads/pm
FILE=pm.md

die() {
  printf 'pm: %s\n' "$*" >&2
  exit 1
}

root="$(git rev-parse --show-toplevel)"
file="$root/$FILE"
base_file="$(git rev-parse --path-format=absolute --git-path pm-base)"

tip() {
  git rev-parse --verify --quiet "$BRANCH^{commit}" || true
}

base() {
  if [[ -f "$base_file" ]]; then cat "$base_file"; fi
}

# The blob `pm.md` would be, written to the object store. --no-filters: the
# file is stored as it is on disk, whatever attributes the checkout has.
blob_of_file() {
  git hash-object -w --no-filters -- "$file"
}

blob_at() {
  git rev-parse --verify --quiet "$1:$FILE" || true
}

commit_file() { # <message> [parent]
  local message="$1" parent="${2:-}" blob tree
  blob="$(blob_of_file)"
  tree="$(printf '100644 blob %s\t%s\n' "$blob" "$FILE" | git mktree)"
  if [[ -n "$parent" ]]; then
    git commit-tree "$tree" -p "$parent" -m "$message"
  else
    git commit-tree "$tree" -m "$message"
  fi
}

# True when ./pm.md differs from what it was opened at, so `open` would lose it.
has_unsaved_edits() {
  [[ -f "$file" ]] || return 1
  local opened
  opened="$(base)"
  [[ -z "$opened" ]] && return 0
  [[ "$(git hash-object --no-filters -- "$file")" != "$(blob_at "$opened")" ]]
}

cmd_init() {
  local message="${1:-}"
  [[ -n "$message" ]] || die 'usage: pm.sh init "<message>"'
  [[ -z "$(tip)" ]] || die "pm already exists; use open"
  [[ -f "$file" ]] || die "write $FILE at the root of the checkout first"
  local commit
  commit="$(commit_file "$message")"
  # An empty old value: create the branch only if it still does not exist.
  git update-ref -m "pm: init" "$BRANCH" "$commit" ""
  printf '%s\n' "$commit" >"$base_file"
  printf 'pm: created pm at %s\n' "$(git rev-parse --short "$commit")"
}

cmd_open() {
  local now
  now="$(tip)"
  [[ -n "$now" ]] || die "no pm branch here; fetch it (git fetch origin pm:pm) or init one"
  [[ -n "$(blob_at "$now")" ]] || die "pm has no $FILE"
  if has_unsaved_edits; then
    die "$FILE has edits that were never saved; save them or move the file away first"
  fi
  git cat-file blob "$now:$FILE" >"$file"
  printf '%s\n' "$now" >"$base_file"
  printf 'pm: opened %s at %s\n' "$FILE" "$(git rev-parse --short "$now")"
}

cmd_save() {
  local message="${1:-}"
  [[ -n "$message" ]] || die 'usage: pm.sh save "<message>"'
  [[ -f "$file" ]] || die "no $FILE here; run open first"
  local opened now commit
  opened="$(base)"
  [[ -n "$opened" ]] || die "$FILE was not opened with this script; run open first"
  now="$(tip)"
  if [[ "$now" != "$opened" ]]; then
    local where=gone
    [[ -n "$now" ]] && where="$(git rev-parse --short "$now")"
    die "pm moved since $FILE was opened (opened $(git rev-parse --short "$opened"), pm is now $where); copy your edits aside, open, and apply them again"
  fi
  if [[ "$(blob_of_file)" == "$(blob_at "$opened")" ]]; then
    printf 'pm: nothing to save\n'
    return 0
  fi
  commit="$(commit_file "$message" "$opened")"
  # The old value makes the move atomic: it fails if pm moved after the check.
  git update-ref -m "pm: save" "$BRANCH" "$commit" "$opened"
  printf '%s\n' "$commit" >"$base_file"
  printf 'pm: saved %s\n' "$(git rev-parse --short "$commit")"
}

cmd_status() {
  local opened now
  opened="$(base)"
  now="$(tip)"
  local tip_line=none opened_line=never
  [[ -n "$now" ]] && tip_line="$(git log -1 --format='%h %s' "$now")"
  [[ -n "$opened" ]] && opened_line="$(git rev-parse --short "$opened")"
  printf 'pm tip:  %s\n' "$tip_line"
  printf 'opened:  %s\n' "$opened_line"
  if [[ ! -f "$file" ]]; then
    printf '%s:   absent\n' "$FILE"
  elif has_unsaved_edits; then
    printf '%s:   unsaved edits\n' "$FILE"
  else
    printf '%s:   as opened\n' "$FILE"
  fi
}

case "${1:-}" in
  init) cmd_init "${2:-}" ;;
  open) cmd_open ;;
  save) cmd_save "${2:-}" ;;
  status) cmd_status ;;
  *) die "usage: pm.sh init|open|save|status" ;;
esac
