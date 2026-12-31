#!/usr/bin/env bash
# Refuses commits whose emails aren't anonymous, and links to private Claude
# sessions. Every commit that `git rev-list ARGS...` gives must have a GitHub
# noreply author and committer email, and its message must pass the text rule:
# any email in it (a Co-Authored-By trailer, say) is a noreply one too, no line
# starts with "Claude-Session:", and no link goes to a Claude session.
# noreply@anthropic.com and noreply@github.com are also allowed.
#   bash scripts/check-commit-emails.sh main..HEAD
# With --text it applies the text rule to stdin instead: CI does so for a pull
# request's title and description, which become the squash commit on main.
#   bash scripts/check-commit-emails.sh --text <label> < text
# Used by .githooks/pre-push and CI. A hit names the commit or the label, and
# the field, never the text, so a CI log doesn't publish it again.
# Exit: 0 clean, 1 hits, 2 a git, usage or read error.
#
# Two git calls however many commits, and the checks in bash itself: every
# process costs a fork, which is slow under Git Bash on Windows.

export LC_ALL=C  # bytes: a cut-off UTF-8 character would swallow a record's NUL
allowed='^(([0-9]+\+)?[A-Za-z0-9-]+@users\.noreply\.github\.com|noreply@(anthropic|github)\.com)$'
email='[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}'
# Only at the start of a line, and only a link with an id: prose may name the rule.
trailer=$'(^|\n)Claude-Session:'
link='claude\.ai/code/session_[A-Za-z0-9]'
shopt -s nocasematch  # =~ ignores case, as grep -i did

hits=0
hit() { printf 'check-commit-emails: %s: %s\n' "$1" "$2" >&2; hits=$((hits + 1)); }

# check_text <name> <text>: the text rule. A CRLF text needs no special care:
# no pattern looks at a line's end.
check_text() {
  local rest=$2 m n=0
  while [[ $rest =~ $email ]]; do
    m=${BASH_REMATCH[0]}
    rest=${rest#*"$m"}
    [[ $m =~ $allowed ]] || n=$((n + 1))
  done
  [ "$n" -eq 0 ] || hit "$1" "an email in the message ($n) is not a noreply address"
  [[ ! $2 =~ $trailer ]] || hit "$1" "a Claude-Session: line"
  [[ ! $2 =~ $link ]] || hit "$1" "a link to a Claude session"
}

if [ "${1-}" = --text ]; then
  if [ $# -ne 2 ] || [ -z "$2" ]; then
    printf 'usage: check-commit-emails.sh --text <label> < text\n' >&2
    exit 2
  fi
  # Through fd 3: with stdin closed, cat would wait on $()'s own pipe for ever.
  { exec 3<&0 && text=$(cat <&3); } || { printf 'check-commit-emails: %s: cannot read the text\n' "$2" >&2; exit 2; }
  check_text "$2" "$text"
  if [ "$hits" -gt 0 ]; then
    printf 'check-commit-emails: %s finding(s). Take them out of the text.\n' "$hits" >&2
    exit 1
  fi
  exit 0
fi

git rev-list "$@" >/dev/null || { printf 'check-commit-emails: git rev-list %s failed\n' "$*" >&2; exit 2; }
bad_log() { printf 'check-commit-emails: unexpected git log output\n' >&2; exit 2; }

# One NUL-terminated record per commit: short hash, author email, committer
# email (one line each), then the message.
while IFS= read -r -d '' rec; do
  short=${rec%%$'\n'*}; rec=${rec#*$'\n'}
  ae=${rec%%$'\n'*}; rec=${rec#*$'\n'}
  ce=${rec%%$'\n'*}; msg=${rec#*$'\n'}
  # Fail closed if the fields are out of step (a message holding a NUL, say).
  [[ $short =~ ^[0-9a-f]{4,}$ ]] || bad_log
  [[ $ae =~ $allowed ]] || hit "commit $short" "author email is not a noreply address"
  [[ $ce =~ $allowed ]] || hit "commit $short" "committer email is not a noreply address"
  check_text "commit $short" "$msg"
done < <(git -c log.showSignature=false log -z --no-color --format='%h%n%ae%n%ce%n%B' "$@" || printf '%s\0' "git-log-failed")

if [ "$hits" -gt 0 ]; then
  printf 'check-commit-emails: %s finding(s). Commit as your noreply address (git config user.email <id>+<user>@users.noreply.github.com), fix the commits or their messages (amend or rebase) and push again.\n' "$hits" >&2
  exit 1
fi
exit 0
