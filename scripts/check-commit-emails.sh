#!/usr/bin/env bash
# Refuses commits whose emails aren't anonymous. Every commit that
# `git rev-list ARGS...` gives must have a GitHub noreply author and committer
# email, and any email in its message (a Co-Authored-By trailer, say) must be
# one too. noreply@anthropic.com and noreply@github.com are also allowed.
#   bash scripts/check-commit-emails.sh main..HEAD
# Used by .githooks/pre-push and CI. A hit names the commit and the field,
# never the address, so a CI log doesn't publish it again.
# Exit: 0 clean, 1 hits, 2 git error.

allowed='^(([0-9]+\+)?[A-Za-z0-9-]+@users\.noreply\.github\.com|noreply@(anthropic|github)\.com)$'
email='[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}'

commits=$(git rev-list "$@") || { printf 'check-commit-emails: git rev-list %s failed\n' "$*" >&2; exit 2; }
hits=0
hit() { printf 'check-commit-emails: commit %s: %s is not a noreply address\n' "$1" "$2" >&2; hits=$((hits + 1)); }

while read -r c; do
  [ -n "$c" ] || continue
  short=$(git rev-parse --short "$c")
  git log -1 --format=%ae "$c" | grep -qiE "$allowed" || hit "$short" "author email"
  git log -1 --format=%ce "$c" | grep -qiE "$allowed" || hit "$short" "committer email"
  n=$(git log -1 --format=%B "$c" | grep -oE "$email" | grep -cviE "$allowed")
  [ "$n" -eq 0 ] || hit "$short" "an email in the message ($n)"
done <<EOF
$commits
EOF

if [ "$hits" -gt 0 ]; then
  printf 'check-commit-emails: %s finding(s). Commit as your noreply address (git config user.email <id>+<user>@users.noreply.github.com), fix the commits (amend or rebase) and push again.\n' "$hits" >&2
  exit 1
fi
exit 0
