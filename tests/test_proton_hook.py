"""hook.py, the proton plugin's guard and session header, in process
(its functions, imported by path), plus a few runs of `python hook.py` for
the real stdout framing. The hook lines that start it (hooks.json, guard.sh,
the pwsh line) and the matcher are tested with them, not here.

Every deny this file produces is checked against grammar G (plan 4.3), the
hook lines' stdout check, implemented here as its one anchored regex."""

import importlib.util
import json
import os
import re
import subprocess
import sys

import pytest
from conftest import PLUGIN_P, TESTS, case

HOOK = PLUGIN_P + "/scripts/hook.py"
_spec = importlib.util.spec_from_file_location("proton_hook", HOOK)
hook = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hook)

CLIENTS = TESTS / "proton" / "clients"

# --- grammar G ----------------------------------------------------------------

DENY_PREFIX = ('{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", '
               '"permissionDecisionReason": "proton guard: ')
HEADER_PREFIX = '{"additionalContext": "Proton Drive reader (proton plugin):'
_S = r'([ !#-\[\]-~]|\\["\\/bfnrt]|\\u[0-9A-Fa-f]{4})*'
G_DENY = re.compile("^" + re.escape(DENY_PREFIX) + _S + re.escape('"}}') + "$")
G_HEADER = re.compile("^" + re.escape(HEADER_PREFIX) + _S + re.escape('"}') + "$")


def g_line(out, g):
    """out (str) is exactly one G line plus LF; the line, parsed."""
    assert out.endswith("\n") and "\n" not in out[:-1], repr(out)
    line = out[:-1]
    assert g.fullmatch(line), line
    return json.loads(line)


def test_g_regex_corpus():
    """G itself: the shapes it must accept and reject (so the checks below
    aren't vacuous)."""
    ok = [r'a', r'\"', r'\\', r'\/', r'\b\f\n\r\t', r'\u00e6', r'[x] {y}.']
    no = ['"', '\\', r'\u12\"34', r'\uZZZZ', '\t', '\u00e6', 'x\\']  # the last: a trailing \" eating the closing quote
    for s in ok:
        assert G_DENY.fullmatch(DENY_PREFIX + s + '"}}'), s
    for s in no:
        assert not G_DENY.fullmatch(DENY_PREFIX + s + '"}}'), s
    assert not G_DENY.fullmatch(DENY_PREFIX + 'a"}}\n')


# --- running the guard ----------------------------------------------------------

def guard(data, **kw):
    """"pass" or "deny"; every deny's line must match G."""
    if isinstance(data, (dict, list)):
        data = json.dumps(data)
    if isinstance(data, str):
        data = data.encode("utf-8")
    reason = hook.decide(data, **kw)
    if reason is None:
        return "pass"
    got = g_line(hook.deny_line(reason), G_DENY)
    assert got["hookSpecificOutput"]["permissionDecisionReason"] == reason
    return "deny"


def reason(data):
    r = hook.decide(json.dumps(data).encode() if isinstance(data, dict) else data.encode())
    assert r is not None
    return r


def claude(tool, args, **extra):
    d = {"session_id": "t", "hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": args}
    d.update(extra)
    return d


def copilot(tool, args, **extra):
    d = {"timestamp": 1765000000000, "cwd": "/home/user/project", "toolName": tool, "toolArgs": args}
    d.update(extra)
    return d


# --- the kept cases (from test_guard.py), as decisions ---------------------------

def bashj(cmd, tool="Bash"):
    return ('{"session_id":"t","hook_event_name":"PreToolUse","tool_name":"%s","tool_input":{"command":"%s",'
            '"description":"x"},"tool_use_id":"x"}' % (tool, cmd))


def writej(tool, path, content):
    return ('{"session_id":"t","hook_event_name":"PreToolUse","tool_name":"%s","tool_input":{"file_path":"%s",'
            '"content":"%s"},"tool_use_id":"x"}' % (tool, path, content))


KEPT = [
    case("hook/pass-unrelated", "pass", bashj("ls -la")),
    case("hook/pass-reader", "pass", bashj(r'bash \"%s/scripts/drive.sh\" list \"/my-files/x\" --root \"/my-files\"' % PLUGIN_P)),
    case("hook/pass-version", "pass", bashj("proton-drive version")),
    case("hook/pass-help", "pass", bashj("proton-drive filesystem download --help")),
    case("hook/pass-help-group", "pass", bashj("proton-drive sharing --help")),
    case("hook/pass-help-fs-short", "pass", bashj("proton-drive fs list -h")),
    case("hook/block-help-write-cmd", "deny", bashj("proton-drive filesystem empty-trash --help")),
    case("hook/block-help-sharing-cmd", "deny", bashj("proton-drive sharing invite --help")),
    case("hook/pass-sources-proton-files", "pass", bashj("bash /x/plugins/wiki/scripts/sources.sh contract proton-files")),
    case("hook/block-sources-proton-drive", "deny", bashj("bash /x/plugins/wiki/scripts/sources.sh contract proton-drive")),
    case("hook/block-sources-proton-drive-q", "deny", bashj(r'bash \"/x/plugins/wiki/scripts/sources.sh\" settings proton-drive --key proton')),
    case("hook/pass-help-top", "pass", bashj(r"  proton-drive --help\n")),
    case("hook/pass-mention-desc", "pass", '{"tool_name":"Bash","tool_input":{"command":"ls","description":"check proton-drive"}}'),
    case("hook/pass-markdown", "pass", writej("Write", "/home/u/notes.md", "use proton-drive")),
    case("hook/block-direct", "deny", bashj("proton-drive filesystem list /")),
    case("hook/block-trash", "deny", bashj("proton-drive fs trash /my-files/x")),
    case("hook/block-bare", "deny", bashj("proton-drive")),
    case("hook/block-upper", "deny", bashj("Proton-Drive fs up a /my-files")),
    case("hook/block-path", "deny", bashj("~/.local/bin/proton-drive fs delete /x")),
    case("hook/block-sh-c", "deny", bashj("sh -c 'proton-drive fs trash /x'")),
    case("hook/block-subst", "deny", bashj("echo $(proton-drive fs list /)")),
    case("hook/block-env", "deny", bashj("env proton-drive fs list /")),
    case("hook/block-timeout", "deny", bashj("timeout 5 proton-drive fs list /")),
    case("hook/block-help-then-write", "deny", bashj("proton-drive --help; proton-drive fs trash /x")),
    case("hook/block-help-with-write", "deny", bashj("proton-drive fs trash /x --help")),
    case("hook/block-grep", "deny", bashj("grep -r proton-drive .")),
    case("hook/block-powershell", "deny", bashj(r"& C:\\\\Users\\\\u\\\\proton-drive.exe fs list /", "PowerShell")),
    case("hook/block-write-script", "deny", writej("Write", "/home/u/x.sh", r"#!/bin/sh\nproton-drive fs trash /x\n")),
    case("hook/block-edit-script", "deny", r'{"tool_name":"Edit","tool_input":{"file_path":"/home/u/x.py","old_string":"a",'
                                           r'"new_string":"os.system(\"proton-drive fs up\")"}}'),
    case("hook/block-multiedit", "deny", '{"tool_name":"MultiEdit","tool_input":{"file_path":"/home/u/x.sh",'
                                         '"edits":[{"old_string":"a","new_string":"proton-drive"}]}}'),
    case("hook/block-unreadable", "deny", "proton-drive"),
]

# Claude's tools under Copilot's names and fields (MultiEdit has none).
_TO_COPILOT = {"Bash": ("bash", {}), "PowerShell": ("powershell", {}),
               "Write": ("create", {"file_path": "path", "content": "file_text"}),
               "Edit": ("edit", {"file_path": "path", "old_string": "old_str", "new_string": "new_str"})}


def to_copilot(raw):
    obj = json.loads(raw)
    name, ren = _TO_COPILOT[obj["tool_name"]]
    return copilot(name, {ren.get(k, k): v for k, v in obj["tool_input"].items()})


@pytest.mark.parametrize("want,data", KEPT)
def test_guard_kept(want, data):
    assert guard(data) == want
    try:
        obj = json.loads(data)
    except ValueError:
        return
    if obj["tool_name"] in _TO_COPILOT:
        assert guard(to_copilot(data)) == want


LAUNCHER_CALL = "bash '/x/scripts/drive.sh' list %s --root '/'"


@pytest.mark.parametrize("want,arg", [
    case("hook/launcher-arg-proton-drive", "deny", "'/my-files/proton-drive-notes'"),
    case("hook/launcher-arg-plain", "pass", "'/my-files/notes'"),
])
def test_launcher_call_argument(want, arg):
    """A wiki calls the launcher by path (plan A1.2): the guard refuses the
    call when an argument holds proton-drive (rule 6), and passes it
    otherwise."""
    cmd = LAUNCHER_CALL % arg
    assert guard(claude("Bash", {"command": cmd})) == want
    assert guard(copilot("bash", {"command": cmd})) == want


def test_drive_ops_are_command_words():
    """Every drive.py command word fits `[a-z][a-z0-9-]*`, so a wiki can name
    it as a `plugin:<command>` item (plan A1.2)."""
    spec = importlib.util.spec_from_file_location("proton_drive_ops", PLUGIN_P + "/scripts/drive.py")
    drive = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(drive)
    assert drive.OPS
    for op in drive.OPS:
        assert re.fullmatch("[a-z][a-z0-9-]*", op), op


def test_read_not_dispatched():
    """The former guard/pass-read: Read isn't in the PreToolUse matcher, so it
    is never sent and runs, as before (the matcher is tested with hooks.json).
    Sent anyway, hook.py denies it like any unknown name."""
    assert guard('{"tool_name":"Read","tool_input":{"file_path":"/x/proton-drive/read.sh"}}') == "deny"


# --- the messages ------------------------------------------------------------

# The denies point to the skill's {drive} from the session header and name no
# path (plan A1.4): a path would send the model to WSL's bash from PowerShell,
# or to a wiki guard's refusal in a wiki.
VIA = "the proton:drive skill's {drive} call from the session header"
CLI_MSG = ("proton guard: the proton-drive CLI can write to Proton Drive, so the agent may not run it. Read through the "
           "proton plugin's reader instead: %s. Only 'proton-drive version' and help for a group or a read command may "
           "run directly." % VIA)
WRITE_MSG = ("proton guard: this would write a file (not Markdown) that mentions proton-drive. A script calling the CLI "
             "is a way around the read-only reader; read through the reader instead: %s." % VIA)
INPUT_MSG = ("proton guard: this would send input that mentions proton-drive to a running shell. The proton-drive CLI "
             "can write to Proton Drive, so the agent may not run it; read through the proton plugin's reader instead: "
             "%s." % VIA)
GM_CLI = bashj("proton-drive fs list /")
GM_WRITE = writej("Write", "/home/u/x.sh", "proton-drive fs trash /x")
GM_INPUT = json.dumps(copilot("write_bash", {"shellId": "s1", "input": "proton-drive fs list /\n"}))


@pytest.mark.parametrize("data,want", [
    case("hook/msg-cli", GM_CLI, CLI_MSG),
    case("hook/msg-write", GM_WRITE, WRITE_MSG),
    case("hook/msg-input", GM_INPUT, INPUT_MSG),
])
def test_guard_message(data, want):
    assert hook.decide(data.encode()) == want
    assert "Claude" not in want and "/" not in want and "drive.sh" not in want and "{drive}" in want


def test_guard_message_ignores_env(monkeypatch):
    """No root from the environment reaches a deny (the former per-root cases)."""
    for k, v in (("CLAUDE_PLUGIN_ROOT", "/home/u/src/aitchbar-ai-tools/plugins/proton"),
                 ("COPILOT_PLUGIN_ROOT", "C:\\src\\aitchbar-ai-tools\\plugins\\proton")):
        monkeypatch.setenv(k, v)
    assert hook.decide(GM_CLI.encode()) == CLI_MSG


# --- both clients' fixtures -----------------------------------------------------

FIXTURES = sorted(p.name for p in CLIENTS.glob("*.json"))


def _fixture(name):
    with open(str(CLIENTS / name), encoding="utf-8") as f:
        return json.load(f)


def _args_key(obj):
    return "tool_input" if "tool_input" in obj else "toolArgs"


def test_fixtures_cover_every_tool():
    names = {(n.split("-", 1)[0], _fixture(n).get("tool_name") or _fixture(n).get("toolName")) for n in FIXTURES}
    assert names == {("claude", t) for t in ("Bash", "PowerShell", "Monitor", "Write", "Edit", "MultiEdit", "NotebookEdit")} | {
        ("copilot", t) for t in ("bash", "powershell", "create", "edit", "str_replace_editor", "apply_patch",
                                 "write_bash", "write_powershell")}


@pytest.mark.parametrize("name", FIXTURES)
def test_fixture(name):
    """An ordinary call passes; the same call made relevant is denied: a shell
    command or shell input running the CLI, a non-Markdown write whose payload
    names it (here its cwd: under a folder named proton-drive...). Folders
    named proton or Proton Drive don't count."""
    obj = _fixture(name)
    tool = (obj.get("tool_name") or obj.get("toolName")).casefold()
    k = _args_key(obj)
    assert guard(obj) == "pass"
    for cwd in ("/x/proton", "C:\\x\\Proton Drive"):
        assert guard(dict(obj, cwd=cwd)) == "pass"
    if tool in ("bash", "powershell", "monitor"):
        assert guard(dict(obj, cwd="/x/proton-drive-notes")) == "pass"
        assert guard(dict(obj, **{k: dict(obj[k], command="proton-drive fs list /")})) == "deny"
    elif tool in ("write_bash", "write_powershell"):
        assert guard(dict(obj, **{k: dict(obj[k], input="proton-drive fs list /\n")})) == "deny"
    else:
        assert guard(dict(obj, cwd="/x/proton-drive-notes")) == "deny"


# --- new guard cases, both spellings -------------------------------------------

def patch(*body):
    return "\n".join(("*** Begin Patch",) + body + ("*** End Patch",)) + "\n"


MD_PATCH = patch("*** Add File: /home/u/notes.md", "+use proton-drive")
MIXED_PATCH = patch("*** Add File: /home/u/notes.md", "+use proton-drive", "*** Update File: /home/u/run.sh", "@@",
                    "-echo a", "+echo b")
MOVE_MARKED = patch("*** Update File: /home/u/a.md", "*** Move to: /home/u/a.ps1", "@@", "-text", "+proton-drive fs trash /x")
MOVE_ONLY = patch("*** Update File: /home/u/a.md", "*** Move to: /home/u/a.ps1")
DELETE_SH = patch("*** Delete File: /home/u/proton-drive-sync.sh")
DELETE_PLAIN = patch("*** Delete File: /home/u/run.sh")


@pytest.mark.parametrize("want,data", [
    case("hook/pass-markdown-path", "pass", copilot("create", {"path": "/home/u/notes.md", "file_text": "use proton-drive"})),
    case("hook/pass-markdown-upper", "pass", copilot("create", {"path": "/home/u/NOTES.MARKDOWN", "file_text": "proton-drive"})),
    case("hook/pass-markdown-edit-path", "pass", copilot("edit", {"path": "/home/u/n.md", "old_str": "a", "new_str": "proton-drive"})),
    case("hook/block-create-script", "deny", copilot("create", {"path": "/home/u/x.ps1", "file_text": "proton-drive fs trash /x"})),
    case("hook/block-str-replace", "deny", copilot("str_replace_editor", {"command": "str_replace", "path": "/home/u/x.sh",
                                                                         "old_str": "a", "new_str": "proton-drive"})),
    case("hook/block-notebook", "deny", claude("NotebookEdit", {"notebook_path": "/home/u/n.ipynb",
                                                                 "new_source": "!proton-drive fs list /"})),
    case("hook/pass-patch-md", "pass", copilot("apply_patch", MD_PATCH)),
    case("hook/block-patch-md-sh", "deny", copilot("apply_patch", MIXED_PATCH)),
    case("hook/block-edit-patch-md-sh", "deny", copilot("edit", MIXED_PATCH)),
    case("hook/block-move-md-ps1", "deny", copilot("apply_patch", MOVE_MARKED)),
    case("hook/pass-move-rename-only", "pass", copilot("apply_patch", MOVE_ONLY)),  # the recorded limit
    case("hook/block-delete-sh", "deny", copilot("apply_patch", DELETE_SH)),
    case("hook/pass-delete-sh-plain", "pass", copilot("apply_patch", DELETE_PLAIN)),
    case("hook/pass-name-case", "pass", copilot("BASH", {"command": "ls"})),
    case("hook/block-name-case", "deny", claude("bash", {"command": "proton-drive fs list /"})),
    case("hook/block-monitor", "deny", claude("Monitor", {"command": "proton-drive fs list / --watch"})),
])
def test_guard_new(want, data):
    assert guard(data) == want


ALLOWED = ["proton-drive version", "proton-drive --help", "proton-drive -h", "proton-drive sharing --help",
           "proton-drive fs --help", "proton-drive filesystem list --help", "proton-drive fs download -h",
           "proton-drive fs info --help", "proton-drive filesystem size -h", "\n proton-drive version \t"]


@pytest.mark.parametrize("cmd", ALLOWED)
@pytest.mark.parametrize("make", [lambda c: claude("Bash", {"command": c}), lambda c: claude("PowerShell", {"command": c}),
                                  lambda c: copilot("bash", {"command": c}), lambda c: copilot("powershell", {"command": c})],
                         ids=["Bash", "PowerShell", "bash", "powershell"])
def test_allowed_forms(cmd, make):
    assert guard(make(cmd)) == "pass"


SPELLINGS = ['"proton-drive" fs list /', "'proton-drive' fs list /", 'proton-d"r"ive fs list /', "proton''-drive fs list /",
             "proton^-drive fs list /", "proton`-drive fs list /", "proton-dri\\\nve fs list /", "proton-dri`\r\nve fs list /",
             "proton-dri^\nve fs list /", "proton\u2013drive fs list /", "proton\u2014drive fs list /", "proton\u2015drive fs list /",
             "proton\u2018-\u2019drive fs list /", "\u201cproton-drive\u201d fs list /", "PROTON-DRIVE fs list /",
             "proton-drive.exe fs list /", "& proton-drive.cmd fs list /", "proton-drive.ps1 fs list /",
             "cmd /c proton-drive fs list /", "Proton-Drive version", "proton-drive  version", "proton-drive version; ls",
             "proton-drive version\nproton-drive fs trash /x", "proton-drive fs list --help /"]


@pytest.mark.parametrize("cmd", SPELLINGS)
def test_spellings_denied(cmd):
    assert guard(claude("Bash", {"command": cmd})) == "deny"
    assert guard(copilot("powershell", {"command": cmd})) == "deny"


@pytest.mark.parametrize("tool", ["write_bash", "write_powershell", "WRITE_BASH"])
@pytest.mark.parametrize("args", [{"shellId": "s1", "input": "proton-drive fs list /\n"},
                                  {"shellId": "s1", "input": "proton-drive version"},
                                  {"shellId": "s1", "input": "'proton'-'drive' fs list /"},
                                  {"shellId": "proton-drive", "input": "y"},
                                  {"shellId": "s1", "input": "y", "note": "proton-drive"}])
def test_shell_input_denied(tool, args):
    assert guard(copilot(tool, args)) == "deny"
    assert guard(copilot(tool, {"shellId": "s1", "input": "y\n"})) == "pass"


@pytest.mark.parametrize("name", ["Read", "Glob", "Grep", "view", "Task", "web_fetch", "NotebookRead", "bash2",
                                  "apply-patch", "write bash"])
def test_unknown_names_denied(name):
    r = reason(copilot(name, {"command": "ls"}))
    assert "isn't one the proton guard knows" in r


def test_old_python():
    """Run by an interpreter older than 3.9 (the pwsh line's py -3 has no
    probe), the guard refuses everything and points to the README."""
    data = json.dumps(claude("Bash", {"command": "ls"})).encode()
    r = hook.decide(data, version=(3, 8, 10))
    assert r == ("proton guard: the proton hook needs Python 3.9 or later and runs on 3.8, so it refuses every shell and "
                 "file-edit call. See the proton README, Prerequisites and Recovery.")
    g_line(hook.deny_line(r), G_DENY)
    assert hook.decide(data, version=(3, 9, 0)) is None


# --- malformed payloads: no CLI mention, each paired with a passing control ----

def _raw(s):
    return s.encode("utf-8")


OK_BASH = '{"tool_name":"Bash","tool_input":{"command":"ls","x":1}}'

RAW = [  # (id, malformed bytes, control bytes)
    ("nul-inside", b'{"tool_name":"Bash",\0"tool_input":{"command":"ls"}}', _raw(OK_BASH)),
    ("nul-in-string", b'{"tool_name":"Bash","tool_input":{"command":"ls\0"}}', _raw(OK_BASH)),
    ("nul-after", _raw(OK_BASH) + b"\0", _raw(OK_BASH)),
    ("bad-utf8", b'{"tool_name":"Bash","tool_input":{"command":"ls \xff"}}', _raw('{"tool_name":"Bash","tool_input":{"command":"ls \u00e6"}}')),
    ("surrogate-utf8", b'{"tool_name":"Bash","tool_input":{"command":"ls \xed\xa0\x80"}}', _raw(OK_BASH)),
    ("not-json", b'{"tool_name":"Bash",', _raw(OK_BASH)),
    ("empty", b"", _raw(OK_BASH)),
    ("array", _raw("[%s]" % OK_BASH), _raw(OK_BASH)),
    ("string", b'"ls"', _raw(OK_BASH)),
    ("null", b"null", _raw(OK_BASH)),
    ("number", b"1", _raw(OK_BASH)),
    ("dup-top", _raw('{"tool_name":"Bash","tool_name":"Bash","tool_input":{"command":"ls"}}'), _raw(OK_BASH)),
    ("dup-nested", _raw('{"tool_name":"Bash","tool_input":{"command":"ls","command":"ls"}}'), _raw(OK_BASH)),
    ("dup-deep", _raw('{"tool_name":"Bash","tool_input":{"command":"ls","x":"a"},"meta":[{"a":1,"a":2}]}'),
     _raw('{"tool_name":"Bash","tool_input":{"command":"ls","x":"a"},"meta":[{"a":1,"b":2}]}')),
    ("nan", _raw('{"tool_name":"Bash","tool_input":{"command":"ls","x":NaN}}'), _raw(OK_BASH)),
    ("infinity", _raw('{"tool_name":"Bash","tool_input":{"command":"ls","x":Infinity}}'), _raw(OK_BASH)),
    ("minus-infinity", _raw('{"tool_name":"Bash","tool_input":{"command":"ls","x":-Infinity}}'), _raw(OK_BASH)),
    ("overflow", _raw('{"tool_name":"Bash","tool_input":{"command":"ls","x":1e999}}'),
     _raw('{"tool_name":"Bash","tool_input":{"command":"ls","x":1e9}}')),
    ("deep", _raw('{"tool_name":"Bash","tool_input":{"command":"ls"},"x":' + "[" * 100000 + "]" * 100000 + "}"),
     _raw('{"tool_name":"Bash","tool_input":{"command":"ls"},"x":' + "[" * 50 + "]" * 50 + "}")),
    ("both-names", _raw('{"tool_name":"Bash","toolName":"bash","tool_input":{"command":"ls"}}'), _raw(OK_BASH)),
    ("no-name", _raw('{"tool_input":{"command":"ls"}}'), _raw(OK_BASH)),
    ("empty-name", _raw('{"tool_name":"","tool_input":{"command":"ls"}}'), _raw(OK_BASH)),
    ("name-not-string", _raw('{"toolName":1,"toolArgs":{"command":"ls"}}'), _raw('{"toolName":"bash","toolArgs":{"command":"ls"}}')),
    ("both-inputs", _raw('{"toolName":"bash","toolArgs":{"command":"ls"},"tool_input":{"command":"ls"}}'),
     _raw('{"toolName":"bash","toolArgs":{"command":"ls"}}')),
    ("no-input", _raw('{"tool_name":"Bash"}'), _raw(OK_BASH)),
    ("event", _raw('{"hook_event_name":"PostToolUse","tool_name":"Bash","tool_input":{"command":"ls"}}'),
     _raw('{"hook_event_name":"preToolUse","tool_name":"Bash","tool_input":{"command":"ls"}}')),
    ("input-string", _raw('{"tool_name":"Bash","tool_input":"ls"}'), _raw(OK_BASH)),
    ("input-null", _raw('{"tool_name":"Write","tool_input":null}'), _raw('{"tool_name":"Write","tool_input":{"file_path":"/h/a.txt","content":""}}')),
    ("patch-object", _raw('{"toolName":"apply_patch","toolArgs":{"patch":"x"}}'),
     _raw('{"toolName":"apply_patch","toolArgs":"*** Begin Patch\\n*** Delete File: /h/a.txt\\n*** End Patch"}')),
]


@pytest.mark.parametrize("bad,control", [case("malformed/" + i, b, c) for i, b, c in RAW])
def test_malformed_raw(bad, control):
    assert b"proton-drive" not in bad
    assert guard(bad) == "deny"
    assert guard(control) == "pass"


def test_depth_limit():
    """The nesting limit is the hook's own, not the Python's recursion limit;
    brackets inside strings don't count."""
    def nested(n):
        return _raw('{"tool_name":"Bash","tool_input":{"command":"ls"},"x":' + "[" * (n - 1) + "]" * (n - 1) + "}")
    assert guard(nested(100)) == "pass"
    assert guard(nested(101)) == "deny"
    assert guard(_raw('{"tool_name":"Bash","tool_input":{"command":"echo \\"' + "[" * 500 + '"}}')) == "pass"


# The plan's field table, per tool: (spellings, kind, required). Each base is
# a well-formed call with every field present; each case breaks one thing.
SHELL = [(("command",), "str", 1), (("description",), "str", 0), (("timeout",), "int", 0),
         (("run_in_background",), "bool", 0), (("mode",), "mode", 0), (("shellId",), "str", 0), (("initial_wait",), "num", 0)]
SHELL_ARGS = {"command": "ls", "description": "d", "timeout": 1000, "run_in_background": False, "mode": "sync",
              "shellId": "s1", "initial_wait": 5.5}
WRITE = [(("file_path", "path"), "path", 1), (("content", "file_text"), "str", 1)]
EDIT = [(("file_path", "path"), "path", 1), (("old_string", "old_str"), "str", 1), (("new_string", "new_str"), "str", 1),
        (("replace_all",), "bool", 0), (("command",), "str", 0)]
MULTI = [(("file_path",), "path", 1), (("edits",), "edits", 1)]
NOTE = [(("notebook_path",), "path", 1), (("new_source",), "str", 1), (("cell_id",), "str", 0), (("cell_type",), "str", 0),
        (("edit_mode",), "str", 0)]
INPUT = [(("shellId",), "str", 1), (("input",), "str", 1), (("delay",), "num", 0)]

ROWS = [
    ("Bash", SHELL, SHELL_ARGS), ("powershell", SHELL, SHELL_ARGS), ("Monitor", SHELL, SHELL_ARGS),
    ("Write", WRITE, {"file_path": "/home/u/a.txt", "content": "x"}),
    ("create", WRITE, {"path": "/home/u/a.txt", "file_text": "x"}),
    ("Edit", EDIT, {"file_path": "/home/u/a.txt", "old_string": "a", "new_string": "b", "replace_all": True}),
    ("edit", EDIT, {"path": "/home/u/a.txt", "old_str": "a", "new_str": "b", "command": "str_replace"}),
    ("str_replace_editor", EDIT, {"path": "/home/u/a.txt", "old_str": "a", "new_str": "b", "command": "str_replace",
                                  "replace_all": False}),
    ("MultiEdit", MULTI, {"file_path": "/home/u/a.txt", "edits": [{"old_string": "a", "new_string": "b", "replace_all": True}]}),
    ("NotebookEdit", NOTE, {"notebook_path": "/home/u/n.ipynb", "new_source": "x", "cell_id": "c", "cell_type": "code",
                            "edit_mode": "replace"}),
    ("write_bash", INPUT, {"shellId": "s1", "input": "y\n", "delay": 2}),
    ("write_powershell", INPUT, {"shellId": "s1", "input": "y\n", "delay": 2.5}),
]

WRONG = {"str": [1, None, ["x"], {}, True], "path": [1, "", None], "int": [True, "5", 1.5, None], "bool": ["yes", 1, None],
         "num": ["5", False, None], "mode": ["later", 1, "Sync"],
         "edits": [[], [{"old_string": 1, "new_string": "a"}], ["x"], {}, [{"new_string": "a"}],
                   [{"old_string": "a"}], [{"old_string": "a", "new_string": 1}],
                   [{"old_string": "a", "new_string": "b", "replace_all": "yes"}],
                   [{"old_string": "a", "new_string": "b", "x": {}}]]}


def _field_cases():
    for tool, spec, base in ROWS:
        def make(args, tool=tool):
            return claude(tool, args) if tool[0].isupper() else copilot(tool, args)
        yield "%s/control" % tool, None, make(base)
        for names, kind, required in spec:
            have = [n for n in names if n in base]
            if required:
                yield "%s/missing-%s" % (tool, names[0]), "deny", make({k: v for k, v in base.items() if k not in names})
            if have:
                for i, w in enumerate(WRONG[kind]):
                    yield "%s/%s-wrong-%d" % (tool, have[0], i), "deny", make(dict(base, **{have[0]: w}))
                if len(names) > 1:
                    other = [n for n in names if n != have[0]][0]
                    yield "%s/both-%s" % (tool, names[0]), "deny", make(dict(base, **{other: base[have[0]]}))
                    alt = {(other if k == have[0] else k): v for k, v in base.items()}
                    yield "%s/alt-%s" % (tool, other), "pass", make(alt)
            elif not required:
                yield "%s/absent-%s" % (tool, names[0]), "pass", make(base)
        yield "%s/unlisted-object" % tool, "deny", make(dict(base, extra={"a": 1}))
        yield "%s/unlisted-list" % tool, "deny", make(dict(base, extra=["a"]))
        yield "%s/unlisted-scalars" % tool, "pass", make(dict(base, extra="a", extra2=None, extra3=1.5, extra4=False))
        yield "%s/not-object" % tool, "deny", make(["x"])


FIELD_CASES = list(_field_cases())


@pytest.mark.parametrize("want,data", [pytest.param(w, d, id=i) for i, w, d in FIELD_CASES])
def test_malformed_fields(want, data):
    assert "proton-drive" not in json.dumps(data)
    assert guard(data) == (want or "pass")


def test_field_cases_cover_the_plan_examples():
    """The wrong types the plan names, each in some case above."""
    seen = {(k, json.dumps(v)) for _, w, d in FIELD_CASES if w == "deny" and isinstance(d.get("tool_input", d.get("toolArgs")), dict)
            for k, v in d.get("tool_input", d.get("toolArgs")).items()}
    for k, v in [("command", 1), ("content", None), ("file_text", ["x"]), ("timeout", True), ("initial_wait", "5"),
                 ("run_in_background", "yes"), ("mode", "later"), ("edits", []),
                 ("edits", [{"old_string": 1, "new_string": "a"}]), ("edits", [{"old_string": "a"}]),
                 ("edits", [{"old_string": "a", "new_string": 1}]), ("new_source", {}), ("delay", False),
                 ("file_path", ""), ("path", ""), ("notebook_path", "")]:
        assert (k, json.dumps(v)) in seen, (k, v)


def test_unknown_edit_form():
    """An object-form edit that fits no row (Copilot's insert) is denied until
    a live capture extends the table."""
    assert guard(copilot("edit", {"command": "insert", "path": "/home/u/a.txt", "insert_line": 3, "new_str": "x"})) == "deny"
    assert guard(copilot("str_replace_editor", {"command": "insert", "path": "/home/u/a.txt", "insert_line": 3,
                                                "new_str": "x"})) == "deny"
    assert guard(copilot("edit", {"command": "str_replace", "path": "/home/u/a.txt", "old_str": "a", "new_str": "x"})) == "pass"


GOOD_PATCH = ["*** Begin Patch",
              "*** Add File: /home/u/new.txt", "+hello", "+",
              "*** Update File: /home/u/a.txt", "*** Move to: /home/u/b.txt", "@@ def f", " context", "-old", "+new", "",
              "*** End of File",
              "*** Update File: /home/u/c.txt", "@@", "-x", "+y",
              "*** Delete File: /home/u/gone.txt",
              "*** End Patch"]


def _with(i, *lines, drop=0):
    p = list(GOOD_PATCH)
    p[i:i + drop] = list(lines)
    return "\n".join(p) + "\n"


PATCHES = [  # (id, broken, control)
    ("no-end", "\n".join(GOOD_PATCH[:-1]) + "\n", "\n".join(GOOD_PATCH) + "\n"),
    ("no-begin", "\n".join(GOOD_PATCH[1:]) + "\n", "\n".join(GOOD_PATCH)),
    ("text-before", "x\n" + "\n".join(GOOD_PATCH) + "\n", "\r\n".join(GOOD_PATCH) + "\r\n"),
    ("text-after", "\n".join(GOOD_PATCH) + "\nx\n", "\n".join(GOOD_PATCH) + "\n"),
    ("blank-after", "\n".join(GOOD_PATCH) + "\n\n", "\n".join(GOOD_PATCH) + "\n"),
    ("move-after-add", _with(2, "*** Move to: /home/u/x.txt"), _with(5, "*** Move to: /home/u/x.txt", drop=1)),
    ("move-after-body", _with(7, "*** Move to: /home/u/x.txt"), _with(5, "*** Move to: /home/u/x.txt", drop=1)),
    ("move-twice", _with(6, "*** Move to: /home/u/x.txt"), _with(5, "*** Move to: /home/u/x.txt", drop=1)),
    ("eof-in-add", _with(3, "*** End of File"), _with(11, "*** End of File")),
    ("eof-in-delete", _with(17, "*** End of File"), _with(16, "*** End of File")),
    ("target-lead-space", _with(1, "*** Add File:  /home/u/new.txt", drop=1), _with(1, "*** Add File: /home/u/new.txt", drop=1)),
    ("target-trail-space", _with(4, "*** Update File: /home/u/a.txt ", drop=1), _with(4, "*** Update File: /home/u/a b.txt", drop=1)),
    ("target-move-space", _with(5, "*** Move to: /home/u/b.txt\t", drop=1), _with(5, "*** Move to: /home/u/b.txt", drop=1)),
    ("target-empty", _with(16, "*** Delete File: ", drop=1), _with(16, "*** Delete File: x", drop=1)),
    ("target-control", _with(16, "*** Delete File: /home/u/a\x01.txt", drop=1), _with(16, "*** Delete File: /home/u/a.txt", drop=1)),
    ("delete-body", _with(17, "-x"), _with(16, "-x")),
    ("add-context", _with(3, " x"), _with(3, "+ x")),
    ("add-blank", _with(3, ""), _with(3, "+")),
    ("add-minus", _with(3, "-x"), _with(3, "+-x")),
    ("update-other", _with(10, "x"), _with(10, " x")),
    ("unknown-header", _with(16, "*** Copy File: /home/u/a.txt"), _with(16, "*** Delete File: /home/u/a.txt")),
    ("before-section", _with(1, "+x"), _with(2, "+x")),
    ("no-sections", "*** Begin Patch\n*** End Patch\n", "*** Begin Patch\n*** Delete File: /h/a.txt\n*** End Patch\n"),
    ("lone-cr", _with(2, "+hel\rlo", drop=1), _with(2, "+hel lo", drop=1)),
    ("cr-end", "\n".join(GOOD_PATCH) + "\r", "\n".join(GOOD_PATCH) + "\r\n"),
    ("cr-cr-lf", _with(2, "+hello\r\r", drop=1), _with(2, "+hello\r", drop=1)),
]


@pytest.mark.parametrize("tool", ["apply_patch", "edit"])
@pytest.mark.parametrize("bad,control", [case("patch/" + i, b, c) for i, b, c in PATCHES])
def test_malformed_patch(tool, bad, control):
    assert "proton-drive" not in bad
    assert guard(copilot(tool, bad)) == "deny"
    assert guard(copilot(tool, control)) == "pass"


# --- session-start --------------------------------------------------------------

LIN_ROOT = "/home/user/.copilot/installed-plugins/aitchbar-ai-tools/proton"
WIN_ROOT = "C:/Users/USERNA~1/.copilot/installed-plugins/aitchbar-ai-tools/proton"
LABEL = "Proton Drive reader (proton plugin):"
TAIL = ". Don't run the reader in this session; see the proton README \"Session header\"."


def none_offered(reason):
    return "%s no command offered: %s%s" % (LABEL, reason, TAIL)


def header(windows, root, version=(3, 12, 0)):
    text = hook.header_text(windows, root, version)
    got = g_line(hook.header_line(text), G_HEADER)
    assert got == {"additionalContext": text}
    return text


def test_header_linux():
    assert header(False, LIN_ROOT) == (
        LABEL + "\n"
        "Load the proton:drive skill before the first reader call; it says how to use the lines below.\n"
        "Run the reader from bash as: bash '" + LIN_ROOT + "/scripts/drive.sh'\n"
        "The skill writes this call as {drive}.\n"
        "Quoting: bash; put every argument in single quotes, and write a ' inside one as '\\''.")


def test_header_windows():
    """The bash line for a bash tool, and PowerShell's "no command offered"
    until the reader runs from PowerShell (proton PR 2)."""
    assert header(True, WIN_ROOT) == (
        LABEL + "\n"
        "Load the proton:drive skill before the first reader call; it says how to use the lines below.\n"
        "Run the reader from bash as: bash '" + WIN_ROOT + "/scripts/drive.sh'\n"
        "That line is for a bash tool (Claude Code's Bash tool, Git Bash); never run it from PowerShell.\n"
        "The skill writes this call as {drive}.\n"
        "Quoting: bash; put every argument in single quotes, and write a ' inside one as '\\''.\n"
        "PowerShell: no command offered (the reader isn't available from PowerShell yet; use the bash line in Claude Code, "
        "or the proton MCP tools where the session has them).")
    assert "bash 'c:/x/proton/scripts/drive.sh'" in header(True, "c:/x/proton")


def test_label_names_no_client():
    """The header is the same for both clients: its label names neither, and
    no header text names Copilot (the Windows bash line rightly names Claude
    Code's Bash tool)."""
    assert LABEL == hook.LABEL and "Claude" not in LABEL and "Copilot" not in LABEL
    for windows, root in ((False, LIN_ROOT), (True, WIN_ROOT), (True, "//server/share/proton"), (False, "/home/it's/proton")):
        for version in ((3, 12, 0), (3, 8, 18)):
            text = header(windows, root, version)
            assert text.startswith(LABEL) and "Copilot" not in text


def test_header_non_ascii_root():
    assert "bash '/home/\u00e6r\u00f8/proton/scripts/drive.sh'" in header(False, "/home/\u00e6r\u00f8/proton")


QUOTE = none_offered("the plugin's folder path holds a quote or a control character")


@pytest.mark.parametrize("windows", [False, True], ids=["linux", "windows"])
@pytest.mark.parametrize("ch", ["'", '"', "\u2018", "\u2019", "\u201a", "\u201b", "\u201c", "\u201d", "\u201e", "\u201f",
                                "\x01", "\n", "\t", "\x7f", "\x85"])
def test_header_refused_root(windows, ch):
    base = WIN_ROOT if windows else LIN_ROOT
    assert header(windows, base.replace("aitchbar", "ait%schbar" % ch)) == QUOTE


@pytest.mark.parametrize("root", ["//server/share/proton", "//?/C:/x/proton", "//./C:/x/proton", "/c/x/proton", "x/proton"])
def test_header_refused_windows_root(root):
    assert header(True, root) == none_offered("the plugin's folder isn't on a drive-letter path")


def test_header_old_python():
    for windows, root in ((False, LIN_ROOT), (True, WIN_ROOT)):
        assert header(windows, root, (3, 8, 18)) == none_offered("the proton hook's Python is 3.8 and it needs 3.9 or later")


# --- the real script --------------------------------------------------------------

def hookpy(*args, data=b""):
    return subprocess.run([sys.executable, "-I", "-S", "-X", "utf8", HOOK] + list(args), input=data,
                          capture_output=True, env={k: v for k, v in os.environ.items()
                                                    if k not in ("CLAUDE_PLUGIN_ROOT", "COPILOT_PLUGIN_ROOT")})


def test_script_guard_pass():
    r = hookpy("guard", data=json.dumps(copilot("bash", {"command": "ls"})).encode())
    assert (r.returncode, r.stdout) == (0, b"")


def test_script_guard_deny():
    r = hookpy("guard", data=b'{"tool_name":"Bash","tool_input":{"command":"proton-drive fs list /"}}')
    assert r.returncode == 0
    assert r.stdout == hook.deny_line(CLI_MSG).encode()
    g_line(r.stdout.decode("ascii"), G_DENY)


def test_script_guard_malformed():
    r = hookpy("guard", data=b"\xff")
    assert r.returncode == 0
    assert "couldn't be validated" in g_line(r.stdout.decode("ascii"), G_DENY)["hookSpecificOutput"]["permissionDecisionReason"]


@pytest.mark.parametrize("data", [b"", b"not json", b'{"source":"new"}'])
def test_script_session_start(data):
    r = hookpy("session-start", data=data)
    assert r.returncode == 0
    want = hook.header_text(os.name == "nt", PLUGIN_P, sys.version_info)
    assert g_line(r.stdout.decode("ascii"), G_HEADER) == {"additionalContext": want}


@pytest.mark.parametrize("args", [[], ["bogus"], ["guard", "x"], ["Guard"]])
def test_script_usage(args):
    r = hookpy(*args)
    assert r.returncode != 0 and r.stdout == b"" and r.stderr
