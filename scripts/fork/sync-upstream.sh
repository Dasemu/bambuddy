#!/usr/bin/env bash
# Merge the newest stable upstream release into a sync branch and test it.
#
#   scripts/fork/sync-upstream.sh [--tag vX.Y.Z] [--no-tests] [--base main]
#
# Stable tags only: vX.Y.Z or vX.Y.Z.N. Betas (b1), daily builds and upstream
# main are ignored. The result is the branch sync/<tag> and a report in
# docs/sync/<tag>.md. The script never pushes and never touches the base
# branch; merging into main is the caller's step once everything is green.
#
# Exit codes: 0 merged and tests green, 3 nothing to do, 10 merge conflicts
# (left in the working tree for resolution), 11 conflict in a file not listed
# in docs/fork.md, 12 tests or lint failed.
set -Euo pipefail
cd "$(git rev-parse --show-toplevel)"

UPSTREAM_URL="https://github.com/maziggy/bambuddy.git"
STABLE_TAG='^v[0-9]+\.[0-9]+\.[0-9]+(\.[0-9]+)?$'
tag=""
base="main"
run_tests=1
while [ $# -gt 0 ]; do
  case "$1" in
    --tag) tag="$2"; shift 2 ;;
    --base) base="$2"; shift 2 ;;
    --no-tests) run_tests=0; shift ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
done

log() { printf '[sync-upstream] %s\n' "$*"; }

[ -z "$(git status --porcelain)" ] || { log "Working tree is not clean; commit or stash first."; exit 2; }

git remote get-url upstream >/dev/null 2>&1 || git remote add upstream "$UPSTREAM_URL"
git fetch --quiet upstream --tags --no-recurse-submodules

if [ -z "$tag" ]; then
  tag="$(git tag --list 'v*' | grep -E "$STABLE_TAG" | sort -V | tail -n 1)"
fi
[[ "$tag" =~ $STABLE_TAG ]] || { log "Not a stable release tag: $tag"; exit 2; }

if git merge-base --is-ancestor "$tag" "$base"; then
  log "$tag is already merged into $base; nothing to do."
  exit 3
fi

branch="sync/$tag"
report="docs/sync/$tag.md"
git checkout --quiet -B "$branch" "$base"
log "Merging $tag into $branch (from $base)"

# Files the fork is allowed to touch, from the list in docs/fork.md.
mapfile -t allowed < <(sed -n '/<!-- touched-files:start -->/,/<!-- touched-files:end -->/p' docs/fork.md |
  grep -oE '^- `[^`]+`' | sed -E 's/^- `(.*)`$/\1/')

write_report() {
  local outcome="$1" details="$2"
  mkdir -p docs/sync
  {
    echo "# Upstream sync: $tag"
    echo
    echo "- Date: $(date -u '+%Y-%m-%d %H:%M UTC')"
    echo "- Base: $base at $(git rev-parse --short "$base")"
    echo "- Upstream tag: $tag at $(git rev-parse --short "$tag^{commit}")"
    echo "- Outcome: $outcome"
    echo
    echo "$details"
  } >"$report"
}

if ! git merge --no-ff --no-edit -m "chore(sync): merge upstream $tag" "$tag" >/dev/null 2>&1; then
  mapfile -t conflicts < <(git diff --name-only --diff-filter=U)
  unexpected=()
  for file in "${conflicts[@]}"; do
    found=0
    for ok in "${allowed[@]}"; do [ "$file" = "$ok" ] && found=1 && break; done
    [ "$found" -eq 1 ] || unexpected+=("$file")
  done
  log "Conflicts in ${#conflicts[@]} file(s): ${conflicts[*]}"
  if [ "${#unexpected[@]}" -gt 0 ]; then
    log "Conflicts outside docs/fork.md: ${unexpected[*]}"
    exit 11
  fi
  log "All conflicts are in files the fork touches. Resolve them, git add, git commit, then rerun the tests:"
  log "  scripts/fork/run-checks.sh"
  exit 10
fi

if [ "$run_tests" -eq 0 ]; then
  write_report "merged, tests not run" ""
  git add "$report" && git commit --quiet -m "docs(sync): report for upstream $tag"
  log "Merged $tag into $branch (tests skipped)"
  exit 0
fi

if scripts/fork/run-checks.sh >"/tmp/sync-$tag.log" 2>&1; then
  write_report "merged, all checks green" ""
  git add "$report" && git commit --quiet -m "docs(sync): report for upstream $tag"
  log "Merged $tag into $branch; all checks green"
  exit 0
fi

write_report "merged, checks FAILED" "$(printf '## Failing output (last 80 lines)\n\n```\n%s\n```' "$(tail -n 80 "/tmp/sync-$tag.log")")"
git add "$report" && git commit --quiet -m "docs(sync): report for upstream $tag (checks failing)"
log "Checks failed; see $report and /tmp/sync-$tag.log"
exit 12
