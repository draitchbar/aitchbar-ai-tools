#!/usr/bin/env bash
# onenote.sh: the entry point of the OneNote reader. Finds Python 3.9 or later
# and runs onenote.py (next to this file) with the same arguments; onenote.py
# has the commands and rules.
#
# The interpreter: python, python3 and `py -3`, in that order, are asked for
# their version and sys.executable; the first 3.9 or later runs onenote.py.
# Nothing is cached: every call probes (~0.1-0.3 s on Windows, against ~0.3-1 s
# per Graph call). A cache would be a file outside the plugin folder deciding
# what an auto-approved command runs. The probe rejects the Windows Store
# alias (it doesn't run). Python runs isolated (-I: no PYTHON* variables, no
# user site, not the current folder) with UTF-8 I/O.
#
# Git Bash (MSYS) rewrites arguments that look like paths when it starts a
# native program, and would mangle a section path or a page id that happens
# to contain one. Conversion is turned off: onenote.py converts --out-dir
# (/c/... to C:/...) itself, and this script converts onenote.py's own path.

_d_die() {
  printf 'onenote: %s\n' "$1" >&2
  exit 1
}

_d_src=${BASH_SOURCE[0]//\\//}
_d_dir=${_d_src%/*}
[ "$_d_dir" != "$_d_src" ] || _d_dir=.
_d_py_script=$_d_dir/onenote.py
[ -f "$_d_py_script" ] || _d_die "no $_d_py_script next to onenote.sh"

# _d_ok PATH: an absolute path to an executable named python*.
_d_ok() {
  case "$1" in /*|[A-Za-z]:/*) ;; *) return 1 ;; esac
  case "${1##*/}" in python*|Python*) ;; *) return 1 ;; esac
  [ -f "$1" ] && [ -x "$1" ]
}

# One run per candidate. Forward slashes, so Git Bash can test a Windows
# path with -x. python before python3: on Windows python3 is usually the
# Store alias, whose failed run costs ~300 ms.
_d_py=
_d_probe='import sys; print(("ok " if sys.version_info >= (3, 9) else "old ") + sys.executable.replace(chr(92), "/"))'
for _d_c in python python3 "py -3"; do
  # shellcheck disable=SC2086 # "py -3" is two words
  _d_out=$($_d_c -I -S -c "$_d_probe" 2>/dev/null </dev/null) || continue
  _d_out=${_d_out%$'\r'}
  case "$_d_out" in "ok "*) ;; *) continue ;; esac
  _d_ok "${_d_out#ok }" || continue
  _d_py=${_d_out#ok }
  break
done
[ -n "$_d_py" ] || _d_die "no Python 3.9 or later found (tried python, python3, py -3). Install it (Windows: from python.org, and turn off the python3 App execution alias)."

if command -v cygpath >/dev/null 2>&1; then
  _d_py_script=$(cygpath -m "$_d_py_script") || _d_die "cannot convert $_d_py_script for Python"
fi
export MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*'
exec "$_d_py" -I -S -X utf8 "$_d_py_script" "$@"
