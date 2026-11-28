"""guard.sh, the proton plugin's hook, against hook inputs: run as hooks.json
does (its command, with sh and with bash, CLAUDE_PLUGIN_ROOT set), and its
refusal messages.

The JSON inputs are written as the bash runner's printf produced them,
escapes included (raw strings), so the hook sees the same bytes."""

import json

import pytest
from conftest import GUARD, PLUGIN, PLUGIN_P, case


def bashj(cmd, tool="Bash"):
    return ('{"session_id":"t","hook_event_name":"PreToolUse","tool_name":"%s","tool_input":{"command":"%s",'
            '"description":"x"},"tool_use_id":"x"}' % (tool, cmd))


def writej(tool, path, content):
    return ('{"session_id":"t","hook_event_name":"PreToolUse","tool_name":"%s","tool_input":{"file_path":"%s",'
            '"content":"%s"},"tool_use_id":"x"}' % (tool, path, content))


def _hookcmd():
    with open(str(PLUGIN / "hooks" / "hooks.json"), encoding="utf-8") as f:
        hooks = json.load(f)
    return hooks["hooks"]["PreToolUse"][0]["hooks"][0]["command"]


HOOKCMD = _hookcmd()

CASES = [
    case("guard/pass-unrelated", 0, bashj("ls -la")),
    case("guard/pass-reader", 0, bashj(r'bash \"%s/scripts/drive.sh\" list \"/my-files/x\" --root \"/my-files\"' % PLUGIN_P)),
    case("guard/pass-version", 0, bashj("proton-drive version")),
    case("guard/pass-help", 0, bashj("proton-drive filesystem download --help")),
    case("guard/pass-help-group", 0, bashj("proton-drive sharing --help")),
    case("guard/pass-help-fs-short", 0, bashj("proton-drive fs list -h")),
    case("guard/block-help-write-cmd", 2, bashj("proton-drive filesystem empty-trash --help")),
    case("guard/block-help-sharing-cmd", 2, bashj("proton-drive sharing invite --help")),
    case("guard/pass-sources-proton-files", 0, bashj("bash /x/plugins/wiki/scripts/sources.sh contract proton-files")),
    case("guard/block-sources-proton-drive", 2, bashj("bash /x/plugins/wiki/scripts/sources.sh contract proton-drive")),
    case("guard/block-sources-proton-drive-q", 2, bashj(r'bash \"/x/plugins/wiki/scripts/sources.sh\" settings proton-drive --key proton')),
    case("guard/pass-help-top", 0, bashj(r"  proton-drive --help\n")),
    case("guard/pass-mention-desc", 0, '{"tool_name":"Bash","tool_input":{"command":"ls","description":"check proton-drive"}}'),
    case("guard/pass-markdown", 0, writej("Write", "/home/u/notes.md", "use proton-drive")),
    case("guard/pass-read", 0, '{"tool_name":"Read","tool_input":{"file_path":"/x/proton-drive/read.sh"}}'),
    case("guard/block-direct", 2, bashj("proton-drive filesystem list /")),
    case("guard/block-trash", 2, bashj("proton-drive fs trash /my-files/x")),
    case("guard/block-bare", 2, bashj("proton-drive")),
    case("guard/block-upper", 2, bashj("Proton-Drive fs up a /my-files")),
    case("guard/block-path", 2, bashj("~/.local/bin/proton-drive fs delete /x")),
    case("guard/block-sh-c", 2, bashj("sh -c 'proton-drive fs trash /x'")),
    case("guard/block-subst", 2, bashj("echo $(proton-drive fs list /)")),
    case("guard/block-env", 2, bashj("env proton-drive fs list /")),
    case("guard/block-timeout", 2, bashj("timeout 5 proton-drive fs list /")),
    case("guard/block-help-then-write", 2, bashj("proton-drive --help; proton-drive fs trash /x")),
    case("guard/block-help-with-write", 2, bashj("proton-drive fs trash /x --help")),
    case("guard/block-grep", 2, bashj("grep -r proton-drive .")),
    case("guard/block-powershell", 2, bashj(r"& C:\\\\Users\\\\u\\\\proton-drive.exe fs list /", "PowerShell")),
    case("guard/block-write-script", 2, writej("Write", "/home/u/x.sh", r"#!/bin/sh\nproton-drive fs trash /x\n")),
    case("guard/block-edit-script", 2, r'{"tool_name":"Edit","tool_input":{"file_path":"/home/u/x.py","old_string":"a",'
                                       r'"new_string":"os.system(\"proton-drive fs up\")"}}'),
    case("guard/block-multiedit", 2, '{"tool_name":"MultiEdit","tool_input":{"file_path":"/home/u/x.sh",'
                                     '"edits":[{"old_string":"a","new_string":"proton-drive"}]}}'),
    case("guard/block-unreadable", 2, "proton-drive"),
]


@pytest.mark.parametrize("want,data", CASES)
def test_guard(run, want, data):
    """Under sh (dash on Linux) and bash (Git Bash's sh): both must agree."""
    env = {"CLAUDE_PLUGIN_ROOT": PLUGIN_P}
    got = [run([sh, "-c", HOOKCMD], env=env, input=data).rc for sh in ("sh", "bash")]
    assert got == [want, want]


@pytest.mark.checks("guard/hooks-json-command")
def test_hooks_json_command():
    assert HOOKCMD


# The refusal names the reader at CLAUDE_PLUGIN_ROOT (backslashes turned into
# forward slashes, as Windows passes it), or <plugin> when unset. guard.sh
# runs from the real plugin either way; only the printed root varies.

def _gmsg(run, root, data):
    """guard.sh's stderr, run with bash and sourced (they must agree)."""
    env = {"CLAUDE_PLUGIN_ROOT": root}
    a = run(["bash", GUARD], env=env, input=data, merged=True).merged
    b = run(["bash", "-c", '. "$0"', GUARD], env=env, input=data, merged=True).merged
    assert a == b
    return a.decode("utf-8").rstrip("\n")


GM_CLI = bashj("proton-drive fs list /")
GM_WRITE = writej("Write", "/home/u/x.sh", "proton-drive fs trash /x")
LIN = "/home/u/src/aitchbar-ai-tools/plugins/proton"
WIN = "C:\\src\\aitchbar-ai-tools\\plugins\\proton"
WIN_P = "C:/src/aitchbar-ai-tools/plugins/proton"
CLI_MSG = ("proton guard: the proton-drive CLI can write to Proton Drive, so Claude may not run it. Read through the proton "
           "plugin's reader instead: bash \"%s/scripts/drive.sh\" (skill proton:drive). Only 'proton-drive version' and help "
           "for a group or a read command may run directly.")
WRITE_MSG = ("proton guard: this would write a file (not Markdown) that mentions proton-drive. A script calling the CLI is a way "
             "around the read-only reader; read through the reader instead: bash \"%s/scripts/drive.sh\" (skill proton:drive).")


@pytest.mark.parametrize("root,data,want", [
    case("guard/msg-cli-linux", LIN, GM_CLI, CLI_MSG % LIN),
    case("guard/msg-cli-windows", WIN, GM_CLI, CLI_MSG % WIN_P),
    case("guard/msg-cli-unset", None, GM_CLI, CLI_MSG % "<plugin>"),
    case("guard/msg-write-linux", LIN, GM_WRITE, WRITE_MSG % LIN),
    case("guard/msg-write-windows", WIN, GM_WRITE, WRITE_MSG % WIN_P),
    case("guard/msg-write-unset", None, GM_WRITE, WRITE_MSG % "<plugin>"),
])
def test_guard_message(run, root, data, want):
    assert _gmsg(run, root, data) == want
