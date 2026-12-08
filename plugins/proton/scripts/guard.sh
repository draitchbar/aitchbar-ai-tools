#!/usr/bin/env bash
# guard.sh: starts the proton plugin's hooks from hooks.json's bash line
# (Claude Code everywhere, Copilot CLI outside Windows). Probe and launch
# only: hook.py (next to this file) makes every decision.
#
#   guard.sh guard          PreToolUse. Passes (exit 0, no output) or denies
#                           (exit 0, one deny line) as hook.py says; anything
#                           else is a block: a reason on stderr, exit 2. In
#                           Claude Code that reason is how a missing Python
#                           shows up.
#   guard.sh session-start  The session header, for both clients: hook.py's
#                           text, once under Copilot CLI's top-level
#                           additionalContext and once under Claude Code's
#                           hookSpecificOutput, or on any failure the fixed
#                           fallback line below, in the same shape.
#                           Exactly one line and exit 0, always.
#
# The interpreter: python, python3 and `py -3`, in that order, are asked for
# their version and sys.executable, exactly as drive.sh asks; the first 3.9
# or later runs hook.py, isolated (-I -S) with UTF-8 I/O. stdin goes to
# hook.py untouched (bash never reads it).
#
# hook.py's stdout is caught in a temp file and checked before anything is
# printed: zero bytes, or exactly one line matching grammar G (one anchored
# regex: the deny or header prefix, a JSON string body of printable ASCII and
# json.dumps's escapes, the closing braces) plus one LF or CRLF. A deny is
# re-emitted unchanged; a header's checked string body is written twice into
# the two-key line, with printf. Anything else (a NUL, blank lines, a missing
# or extra line end, another key or decision) is a failure, so a field
# spelling the guard didn't expect can't pass unseen. A timeout is the one exception: Claude
# blocks the call, Copilot lets it run (README).
#
# A pass starts bash, mktemp, two Pythons (probe and hook) and rm: this runs
# on every guarded call, so nothing else is started unless there is output.

_g_fallback='{"additionalContext": "Proton Drive reader (proton plugin): no command offered: the proton hook cannot run here (it needs Python 3.9 or later); the proton guard refuses every shell and file-edit call. See the proton README, Prerequisites and Recovery.", "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "Proton Drive reader (proton plugin): no command offered: the proton hook cannot run here (it needs Python 3.9 or later); the proton guard refuses every shell and file-edit call. See the proton README, Prerequisites and Recovery."}}'

_g_cmd=${1-}
_g_fail() {
  if [ "$_g_cmd" = session-start ]; then
    printf '%s\n' "$_g_fallback"
    exit 0
  fi
  printf 'proton guard: %s, so the call is refused (fail closed). See the proton README, Prerequisites and Recovery.\n' "$1" >&2
  exit 2
}

case "$#:$_g_cmd" in
  1:guard|1:session-start) ;;
  *) _g_cmd=; _g_fail "guard.sh was started wrongly (usage: guard.sh guard|session-start)" ;;
esac

_g_src=${BASH_SOURCE[0]//\\//}
_g_dir=${_g_src%/*}
[ "$_g_dir" != "$_g_src" ] || _g_dir=.
_g_hook=$_g_dir/hook.py
[ -f "$_g_hook" ] || _g_fail "the proton hook is missing ($_g_hook)"

# As drive.sh: an absolute path to an executable named python*.
_g_ok() {
  case "$1" in /*|[A-Za-z]:/*) ;; *) return 1 ;; esac
  case "${1##*/}" in python*|Python*) ;; *) return 1 ;; esac
  [ -f "$1" ] && [ -x "$1" ]
}

_g_py=
_g_probe='import sys; print(("ok " if sys.version_info >= (3, 9) else "old ") + sys.executable.replace(chr(92), "/"))'
for _g_c in python python3 "py -3"; do
  # shellcheck disable=SC2086 # "py -3" is two words
  _g_out=$($_g_c -I -S -c "$_g_probe" 2>/dev/null </dev/null) || continue
  _g_out=${_g_out%$'\r'}
  case "$_g_out" in "ok "*) ;; *) continue ;; esac
  _g_ok "${_g_out#ok }" || continue
  _g_py=${_g_out#ok }
  break
done
[ -n "$_g_py" ] || _g_fail "the proton hook needs Python 3.9 or later and found none (tried python, python3, py -3)"

_g_tmp=$(mktemp) || _g_fail "the proton hook could not make a temp file"
trap 'rm -f "$_g_tmp"' EXIT
if [ "$_g_cmd" = guard ]; then
  "$_g_py" -I -S -X utf8 "$_g_hook" guard >"$_g_tmp"
else
  "$_g_py" -I -S -X utf8 "$_g_hook" session-start >"$_g_tmp" 2>/dev/null
fi
_g_rc=$?
[ "$_g_rc" -eq 0 ] || _g_fail "the proton hook failed (exit $_g_rc)"
if [ ! -s "$_g_tmp" ]; then
  [ "$_g_cmd" = guard ] && exit 0
  _g_fail "the proton hook printed nothing"
fi

_g_n=$(wc -c <"$_g_tmp") && _g_m=$(tr -d '\000' <"$_g_tmp" | wc -c) && [ "$_g_n" -eq "$_g_m" ] ||
  _g_fail "the proton hook printed a NUL byte"

# Grammar G. In a bracket \ is literal, so [^"\\] is any byte but " and \;
# the [:print:] test under LC_ALL=C rejects control and non-ASCII bytes.
_g_s='([^"\\]|\\["\\/bfnrt]|\\u[0-9A-Fa-f]{4})*'
if [ "$_g_cmd" = guard ]; then
  _g_re='^\{"hookSpecificOutput": \{"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "proton guard: '$_g_s'"\}\}$'
else
  _g_re='^\{"additionalContext": "Proton Drive reader \(proton plugin\):'$_g_s'"\}$'
fi
LC_ALL=C
_g_text=
IFS= read -r -d '' _g_text <"$_g_tmp"
case "$_g_text" in
  *$'\n') ;;
  *) _g_fail "the proton hook's output has no line end" ;;
esac
_g_line=${_g_text%$'\n'}
_g_line=${_g_line%$'\r'}
[[ $_g_line != *[![:print:]]* && $_g_line =~ $_g_re ]] || _g_fail "the proton hook's output is not one valid line"
if [ "$_g_cmd" = guard ]; then
  printf '%s' "$_g_text"
  exit 0
fi
_g_body=${_g_line#'{"additionalContext": "'}
_g_body=${_g_body%'"}'}
printf '{"additionalContext": "%s", "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "%s"}}\n' "$_g_body" "$_g_body"
exit 0
