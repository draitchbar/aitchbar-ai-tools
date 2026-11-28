# shellcheck shell=bash
# guard.sh: the proton plugin's PreToolUse hook. Keeps the proton-drive CLI
# out of Claude's hands in every session where the plugin is enabled, so the
# only way to Proton Drive is drive.sh (read-only operations).
#
# hooks.json sources this file where sh is bash (Git Bash) and runs it with
# bash elsewhere (dash):
#   if [ -n "$BASH_VERSION" ]; then . "<plugin>/scripts/guard.sh";
#   else exec bash "<plugin>/scripts/guard.sh"; fi
#
# Blocks (exit 2) when the word proton-drive, in any case, appears in
# - a Bash or PowerShell command, unless the whole command is exactly one of
#     proton-drive version | proton-drive [<group>] --help
#     proton-drive filesystem|fs list|info|size|download --help
#   (help only for groups and the reader's read commands: whether the CLI
#   ignores --help on a write command is unverified);
# - the input of Write, Edit or MultiEdit on a file that isn't Markdown
#   (a script written to call the CLI); Markdown may mention it.
# Everything else exits 0 at once. Text matching: a guardrail against
# accidents and plain misuse, not a security boundary (README).
#
# Builtins only: every process start costs ~30-50 ms in Git Bash, and this
# runs on every Bash, PowerShell, Write and Edit call.

_pg_in=
IFS= read -r -d '' _pg_in || true
_pg_lc=${_pg_in,,}
case "$_pg_lc" in
  *proton-drive*) ;;
  *) exit 0 ;;
esac

_pg_block() {
  printf 'proton guard: %s\n' "$1" >&2
  exit 2
}

# The reader's path for the messages, from CLAUDE_PLUGIN_ROOT (set for hooks).
# Windows passes it with backslashes; the user's allow rule uses forward
# slashes (README), so print those. <plugin> when it is unset.
_pg_root=${CLAUDE_PLUGIN_ROOT:-<plugin>}
_pg_root=${_pg_root//\\//}
_pg_reader="bash \"$_pg_root/scripts/drive.sh\""

# _pg_str KEY: the first JSON string value of "KEY" in the lowercased input
# (still JSON-escaped), in _pg_val; fails if there is none.
_pg_str() {
  _pg_val=
  local re='"'"$1"'"[[:space:]]*:[[:space:]]*"(([^"\\]|\\.)*)"'
  [[ $_pg_lc =~ $re ]] || return 1
  _pg_val=${BASH_REMATCH[1]}
}

_pg_str tool_name || _pg_block "can't read the tool call; refusing anything that mentions proton-drive (fail closed)."
case "$_pg_val" in
  bash|powershell)
    _pg_str command || _pg_block "a $_pg_val call mentioning proton-drive without a readable command; refusing (fail closed)."
    _pg_cmd=$_pg_val
    # Trim surrounding blanks (JSON-escaped newlines count as blanks).
    while :; do
      case "$_pg_cmd" in
        [[:space:]]*) _pg_cmd=${_pg_cmd#?} ;;
        '\n'*|'\t'*|'\r'*) _pg_cmd=${_pg_cmd#??} ;;
        *) break ;;
      esac
    done
    while :; do
      case "$_pg_cmd" in
        *[[:space:]]) _pg_cmd=${_pg_cmd%?} ;;
        *'\n'|*'\t'|*'\r') _pg_cmd=${_pg_cmd%??} ;;
        *) break ;;
      esac
    done
    _pg_help='^proton-drive( [a-z][a-z-]*)? (--help|-h)$'
    _pg_help2='^proton-drive (filesystem|fs) (list|info|size|download) (--help|-h)$'
    if [ "$_pg_cmd" = "proton-drive version" ] || [[ $_pg_cmd =~ $_pg_help ]] || [[ $_pg_cmd =~ $_pg_help2 ]]; then
      exit 0
    fi
    case "$_pg_cmd" in
      *proton-drive*)
        _pg_block "the proton-drive CLI can write to Proton Drive, so Claude may not run it. Read through the proton plugin's reader instead: $_pg_reader (skill proton:drive). Only 'proton-drive version' and help for a group or a read command may run directly." ;;
    esac
    exit 0
    ;;
  write|edit|multiedit)
    if _pg_str file_path; then
      case "$_pg_val" in
        *.md|*.markdown) exit 0 ;;
      esac
    fi
    _pg_block "this would write a file (not Markdown) that mentions proton-drive. A script calling the CLI is a way around the read-only reader; read through the reader instead: $_pg_reader (skill proton:drive)."
    ;;
  *)
    exit 0
    ;;
esac
