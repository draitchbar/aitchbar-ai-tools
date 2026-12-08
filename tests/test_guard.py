"""The proton guard's refusal messages through guard.sh (the plugin root as
the client passes it). The kept cases (the former guard.sh tests) are
decisions: test_proton_hook.test_guard_kept runs each in process, and
test_proton_e2e passes one of each kind through the real hook lines.

The JSON inputs are written as the bash runner's printf produced them,
escapes included (raw strings), so the hook sees the same bytes."""

import json

import pytest
from conftest import GUARD, PLUGIN_P, case
from test_proton_e2e import HOOKS


def bashj(cmd, tool="Bash"):
    return ('{"session_id":"t","hook_event_name":"PreToolUse","tool_name":"%s","tool_input":{"command":"%s",'
            '"description":"x"},"tool_use_id":"x"}' % (tool, cmd))


def writej(tool, path, content):
    return ('{"session_id":"t","hook_event_name":"PreToolUse","tool_name":"%s","tool_input":{"file_path":"%s",'
            '"content":"%s"},"tool_use_id":"x"}' % (tool, path, content))


HOOKCMD = HOOKS["hooks"]["PreToolUse"][0]["hooks"][0]["command"]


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
    case("guard/msg-write-unset", None, GM_WRITE, WRITE_MSG % PLUGIN_P),
])
def test_guard_message(run, root, data, want):
    assert _gmsg(run, root, data) == want
