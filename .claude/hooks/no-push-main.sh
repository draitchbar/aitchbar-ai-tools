#!/usr/bin/env bash
# PreToolUse hook for Bash (.claude/settings.json): refuses a command that would
# push to main, so Claude works on a branch and opens a PR. Blocks a git push that
#   - names main as its target (main, HEAD:main, refs/heads/main, +main), or
#     uses --all or --mirror, or
#   - names no branch (git push, git push origin) while the current branch is main.
# Each piece of a compound command (; && || | and newlines) is checked. A
# guardrail against accidents, not a security boundary: it reads the JSON with
# bash's own pattern matching (no jq), and a command can always hide a push from it.

# Parsing is done in bash itself (no sed or grep): every process costs a
# fork, which is slow under Git Bash on Windows.
IFS= read -r -d '' input || true
# jstr KEY: the value of a JSON string key, still JSON-escaped, in $val (no
# $(...), which forks): the last "KEY" followed by : and a string (the key's
# name can also be a string value elsewhere).
jstr_re='^[[:space:]]*:[[:space:]]*"(([^"\]|\\.)*)"'
jstr() {
  local rest=$input tail
  val=
  while [[ $rest == *"\"$1\""* ]]; do
    tail=${rest##*"\"$1\""}
    if [[ $tail =~ $jstr_re ]]; then
      val=${BASH_REMATCH[1]}
      return 0
    fi
    rest=${rest%"\"$1\""*}
  done
  return 1
}

jstr command; cmd=$val
[ -n "$cmd" ] || exit 0
jstr cwd; dir=${val//\\\\/\\}
[ -n "$dir" ] || dir=${CLAUDE_PROJECT_DIR:-.}

block() {
  printf 'no-push-main: %s Push a branch and open a pull request instead (see CLAUDE.md).\n' "$1" >&2
  exit 2
}

# One piece per line; quotes dropped so "main" and 'main' read as main.
nl=$'\n'
pieces=${cmd//\\n/$nl}
pieces=${pieces//\\\"/}
pieces=${pieces//[\"\']/}
pieces=${pieces//&&/$nl}
pieces=${pieces//||/$nl}
pieces=${pieces//[;|&]/$nl}

gitpush='(^|[[:space:]])git([[:space:]]+[^[:space:]]+)*[[:space:]]+push([[:space:]]|$)'
tomain='[[:space:]:/+]main[[:space:]]'
while IFS= read -r piece; do
  [[ $piece =~ $gitpush ]] || continue
  # What follows the last push word (not e.g. -c push.negotiate=true before
  # it), with a space either side.
  rest=$piece args=
  while [[ $rest == *[[:space:]]push* ]]; do
    after=${rest##*[[:space:]]push}
    if [ -z "$after" ]; then args='  '; break; fi
    if [[ $after == [[:space:]]* ]]; then args=" ${after:1} "; break; fi
    rest=${rest%[[:space:]]push*}
  done
  if [[ $args =~ $tomain ]]; then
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
