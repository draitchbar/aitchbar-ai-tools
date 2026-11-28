#!/usr/bin/env bash
# PreToolUse hook for Bash (.claude/settings.json): refuses a command that would
# push to main, so Claude works on a branch and opens a PR. Blocks a git push that
#   - names main as its target (main, HEAD:main, refs/heads/main, +main), or
#     uses --all or --mirror, or
#   - names no branch (git push, git push origin) while the current branch is main.
# Each piece of a compound command (; && || | and newlines) is checked. A
# guardrail against accidents, not a security boundary: it reads the JSON with
# sed (no jq), and a command can always hide a push from it.

input=$(cat)
# The value of a JSON string key, still JSON-escaped.
jstr() { printf '%s' "$input" | sed -n "s/.*\"$1\"[[:space:]]*:[[:space:]]*\"\(\([^\"\\\\]\|\\\\.\)*\)\".*/\1/p"; }

cmd=$(jstr command)
[ -n "$cmd" ] || exit 0
dir=$(jstr cwd | sed 's/\\\\/\\/g')
[ -n "$dir" ] || dir=${CLAUDE_PROJECT_DIR:-.}

block() {
  printf 'no-push-main: %s Push a branch and open a pull request instead (see CLAUDE.md).\n' "$1" >&2
  exit 2
}

# One piece per line; quotes dropped so "main" and 'main' read as main.
pieces=$(printf '%s' "$cmd" | sed 's/\\n/\n/g; s/\\"//g; s/["'"'"']//g; s/&&/\n/g; s/||/\n/g; s/[;|&]/\n/g')

while IFS= read -r piece; do
  printf '%s\n' "$piece" | grep -Eq '(^|[[:space:]])git([[:space:]]+[^[:space:]]+)*[[:space:]]+push([[:space:]]|$)' || continue
  # What follows the push word (not e.g. -c push.negotiate=true before it).
  args="$(printf '%s\n' "$piece" | sed -E 's/^.*[[:space:]]push([[:space:]]|$)/ /') "
  if printf '%s\n' "$args" | grep -Eq '[[:space:]:/+]main[[:space:]]'; then
    block "this pushes to main."
  fi
  case $args in *' --all '*|*' --mirror '*) block "--all and --mirror push main too." ;; esac
  # Words that aren't options: the remote, then any refspecs.
  words=0
  for a in $args; do case $a in -*) ;; *) words=$((words + 1)) ;; esac; done
  if [ "$words" -le 1 ]; then
    d=$dir
    case $piece in *' -C '*) d=${piece#* -C }; d=${d%% *} ;; esac
    if [ "$(git -C "$d" symbolic-ref --short -q HEAD 2>/dev/null)" = main ]; then
      block "the current branch is main, so this pushes to main."
    fi
  fi
done <<PIECES
$pieces
PIECES
exit 0
