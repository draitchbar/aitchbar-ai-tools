"""hook.py: the proton plugin's hooks (Python standard library only).

  hook.py guard          PreToolUse, in Claude Code and Copilot CLI. Reads the
                         tool call (JSON) on stdin and keeps the proton-drive
                         CLI out of the agent's hands, so the only way to
                         Proton Drive is the reader (drive.sh, read-only).
  hook.py session-start  SessionStart, in Claude Code and Copilot CLI: the
                         session header, how to run the reader from each
                         shell, or why no command is offered.

guard checks, in order, and the first failure denies (docs/plans/
copilot-dual-client.md, 4.3): the bytes (no NUL, strict UTF-8); the JSON (an
object, no duplicate keys, no NaN or Infinity); the envelope; the tool name
(anything not listed is denied); the tool's fields, whether or not the call
mentions the CLI; then relevance:
- a shell command mentioning proton-drive is denied, unless it is exactly
  `proton-drive version` or help for a group or a read command;
- input sent to a running shell is denied if it mentions proton-drive;
- a file write is denied if anything in the call mentions proton-drive and a
  target (every patch path and Move destination) isn't Markdown.
A pass prints nothing; a deny prints one JSON line (exit 0 either way). The
decision is made before anything is written, so a crash prints nothing and
the hook line turns its exit code into a block. Text matching: a guardrail
against accidents and plain misuse, not a security boundary (README).

The code keeps to syntax older Pythons parse, so that an interpreter older
than 3.9 gets a clear refusal rather than a syntax error.
"""

import json
import math
import os
import re
import sys

CLI = "proton-drive"
LABEL = "Proton Drive reader (proton plugin):"
NEEDS = (3, 9)
README_SECTION = "Session header"


class Deny(Exception):
    """A refusal; its text follows "proton guard: "."""


def bad(what):
    raise Deny("the tool call couldn't be validated (%s); refusing it (fail closed)." % what)


def plugin_root(here):
    """The plugin folder: the parent of this script's folder, not resolved
    (8.3 names and links kept), with forward slashes."""
    return os.path.dirname(os.path.dirname(os.path.abspath(here))).replace("\\", "/")


# --- JSON --------------------------------------------------------------------

def _pairs(pairs):
    d = {}
    for k, v in pairs:
        if k in d:
            bad("a duplicate key")
        d[k] = v
    return d


def _constant(_name):
    bad("NaN or Infinity")


def _float(s):
    f = float(s)
    if not math.isfinite(f):
        bad("NaN or Infinity")
    return f


MAX_DEPTH = 100


def _too_deep(text):
    """Nesting deeper than MAX_DEPTH, counted outside strings. Checked before
    parsing: whether json raises RecursionError depends on the Python version
    and the stack size."""
    depth, in_str, esc = 0, False, False
    for c in text:
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
        elif c in "[{":
            depth += 1
            if depth > MAX_DEPTH:
                return True
        elif c in "]}":
            depth -= 1
    return False


def parse(data):
    if b"\0" in data:
        bad("a NUL byte")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        bad("not UTF-8")
    if _too_deep(text):
        bad("nested too deep")
    try:
        obj = json.loads(text, object_pairs_hook=_pairs, parse_constant=_constant, parse_float=_float)
    except (ValueError, RecursionError):
        bad("not JSON")
    if not isinstance(obj, dict):
        bad("not a JSON object")
    return obj


# --- fields ------------------------------------------------------------------

def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _is_edits(v):
    return isinstance(v, list) and len(v) > 0 and all(isinstance(e, dict) for e in v)


STR = ("a string", lambda v: isinstance(v, str))
PATH = ("a non-empty string", lambda v: isinstance(v, str) and v != "")
INT = ("an integer", _is_int)
NUM = ("a number", _is_num)
BOOL = ("a boolean", lambda v: isinstance(v, bool))
MODE = ("sync or async", lambda v: isinstance(v, str) and v in ("sync", "async"))
EDITS = ("a non-empty list of objects", _is_edits)

# (spellings, type, required); "one of" fields list every spelling.
SHELL = [(("command",), STR, True), (("description",), STR, False), (("timeout",), INT, False),
         (("run_in_background",), BOOL, False), (("mode",), MODE, False), (("shellId",), STR, False),
         (("initial_wait",), NUM, False)]
WRITE = [(("file_path", "path"), PATH, True), (("content", "file_text"), STR, True)]
EDIT = [(("file_path", "path"), PATH, True), (("old_string", "old_str"), STR, True),
        (("new_string", "new_str"), STR, True), (("replace_all",), BOOL, False), (("command",), STR, False)]
MULTIEDIT = [(("file_path",), PATH, True), (("edits",), EDITS, True)]
ONE_EDIT = [(("old_string",), STR, True), (("new_string",), STR, True), (("replace_all",), BOOL, False)]
NOTEBOOK = [(("notebook_path",), PATH, True), (("new_source",), STR, True), (("cell_id",), STR, False),
            (("cell_type",), STR, False), (("edit_mode",), STR, False)]
INPUT = [(("shellId",), STR, True), (("input",), STR, True), (("delay",), NUM, False)]


def fields(obj, spec, where):
    """Check obj against spec; the value of each listed field, by its first
    spelling (None when an optional one is absent)."""
    if not isinstance(obj, dict):
        bad("%s is not an object" % where)
    known = set()
    got = {}
    for names, (desc, ok), required in spec:
        known.update(names)
        present = [n for n in names if n in obj]
        if len(present) > 1:
            bad("both %s" % " and ".join(names))
        if not present:
            if required:
                bad("no %s" % "/".join(names))
            got[names[0]] = None
            continue
        if not ok(obj[present[0]]):
            bad("%s is not %s" % (present[0], desc))
        got[names[0]] = obj[present[0]]
    for k, v in obj.items():
        if k not in known and isinstance(v, (dict, list)):
            bad("an unlisted field in %s that isn't a plain value" % where)
    return got


# --- patches (Copilot's apply_patch, and edit given a string) ---------------

_HEADS = (("*** Add File: ", "add"), ("*** Update File: ", "update"), ("*** Delete File: ", "delete"))
_MOVE = "*** Move to: "


def _target(t):
    if t == "" or t != t.strip() or any(ord(c) < 0x20 or 0x7F <= ord(c) <= 0x9F for c in t):
        bad("patch: a file path that is empty, padded or holds a control character")
    return t


def patch_targets(p):  # noqa: C901, PLR0912 (docs/adr.md, 17)
    """Every Add, Update and Delete path and every Move destination of a
    patch, which must follow the grammar exactly."""
    ended = p.endswith("\n")
    lines = (p[:-1] if ended else p).split("\n")
    for i, line in enumerate(lines):
        if line.endswith("\r") and (ended or i < len(lines) - 1):
            lines[i] = line[:-1]
    if any("\r" in line for line in lines):
        bad("patch: a stray carriage return")
    if len(lines) < 2 or lines[0] != "*** Begin Patch" or lines[-1] != "*** End Patch":
        bad("patch: not *** Begin Patch ... *** End Patch")
    targets = []
    kind = None
    after_update = False
    for line in lines[1:-1]:
        head = [k for h, k in _HEADS if line.startswith(h)]
        if head:
            kind = head[0]
            targets.append(_target(line.split(": ", 1)[1]))
            after_update = kind == "update"
            continue
        if line.startswith(_MOVE):
            if not after_update:
                bad("patch: a Move that doesn't follow an Update header")
            targets.append(_target(line[len(_MOVE):]))
            after_update = False
            continue
        after_update = False
        if line == "*** End of File":
            if kind != "update":
                bad("patch: End of File outside an Update section")
            continue
        if kind is None:
            bad("patch: a line before the first section")
        if kind == "delete":
            bad("patch: a Delete section with a body")
        if kind == "add":
            ok = line.startswith("+")
        else:
            ok = line == "" or line[0] in "+ -" or line.startswith("@@")
        if not ok:
            bad("patch: a line its section doesn't allow")
    if not targets:
        bad("patch: no file sections")
    return targets


# --- relevance ---------------------------------------------------------------

_CONT = re.compile("[\\\\`^]\r?\n")
_DROP = re.compile("[\"'`^\\\\\u2018-\u201e]")
_DASH = {0x2013: "-", 0x2014: "-", 0x2015: "-"}
_HELP = re.compile(r"proton-drive( [a-z][a-z-]*)? (--help|-h)")
_HELP_FS = re.compile(r"proton-drive (filesystem|fs) (list|info|size|download) (--help|-h)")


def norm(s):
    """Normalisation N: continuations, dashes, quotes and escapes, case."""
    return _DROP.sub("", _CONT.sub("", s).translate(_DASH)).lower()


def mentions(s):
    return CLI in s or CLI in norm(s)


def strings(v):
    """Every string in a JSON value, keys included."""
    stack = [v]
    while stack:
        x = stack.pop()
        if isinstance(x, str):
            yield x
        elif isinstance(x, dict):
            for k, y in x.items():
                yield k
                stack.append(y)
        elif isinstance(x, list):
            stack.extend(x)


def allowed_cli(command):
    c = command.strip(" \t\n\r\f\v")
    return c == "proton-drive version" or bool(_HELP.fullmatch(c) or _HELP_FS.fullmatch(c))


def is_markdown(path):
    return path.lower().endswith((".md", ".markdown"))


# --- guard -------------------------------------------------------------------

SHELLS = ("bash", "powershell", "monitor")
INPUTS = ("write_bash", "write_powershell")
WRITES = ("write", "create", "edit", "str_replace_editor", "apply_patch", "multiedit", "notebookedit")


# Where a deny sends the agent. No path: a path would send the model to WSL's
# bash from PowerShell on Windows, and to a wiki guard's refusal in a wiki.
VIA = "the proton:drive skill's {drive} call from the session header"


def _one(obj, names):
    present = [n for n in names if n in obj]
    if len(present) != 1:
        bad("not exactly one of %s" % "/".join(names))
    return obj[present[0]]


def check(data):  # noqa: C901, PLR0912 (docs/adr.md, 17)
    """Raise Deny, or return for a pass."""
    obj = parse(data)
    name = _one(obj, ("tool_name", "toolName"))
    if not isinstance(name, str) or name == "":
        bad("the tool name is not a non-empty string")
    args = _one(obj, ("tool_input", "toolArgs"))
    if "hook_event_name" in obj and obj["hook_event_name"] not in ("PreToolUse", "preToolUse"):
        bad("hook_event_name is not PreToolUse")
    tool = name.casefold()
    if tool in SHELLS:
        command = fields(args, SHELL, "the tool input")["command"]
        if mentions(command) and not allowed_cli(command):
            raise Deny("the proton-drive CLI can write to Proton Drive, so the agent may not run it. Read through the "
                       "proton plugin's reader instead: %s. Only 'proton-drive version' and help for a group or a read "
                       "command may run directly." % VIA)
        return
    if tool in INPUTS:
        fields(args, INPUT, "the tool input")
        if any(mentions(s) for s in strings(args)):
            raise Deny("this would send input that mentions proton-drive to a running shell. The proton-drive CLI can "
                       "write to Proton Drive, so the agent may not run it; read through the proton plugin's reader "
                       "instead: %s." % VIA)
        return
    if tool not in WRITES:
        raise Deny("the tool %s isn't one the proton guard knows; refusing it (fail closed)." % json.dumps(name[:64]))
    if tool == "apply_patch" or (tool == "edit" and isinstance(args, str)):
        if not isinstance(args, str):
            bad("apply_patch input is not a patch")
        targets = patch_targets(args)
    elif tool in ("write", "create"):
        targets = [fields(args, WRITE, "the tool input")["file_path"]]
    elif tool in ("edit", "str_replace_editor"):
        targets = [fields(args, EDIT, "the tool input")["file_path"]]
    elif tool == "multiedit":
        got = fields(args, MULTIEDIT, "the tool input")
        for e in got["edits"]:
            fields(e, ONE_EDIT, "an edit")
        targets = [got["file_path"]]
    else:
        targets = [fields(args, NOTEBOOK, "the tool input")["notebook_path"]]
    if all(is_markdown(t) for t in targets):
        return
    if any(mentions(s) for s in strings(obj)):
        raise Deny("this would write a file (not Markdown) that mentions proton-drive. A script calling the CLI is a "
                   "way around the read-only reader; read through the reader instead: %s." % VIA)


def decide(data, version=sys.version_info):
    """The deny reason for a PreToolUse payload (bytes), or None to pass."""
    if tuple(version[:2]) < NEEDS:
        return ("proton guard: the proton hook needs Python 3.9 or later and runs on %d.%d, so it refuses every "
                "shell and file-edit call. See the proton README, Prerequisites and Recovery." % tuple(version[:2]))
    try:
        check(data)
    except Deny as e:
        return "proton guard: %s" % e
    return None


def deny_line(reason):
    return json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                              "permissionDecisionReason": reason}}, ensure_ascii=True) + "\n"


# --- session-start -----------------------------------------------------------

_QUOTES = re.compile("[\"'\u2018-\u201f\x00-\x1f\x7f-\x9f]")


def header_text(windows, root, version):
    """The session header (both clients) for a plugin at root (forward
    slashes): a call line per shell the agent may call the reader from, or
    "no command offered" for every shell."""
    if tuple(version[:2]) < NEEDS:
        reason = "the proton hook's Python is %d.%d and it needs 3.9 or later" % tuple(version[:2])
    elif _QUOTES.search(root):
        reason = "the plugin's folder path holds a quote or a control character"
    elif windows and not re.match("[A-Za-z]:/", root):
        reason = "the plugin's folder isn't on a drive-letter path"
    else:
        lines = [LABEL, "Load the proton:drive skill before the first reader call; it says how to use the lines below.",
                 "Run the reader from bash as: bash '%s/scripts/drive.sh'" % root]
        if windows:
            lines.append("That line is for a bash tool (Claude Code's Bash tool, Git Bash); never run it from PowerShell.")
        lines += ["The skill writes this call as {drive}.",
                  "Quoting: bash; put every argument in single quotes, and write a ' inside one as '\\''."]
        if windows:
            lines.append("PowerShell: no command offered (the reader isn't available from PowerShell yet; use the bash "
                         "line in Claude Code, or the proton MCP tools where the session has them).")
        return "\n".join(lines)
    return ("%s no command offered: %s. Don't run the reader in this session; see the proton README "
            "\"%s\"." % (LABEL, reason, README_SECTION))


def header_line(text):
    return json.dumps({"additionalContext": text}, ensure_ascii=True) + "\n"


# --- main --------------------------------------------------------------------

def main(argv):
    if len(argv) != 2 or argv[1] not in ("guard", "session-start"):
        sys.stderr.write("hook.py: usage: hook.py guard|session-start\n")
        return 2
    if argv[1] == "guard":
        reason = decide(sys.stdin.buffer.read())
        out = "" if reason is None else deny_line(reason)
    else:
        try:
            sys.stdin.buffer.read()
        except Exception:  # noqa: BLE001 - the payload isn't needed
            pass
        out = header_line(header_text(os.name == "nt", plugin_root(__file__), sys.version_info))
    if out:
        sys.stdout.buffer.write(out.encode("ascii"))
        sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
