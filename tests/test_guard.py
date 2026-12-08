"""The proton guard's kept cases (the former guard.sh tests) through the real
hooks.json lines: the bash `command` line under sh and bash, the `powershell`
line under pwsh; and the guard's refusal messages through guard.sh.

A refusal is now a deny (exit 0 and one JSON line matching grammar G), no
longer exit 2, which is left for a guard that can't run. The JSON inputs are
written as the bash runner's printf produced them, escapes included (raw
strings), so the hook sees the same bytes."""

import json

import pytest
from conftest import GUARD, PLUGIN_P, case
from test_proton_e2e import ENV, HOOKS, Lines, need, verdict


def bashj(cmd, tool="Bash"):
    return ('{"session_id":"t","hook_event_name":"PreToolUse","tool_name":"%s","tool_input":{"command":"%s",'
            '"description":"x"},"tool_use_id":"x"}' % (tool, cmd))


def writej(tool, path, content):
    return ('{"session_id":"t","hook_event_name":"PreToolUse","tool_name":"%s","tool_input":{"file_path":"%s",'
            '"content":"%s"},"tool_use_id":"x"}' % (tool, path, content))


HOOKCMD = HOOKS["hooks"]["PreToolUse"][0]["hooks"][0]["command"]

CASES = [
    case("guard/pass-unrelated", "pass", bashj("ls -la")),
    case("guard/pass-reader", "pass", bashj(r'bash \"%s/scripts/drive.sh\" list \"/my-files/x\" --root \"/my-files\"' % PLUGIN_P)),
    case("guard/pass-version", "pass", bashj("proton-drive version")),
    case("guard/pass-help", "pass", bashj("proton-drive filesystem download --help")),
    case("guard/pass-help-group", "pass", bashj("proton-drive sharing --help")),
    case("guard/pass-help-fs-short", "pass", bashj("proton-drive fs list -h")),
    case("guard/block-help-write-cmd", "deny", bashj("proton-drive filesystem empty-trash --help")),
    case("guard/block-help-sharing-cmd", "deny", bashj("proton-drive sharing invite --help")),
    case("guard/pass-sources-proton-files", "pass", bashj("bash /x/plugins/wiki/scripts/sources.sh contract proton-files")),
    case("guard/block-sources-proton-drive", "deny", bashj("bash /x/plugins/wiki/scripts/sources.sh contract proton-drive")),
    case("guard/block-sources-proton-drive-q", "deny", bashj(r'bash \"/x/plugins/wiki/scripts/sources.sh\" settings proton-drive --key proton')),
    case("guard/pass-help-top", "pass", bashj(r"  proton-drive --help\n")),
    case("guard/pass-mention-desc", "pass", '{"tool_name":"Bash","tool_input":{"command":"ls","description":"check proton-drive"}}'),
    case("guard/pass-markdown", "pass", writej("Write", "/home/u/notes.md", "use proton-drive")),
    # Read isn't in the matcher, so it never reaches the guard and runs (test_proton_e2e.test_dispatch); if
    # it did, the guard would deny a name it doesn't know.
    case("guard/pass-read", "deny", '{"tool_name":"Read","tool_input":{"file_path":"/x/proton-drive/read.sh"}}'),
    case("guard/block-direct", "deny", bashj("proton-drive filesystem list /")),
    case("guard/block-trash", "deny", bashj("proton-drive fs trash /my-files/x")),
    case("guard/block-bare", "deny", bashj("proton-drive")),
    case("guard/block-upper", "deny", bashj("Proton-Drive fs up a /my-files")),
    case("guard/block-path", "deny", bashj("~/.local/bin/proton-drive fs delete /x")),
    case("guard/block-sh-c", "deny", bashj("sh -c 'proton-drive fs trash /x'")),
    case("guard/block-subst", "deny", bashj("echo $(proton-drive fs list /)")),
    case("guard/block-env", "deny", bashj("env proton-drive fs list /")),
    case("guard/block-timeout", "deny", bashj("timeout 5 proton-drive fs list /")),
    case("guard/block-help-then-write", "deny", bashj("proton-drive --help; proton-drive fs trash /x")),
    case("guard/block-help-with-write", "deny", bashj("proton-drive fs trash /x --help")),
    case("guard/block-grep", "deny", bashj("grep -r proton-drive .")),
    case("guard/block-powershell", "deny", bashj(r"& C:\\\\Users\\\\u\\\\proton-drive.exe fs list /", "PowerShell")),
    case("guard/block-write-script", "deny", writej("Write", "/home/u/x.sh", r"#!/bin/sh\nproton-drive fs trash /x\n")),
    case("guard/block-edit-script", "deny", r'{"tool_name":"Edit","tool_input":{"file_path":"/home/u/x.py","old_string":"a",'
                                            r'"new_string":"os.system(\"proton-drive fs up\")"}}'),
    case("guard/block-multiedit", "deny", '{"tool_name":"MultiEdit","tool_input":{"file_path":"/home/u/x.sh",'
                                          '"edits":[{"old_string":"a","new_string":"proton-drive"}]}}'),
    case("guard/block-unreadable", "deny", "proton-drive"),
]
SHELLS = ["sh", "bash", "pwsh"]


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    lines = Lines(tmp_path_factory.mktemp("lines"))
    jobs = {(p.id, s): ("guard", s, p.values[1].encode(), ENV, None) for p in CASES for s in SHELLS}
    return lines.many(jobs)


@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize("want,data", CASES)
def test_guard(request, results, shell, want, data):
    """Under sh (dash on Linux), bash (Git Bash's sh) and pwsh: all agree."""
    need(shell)
    cid = request.node.callspec.id.rsplit("-", 1)[0]
    assert verdict(results[(cid, shell)]) == want


@pytest.mark.checks("guard/hooks-json-command")
def test_hooks_json_command():
    assert HOOKCMD


# The refusal names the reader at CLAUDE_PLUGIN_ROOT (backslashes turned into
# forward slashes, as Windows passes it), or, when it is unset, at the plugin
# hook.py runs from. guard.sh runs from the real plugin either way.

def _gmsg(run, root, data):
    """The deny reason guard.sh prints. Git Bash would turn a Linux root
    into a Windows path for the native Python; no client passes one there."""
    env = {"CLAUDE_PLUGIN_ROOT": root, "MSYS2_ENV_CONV_EXCL": "CLAUDE_PLUGIN_ROOT"}
    r = run(["bash", GUARD, "guard"], env=env, input=data)
    assert r.rc == 0 and r.err == b"", r
    return json.loads(r.out)["hookSpecificOutput"]["permissionDecisionReason"]


GM_CLI = bashj("proton-drive fs list /")
GM_WRITE = writej("Write", "/home/u/x.sh", "proton-drive fs trash /x")
LIN = "/home/u/src/aitchbar-ai-tools/plugins/proton"
WIN = "C:\\src\\aitchbar-ai-tools\\plugins\\proton"
WIN_P = "C:/src/aitchbar-ai-tools/plugins/proton"
CLI_MSG = ("proton guard: the proton-drive CLI can write to Proton Drive, so the agent may not run it. Read through the proton "
           "plugin's reader instead: bash \"%s/scripts/drive.sh\" (skill proton:drive). Only 'proton-drive version' and help "
           "for a group or a read command may run directly.")
WRITE_MSG = ("proton guard: this would write a file (not Markdown) that mentions proton-drive. A script calling the CLI is a way "
             "around the read-only reader; read through the reader instead: bash \"%s/scripts/drive.sh\" (skill proton:drive).")


@pytest.mark.parametrize("root,data,want", [
    case("guard/msg-cli-linux", LIN, GM_CLI, CLI_MSG % LIN),
    case("guard/msg-cli-windows", WIN, GM_CLI, CLI_MSG % WIN_P),
    case("guard/msg-cli-unset", None, GM_CLI, CLI_MSG % PLUGIN_P),
    case("guard/msg-write-linux", LIN, GM_WRITE, WRITE_MSG % LIN),
    case("guard/msg-write-windows", WIN, GM_WRITE, WRITE_MSG % WIN_P),
    case("guard/msg-write-unset", None, GM_WRITE, WRITE_MSG % PLUGIN_P),
])
def test_guard_message(run, root, data, want):
    assert _gmsg(run, root, data) == want
