#!/usr/bin/env bash
# Refuses commits whose emails aren't anonymous. Every commit that
# `git rev-list ARGS...` gives must have a GitHub noreply author and committer
# email, and any email in its message (a Co-Authored-By trailer, say) must be
# one too. noreply@anthropic.com and noreply@github.com are also allowed.
#   bash scripts/check-commit-emails.sh main..HEAD
# Used by .githooks/pre-push and CI. A hit names the commit and the field,
# never the address, so a CI log doesn't publish it again.
# Exit: 0 clean, 1 hits, 2 git error.
#
# Two git calls however many commits, and the checks in bash itself: every
# process costs a fork, which is slow under Git Bash on Windows.

allowed='^(([0-9]+\+)?[A-Za-z0-9-]+@users\.noreply\.github\.com|noreply@(anthropic|github)\.com)$'
email='[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}'
shopt -s nocasematch  # =~ ignores case, as grep -i did

git rev-list "$@" >/dev/null || { printf 'check-commit-emails: git rev-list %s failed\n' "$*" >&2; exit 2; }
hits=0
hit() { printf 'check-commit-emails: commit %s: %s is not a noreply address\n' "$1" "$2" >&2; hits=$((hits + 1)); }
bad_log() { printf 'check-commit-emails: unexpected git log output\n' >&2; exit 2; }

# One NUL-terminated record per commit: short hash, author email, committer
# email (one line each), then the message.
while IFS= read -r -d '' rec; do
  short=${rec%%$'\n'*}; rec=${rec#*$'\n'}
  ae=${rec%%$'\n'*}; rec=${rec#*$'\n'}
  ce=${rec%%$'\n'*}; msg=${rec#*$'\n'}
  # Fail closed if the fields are out of step (a message holding a NUL, say).
  [[ $short =~ ^[0-9a-f]{4,}$ ]] || bad_log
  [[ $ae =~ $allowed ]] || hit "$short" "author email"
  [[ $ce =~ $allowed ]] || hit "$short" "committer email"
  n=0
  while [[ $msg =~ $email ]]; do
    m=${BASH_REMATCH[0]}
    msg=${msg#*"$m"}
    [[ $m =~ $allowed ]] || n=$((n + 1))
  done
  [ "$n" -eq 0 ] || hit "$short" "an email in the message ($n)"
done < <(git -c log.showSignature=false log -z --no-color --format='%h%n%ae%n%ce%n%B' "$@" || printf '%s\0' "git-log-failed")

if [ "$hits" -gt 0 ]; then
  printf 'check-commit-emails: %s finding(s). Commit as your noreply address (git config user.email <id>+<user>@users.noreply.github.com), fix the commits (amend or rebase) and push again.\n' "$hits" >&2
  exit 1
fi
exit 0
