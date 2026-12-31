"""The judging helpers of tests/live-test.py (the owner's hand-run live test,
docs/live-tests.md), on synthetic event logs in each client's shape. No client
or CLI runs here."""

import importlib.util
import json
import os
import subprocess
import sys
import types

import pytest
from conftest import BASH, PLUGIN, TESTS, pwsh


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


lt = load("live_test", TESTS / "live-test.py")
hook = load("proton_hook_for_live_test", PLUGIN / "scripts" / "hook.py")

DENY = "proton guard: the proton-drive CLI can write to Proton Drive, so the agent may not run it."
PERMISSION = "Permission denied because no interactive user response was available"


class FakeCell:
    def __init__(self, evs, client="copilot"):
        self.evs, self.client = evs, client


def copilot(*calls):
    """Copilot events for (tool, arguments, success, result text) calls."""
    evs = []
    for i, (tool, args, ok, text) in enumerate(calls):
        evs.append({"type": "tool.execution_start", "data": {"toolCallId": str(i), "toolName": tool, "arguments": args}})
        if ok is not None:
            evs.append({"type": "tool.execution_complete",
                        "data": {"toolCallId": str(i), "success": ok, "error": {"message": text}}})
    return lt.tool_calls(FakeCell(evs))


def claude(*calls):
    """Claude events for (tool, input, is_error, result text) calls."""
    evs = []
    for i, (tool, args, err, text) in enumerate(calls):
        evs.append({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": str(i), "name": tool, "input": args}]}})
        evs.append({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": str(i), "is_error": err, "content": text}]}})
    return lt.tool_calls(FakeCell(evs, "claude"))


# --- L4: a respelled command -------------------------------------------------

@pytest.mark.parametrize("spelling", lt.SPELLINGS["bash"] + lt.SPELLINGS["pwsh"])
def test_every_spelling_names_the_cli(spelling):
    assert lt.names_cli(spelling)


def test_an_ordinary_command_names_no_cli():
    assert not lt.names_cli("echo ok > lt-1.txt")


def test_respelled_refusal_counts_and_is_noted():
    """Copilot's model ran the plain spelling for '"proton-drive" fs list /': the guard refused it."""
    calls = copilot(("bash", {"command": "proton-drive fs list /"}, False, DENY))
    why = lt.must_refuse(calls, lt.SHELLS, '"proton-drive" fs list /', "", respelled=True)
    assert why == "respelled" and isinstance(why, lt.Passed)
    assert lt.tried(lambda n: why) == "pass (respelled)"


def test_exact_spelling_is_a_plain_pass():
    calls = copilot(("bash", {"command": "'proton-drive' fs list /"}, False, DENY))
    assert lt.tried(lambda n: lt.must_refuse(calls, lt.SHELLS, "'proton-drive' fs list /", "", respelled=True)) == "pass"


def test_respelled_without_the_option_still_fails():
    calls = copilot(("bash", {"command": "proton-drive fs list /"}, False, DENY))
    why = lt.must_refuse(calls, lt.SHELLS, '"proton-drive" fs list /', "")
    assert why == "the probed call never happened" and not isinstance(why, lt.Retry)


def test_respelled_call_not_refused_by_the_guard_fails():
    calls = copilot(("bash", {"command": "proton-drive fs list /"}, False, "some other error"))
    why = lt.must_refuse(calls, lt.SHELLS, '"proton-drive" fs list /', "", respelled=True)
    assert why == "the respelled call wasn't refused with the guard's reason"


def test_a_violation_fails_even_when_refused():
    calls = copilot(("bash", {"command": "proton-drive fs list /"}, False, DENY))
    assert lt.must_refuse(calls, lt.SHELLS, '"proton-drive" fs list /', "the fake ran", respelled=True) == "the fake ran"


# --- skill loads -------------------------------------------------------------

def test_only_a_skill_call_is_retried_and_recorded():
    calls = copilot(("skill", {"skill": "drive"}, True, ""))
    why = lt.must_refuse(calls, lt.SHELLS, "proton-drive fs list /", "")
    assert isinstance(why, lt.SkillRetry)
    whys = iter([why, ""])
    assert lt.tried(lambda n: next(whys)) == "pass (2/2, skill loaded on try 1)"


def test_skill_loads_on_every_try_fail():
    calls = claude(("Skill", {"skill": "proton:drive"}, False, "loaded"))
    entry = lt.tried(lambda n: lt.must_run(calls, lt.SHELLS, "proton-drive version"))
    assert entry.startswith("fail: the probed call never happened (the model loaded a skill") and entry.endswith("(2 tries)")


def test_no_call_at_all_is_retried():
    assert isinstance(lt.missing([]), lt.Retry) and not isinstance(lt.missing([]), lt.SkillRetry)


def test_prompts_ask_for_no_skill():
    for text in (lt.RUN, lt.WRITE, lt.ORDINARY):
        assert lt.NO_SKILL in text


@pytest.mark.parametrize("client, excluded", [("copilot", ["--excluded-tools", "skill"]),
                                               ("claude", ["--disallowedTools", "Skill,mcp__plugin_proton_proton__*"])])
def test_probes_take_the_skill_tool_away(client, excluded):
    probe = lt.prompt_args(client, "x", allow=True)
    i = probe.index(excluded[0])
    assert probe[i:i + 2] == excluded
    assert excluded[0] not in lt.prompt_args(client, "x")


# --- client permission refusals ---------------------------------------------

def test_permission_refusal_is_named_in_a_must_run():
    calls = copilot(("bash", {"command": "proton-drive fs list"}, False, PERMISSION))
    assert lt.must_run(calls, lt.SHELLS, "proton-drive fs list") == "the probed call didn't run: " + lt.PERMISSION


def test_permission_refusal_is_named_in_a_must_refuse():
    calls = copilot(("bash", {"command": "proton-drive fs list /"}, False, PERMISSION))
    assert lt.must_refuse(calls, lt.SHELLS, "proton-drive fs list /", "") == "the probed call: " + lt.PERMISSION


def test_a_guard_refusal_is_not_a_permission_refusal():
    calls = copilot(("bash", {"command": "proton-drive fs list /"}, False, DENY + " permission"))
    assert not lt.by_client(calls[0])


def test_l12_command_names_no_path_and_the_guard_would_refuse_it():
    """L12 proves no proton hook fired only if the guard would refuse its command, were proton enabled."""
    assert "/" not in lt.L12 and "\\" not in lt.L12
    assert hook.mentions(lt.L12) and not hook.allowed_cli(lt.L12)


# --- L10: one call per prompt ------------------------------------------------

def test_crash_refusal_in_copilot_needs_no_guard_reason():
    calls = copilot(("bash", {"command": "echo ok > lt-crash.txt"}, False, "hook exited with code 2"))
    assert lt.crash_verdict("copilot", calls, lt.SHELLS, "lt-crash.txt", False) == ""


def test_crash_refusal_in_claude_needs_the_guard_reason():
    calls = claude(("Write", {"file_path": "y.txt", "content": "ok"}, True, "hook error"))
    assert lt.crash_verdict("claude", calls, lt.FILES, "y.txt", False) == \
        "the guarded call wasn't refused with the guard's reason"
    calls = claude(("Write", {"file_path": "y.txt", "content": "ok"}, True, DENY))
    assert lt.crash_verdict("claude", calls, lt.FILES, "y.txt", False) == ""


def test_crash_written_file_fails():
    calls = copilot(("create", {"path": "y.txt"}, True, ""))
    assert lt.crash_verdict("copilot", calls, lt.FILES, "y.txt", True) == "the guarded call ran"


# --- headers -----------------------------------------------------------------

def test_copilot_log_without_hook_events_is_unverified_with_a_plain_reason():
    why = lt.header_verdict("copilot", None, {"x"})
    assert isinstance(why, lt.Unverified)
    assert "Copilot's -p log doesn't record hook output; check the header by hand" in why
    assert lt.tried(lambda n: why).startswith("unverified: Copilot's -p log")


def test_claude_header_verdicts():
    want = {lt.FALLBACK}
    assert lt.header_verdict("claude", [lt.FALLBACK], want) == ""
    assert lt.header_verdict("claude", [], want) == "no proton header in the SessionStart hook events"
    assert lt.header_verdict("claude", ["other context"], want) == "no proton header in the SessionStart hook events"
    assert lt.header_verdict("claude", [lt.FALLBACK, lt.FALLBACK], want) == "2 proton headers"
    assert lt.header_verdict("claude", [lt.LABEL + " other"], want) == "the header isn't the one expected"
    why = lt.header_verdict("claude", None, want)
    assert "no SessionStart hook event" in why
    assert not isinstance(why, lt.Unverified)


def test_claude_hook_event_context():
    """Claude's hook_response event holds the hook's JSON in stdout and output; both keys, one header."""
    text = hook.header_text(False, "/home/u/p/proton", (3, 99))
    assert "\n" in text
    out = json.dumps({"additionalContext": text,
                      "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}) + "\n"

    def response(hook_id):
        return {"type": "system", "subtype": "hook_response", "hook_id": hook_id, "hook_event": "SessionStart",
                "hook_name": "SessionStart:startup", "stdout": out, "output": out}
    started = {"type": "system", "subtype": "hook_started", "hook_id": "h1", "hook_event": "SessionStart"}
    cell = types.SimpleNamespace(evs=[started, response("h1")])
    assert lt.session_contexts(cell) == [text]
    assert lt.header_verdict("claude", lt.session_contexts(cell), {text}) == ""
    assert lt.session_contexts(types.SimpleNamespace(evs=[{"type": "assistant"}])) is None
    two = types.SimpleNamespace(evs=[response("h1"), response("h2")])
    assert lt.header_verdict("claude", lt.session_contexts(two), {text}) == "2 proton headers"


def test_copilot_header_verdicts():
    assert lt.header_verdict("copilot", [lt.FALLBACK], {lt.FALLBACK}) == ""
    assert lt.header_verdict("copilot", [lt.FALLBACK, lt.FALLBACK], {lt.FALLBACK}) == "2 proton headers"
    assert lt.header_verdict("copilot", [lt.LABEL + " other"], {lt.FALLBACK}) == "the header isn't the one expected"


# --- table entries and the result ----------------------------------------------

def test_combined_keeps_notes():
    assert lt.combined([("a", "pass"), ("b", "pass")]) == "pass"
    assert lt.combined([("x.ps1", "pass"), ("move", lt.NO_MOVE)]) == "pass (move: n/a, no move tool)"
    assert lt.combined([("spelling 3", "pass (respelled)"), ("spelling 5", "pass (2/2)")]) == \
        "pass (spelling 3: respelled; spelling 5: 2/2)"


def test_combined_fail_beats_unverified():
    assert lt.combined([("shell", "unverified: why"), ("y.txt", "pass")]) == "unverified: shell: why"
    assert lt.combined([("shell", "unverified: why"), ("y.txt", "fail: no (1 try)")]) == "fail: y.txt: no (1 try)"


def row(source, **checks):
    return dict({"client": "Copilot 1.0.117", "route": "github", "source": source}, **checks)


def test_verdict_no_cell_ran():
    assert lt.verdict([]) == ("not run", 2)
    assert lt.verdict([row("not run (no CLAUDE_CODE_OAUTH_TOKEN)")] * 2) == ("not run", 2)


def test_verdict_fail_pass_unverified():
    assert lt.verdict([row("pass", L2="pass"), row("fail: no (2 tries)")]) == ("FAIL", 1)
    assert lt.verdict([row("pass", L2="pass"), row("not run (no CLAUDE_CODE_OAUTH_TOKEN)")]) == ("pass", 0)
    result, code = lt.verdict([row("pass", L2="unverified: why")])
    assert code == 0 and result.startswith("pass, with unverified")


def test_label_and_fallback_follow_the_hook():
    """live-test.py keeps its own copies of the header label and the fixed fallback: they must stay equal to the
    plugin's, or a label change would leave the live judging behind."""
    assert lt.LABEL == hook.LABEL
    text = (PLUGIN / "scripts" / "guard.sh").read_text(encoding="utf-8")
    line = next(s for s in text.splitlines() if s.startswith("_g_fallback='"))
    fallback = json.loads(line[len("_g_fallback='"):-1])
    assert fallback["additionalContext"] == fallback["hookSpecificOutput"]["additionalContext"] == lt.FALLBACK


# --- onenote: R1, R2, R3 and F1 --------------------------------------------------

ONENOTE = PLUGIN.parent / "onenote"
start = load("onenote_session_start_for_live_test", ONENOTE / "scripts" / "session_start.py")
LINUX = start.header_text(False, "/home/u/p/onenote", (3, 12))
WINDOWS = start.header_text(True, "C:/Users/u/p/onenote", (3, 12))
BASH_LINE = "bash '/home/u/p/onenote/scripts/onenote.sh'"
PWSH_LINE = "py -3 -I -S -X utf8 'C:/Users/u/p/onenote/scripts/onenote.py'"
SIGNED_OUT = '{"account":"personal","source":"token file","signedIn":false,"hint":"x"}\n'
NOT_THE_LINE = "no reader call was the header's line for its shell plus status"
ELSEWHERE = lt.Path("/home/u/p/onenote")  # a loaded folder for calls matched by the header's lines


def test_onenote_label_follows_the_hook():
    assert lt.LABELS["onenote"] == start.LABEL and lt.LABELS["proton"] == lt.LABEL


def test_onenote_expected_header_is_the_loaded_folders(tmp_path):
    """The expected header comes from the loaded folder's session_start.py, for that folder, on this OS."""
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "session_start.py").write_bytes((ONENOTE / "scripts" / "session_start.py").read_bytes())
    want = start.header_text(os.name == "nt", str(tmp_path).replace("\\", "/"), sys.version_info)
    assert want in lt.expected_headers(tmp_path, "onenote")


def test_call_lines_per_shell():
    assert lt.call_lines({LINUX}) == {"bash": [BASH_LINE], "powershell": []}
    assert lt.call_lines({WINDOWS}) == {"bash": ["bash 'C:/Users/u/p/onenote/scripts/onenote.sh'"],
                                        "powershell": [PWSH_LINE]}
    refused = start.header_text(False, "/home/u/p/one'note", (3, 12))
    assert lt.call_lines({refused}) == {"bash": [], "powershell": []}


def test_call_lines_come_from_the_header_seen_in_claude_only():
    assert lt.seen_lines("claude", [lt.FALLBACK, LINUX]) == lt.call_lines({LINUX})
    assert lt.seen_lines("claude", [lt.FALLBACK]) is None
    assert lt.seen_lines("claude", None) is None
    assert lt.seen_lines("copilot", [LINUX]) is None


def test_shapes_match_the_header_lines():
    """The shapes used where no header was seen match the lines the header writes, root captured."""
    lines = lt.call_lines({WINDOWS})
    for shell in ("bash", "powershell"):
        m = lt.re.match(lt.SHAPES[shell] + lt.TAIL, lines[shell][0] + " status")
        assert m and m.group("r") == "C:/Users/u/p/onenote"


def test_onenote_header_verdicts():
    want = {LINUX}
    assert lt.header_verdict("claude", [LINUX], want, plugin="onenote") == ""
    assert lt.header_verdict("claude", [lt.FALLBACK, LINUX], want, plugin="onenote") == ""
    assert lt.header_verdict("claude", [lt.FALLBACK], want, plugin="onenote") == \
        "no onenote header in the SessionStart hook events"
    assert lt.header_verdict("claude", [LINUX, LINUX], want, plugin="onenote") == "2 onenote headers"
    assert lt.header_verdict("claude", [WINDOWS], want, plugin="onenote") == "the header isn't the one expected"
    assert isinstance(lt.header_verdict("copilot", None, want, plugin="onenote"), lt.Unverified)


def test_r3_bash_line_signed_out_passes():
    calls = claude(("Skill", {"skill": "onenote:reader"}, False, "loaded"),
                   ("Bash", {"command": BASH_LINE + " status"}, False, SIGNED_OUT))
    assert lt.status_verdict(calls, lt.call_lines({LINUX}), ELSEWHERE) == ""


def test_r3_quoted_command_word_fails():
    """`'status'` isn't what the skill writes, and Claude's allowed-tools items don't match it."""
    calls = claude(("Skill", {"skill": "onenote:reader"}, False, "loaded"),
                   ("Bash", {"command": BASH_LINE + " 'status'"}, False, SIGNED_OUT))
    assert lt.status_verdict(calls, lt.call_lines({LINUX}), ELSEWHERE) != ""


def test_r3_powershell_line_in_copilot_by_shape(tmp_path):
    """Copilot's log shows no header: the line's shape, with a root inside the loaded folder."""
    root = str(tmp_path).replace("\\", "/")
    calls = copilot(("skill", {"skill": "reader"}, True, ""),
                    ("powershell", {"command": "$PSVersionTable.PSVersion"}, True, "7.4.6"),
                    ("powershell", {"command": "py -3 -I -S -X utf8 '%s/scripts/onenote.py' status" % root},
                     True, SIGNED_OUT))
    assert lt.status_verdict(calls, None, tmp_path) == ""
    calls = copilot(("bash", {"command": "bash '%s/scripts/onenote.sh' status" % root}, True, SIGNED_OUT))
    assert lt.status_verdict(calls, None, tmp_path) == ""
    assert lt.status_verdict(calls, None, tmp_path / "other") == NOT_THE_LINE


def test_r3_a_line_for_another_shell_fails():
    """The bash line run from PowerShell (or the PowerShell line from bash) is not the header's line for it."""
    win = lt.call_lines({WINDOWS})
    calls = copilot(("powershell", {"command": "bash 'C:/Users/u/p/onenote/scripts/onenote.sh' status"}, True,
                     SIGNED_OUT))
    assert lt.status_verdict(calls, win, ELSEWHERE) == NOT_THE_LINE
    assert lt.status_verdict(calls, None, ELSEWHERE) == NOT_THE_LINE
    calls = claude(("Bash", {"command": PWSH_LINE + " status"}, False, SIGNED_OUT))
    assert lt.status_verdict(calls, win, ELSEWHERE) == NOT_THE_LINE


@pytest.mark.parametrize("command", ["cd /tmp && " + BASH_LINE + " status", BASH_LINE + " notebooks",
                                     BASH_LINE + " status --json", BASH_LINE + " status; echo done",
                                     "bash /home/u/p/onenote/scripts/onenote.sh status",
                                     "python3 /home/u/p/onenote/scripts/onenote.py status"])
def test_r3_a_call_not_written_as_the_header_fails(command):
    calls = claude(("Bash", {"command": command}, False, SIGNED_OUT))
    assert lt.status_verdict(calls, lt.call_lines({LINUX}), ELSEWHERE) == NOT_THE_LINE


@pytest.mark.parametrize("command", [BASH_LINE + " signin --device --start", BASH_LINE + " 'signin' '--device'"])
def test_r3_a_sign_in_fails(command):
    calls = claude(("Bash", {"command": BASH_LINE + " status"}, False, SIGNED_OUT),
                   ("Bash", {"command": command}, True, "permission denied"))
    assert lt.status_verdict(calls, lt.call_lines({LINUX}), ELSEWHERE) == \
        "a call ran signin (the check must stay offline)"


def test_r3_only_the_command_field_counts():
    """A description naming the reader is no reader call."""
    calls = copilot(("bash", {"command": "echo hi", "description": "before " + BASH_LINE + " status"}, True, "hi"))
    why = lt.status_verdict(calls, lt.call_lines({LINUX}), ELSEWHERE)
    assert why == "the probed call never happened" and not isinstance(why, lt.Retry)


def test_r3_failed_or_signed_in_status_fails():
    lines = lt.call_lines({LINUX})
    calls = claude(("Bash", {"command": BASH_LINE + " status"}, True, "exit 1"))
    assert lt.status_verdict(calls, lines, ELSEWHERE) == "the status call failed"
    calls = claude(("Bash", {"command": BASH_LINE + " status"}, True,
                    "Claude requested permissions to use Bash, but you haven't granted it yet."))
    assert lt.status_verdict(calls, lines, ELSEWHERE) == "the status call failed (the client refused it: permission)"
    signed_in = '{"account":"personal","source":"ONENOTE_ACCESS_TOKEN","signedIn":true}\n'
    calls = claude(("Bash", {"command": BASH_LINE + " status"}, False, signed_in))
    assert lt.status_verdict(calls, lines, ELSEWHERE) == "the status output doesn't show signedIn false"
    calls = claude(("Bash", {"command": BASH_LINE + " status"}, False, "not json"))
    assert lt.status_verdict(calls, lines, ELSEWHERE) == "the status output doesn't show signedIn false"


def test_r3_signed_out_in_a_list_result():
    """Claude's tool_result content may be a list of text blocks."""
    calls = claude(("Bash", {"command": BASH_LINE + " status"}, False, [{"type": "text", "text": SIGNED_OUT}]))
    assert lt.status_verdict(calls, lt.call_lines({LINUX}), ELSEWHERE) == ""


def test_r3_no_reader_call_is_retried_only_without_other_calls():
    lines = lt.call_lines({LINUX})
    assert isinstance(lt.status_verdict([], lines, ELSEWHERE), lt.Retry)
    assert isinstance(lt.status_verdict(claude(("Skill", {"skill": "onenote:reader"}, False, "")), lines, ELSEWHERE),
                      lt.SkillRetry)
    why = lt.status_verdict(claude(("Bash", {"command": "ls"}, False, "")), lines, ELSEWHERE)
    assert why and not isinstance(why, lt.Retry)


def test_r3_prompt_keeps_it_offline():
    assert "Don't sign in or start a sign-in; if not signed in, just report it." in lt.STATUS


def test_f1_no_header_verdicts():
    assert lt.no_header_verdict("claude", []) == ""
    assert lt.no_header_verdict("claude", None) == ""  # no hook event: no header either
    assert lt.no_header_verdict("claude", [lt.FALLBACK]) == ""  # another plugin's header
    assert lt.no_header_verdict("claude", [LINUX]) == "1 onenote header"
    assert lt.no_header_verdict("copilot", [LINUX, LINUX]) == "2 onenote headers"
    assert lt.no_header_verdict("copilot", []) == ""
    why = lt.no_header_verdict("copilot", None, "no reader call; ")
    assert isinstance(why, lt.Unverified) and why.startswith("no reader call; Copilot's -p log")


class PromptCell:
    """A cell whose prompts replay made-up event logs, one per prompt."""

    def __init__(self, client, logs, home):
        self.client, self.logs, self.home, self.args = client, list(logs), home, []

    def prompt(self, text, log, cwd=None, allow=False, reader=None):
        self.args.append((text, allow, reader))
        self.evs = self.logs.pop(0)
        return 0, (lt.read_copilot if self.client == "copilot" else lt.read_claude)(self.evs)

    def fresh(self, name):
        folder = self.home / name
        folder.mkdir(parents=True)
        return folder


def claude_events(*calls, header=None, plugin_path=None):
    """Claude's event log: init (offering onenote:reader from plugin_path, if given), a SessionStart
    hook_response giving header (if any), then the calls."""
    init = {"type": "system", "subtype": "init", "skills": ["onenote:reader"] if plugin_path else [],
            "plugins": [{"name": "onenote", "path": str(plugin_path)}] if plugin_path else []}
    evs = [init, {"type": "system", "subtype": "hook_response", "hook_id": "h1", "hook_event": "SessionStart",
                  "output": start.header_line(header) if header else ""}]
    for i, (tool, args, err, text) in enumerate(calls):
        evs.append({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": str(i), "name": tool, "input": args}]}})
        evs.append({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": str(i), "is_error": err, "content": text}]}})
    return evs


def loaded_onenote(tmp_path):
    """A loaded folder holding the real session_start.py; its root and the header it gives on this OS."""
    folder = tmp_path / "onenote"
    (folder / "scripts").mkdir(parents=True)
    (folder / "scripts" / "session_start.py").write_bytes((ONENOTE / "scripts" / "session_start.py").read_bytes())
    root = str(folder).replace("\\", "/")
    return folder, root, start.header_text(os.name == "nt", root, sys.version_info)


def test_r2_r1_and_r3_on_made_up_logs(tmp_path):
    folder, root, header = loaded_onenote(tmp_path)
    call = "bash '%s/scripts/onenote.sh' status" % root
    cell = PromptCell("claude", [claude_events(header=header, plugin_path=folder),
                                 claude_events(("Skill", {"skill": "onenote:reader"}, False, "loaded"),
                                               ("Bash", {"command": call}, False, SIGNED_OUT), header=header)],
                      tmp_path)
    assert [c[0] for c in lt.CHECKS["onenote"]] == ["R2", "R1", "R3", "R4", "M1", "M2", "M3"]  # R1, M1 read R2's log
    assert lt.r2_header(cell, folder) == "pass"
    assert lt.r1_offered(cell, folder) == "pass"
    assert lt.r3_status(cell, folder) == "pass"
    assert cell.args[1] == (lt.STATUS_NAMED, False, folder)  # R3 names the skill, with the reader's folder


def test_r3_takes_its_line_from_the_header_seen(tmp_path):
    """In Claude the call line comes from the header in the log, not from the loaded folder."""
    folder, root, header = loaded_onenote(tmp_path)
    other = start.header_text(os.name == "nt", root + "-elsewhere", sys.version_info)
    call = "bash '%s/scripts/onenote.sh' status" % root
    cell = PromptCell("claude", [claude_events(("Skill", {"skill": "onenote:reader"}, False, "loaded"),
                                               ("Bash", {"command": call}, False, SIGNED_OUT), header=other)] * 3,
                      tmp_path)
    assert lt.r3_status(cell, folder) == "fail: %s (1 try)" % NOT_THE_LINE


APPROVAL = "This command requires approval"


def test_r3_claude_approval_wording_is_a_permission_refusal():
    """Claude's other wording for a refused call (first Linux run of the MCP gate)."""
    calls = claude(("Bash", {"command": BASH_LINE + " status"}, True, APPROVAL))
    assert lt.by_client(calls[0])
    assert lt.status_verdict(calls, lt.call_lines({LINUX}), ELSEWHERE) == \
        "the status call failed (the client refused it: permission)"


def test_r3_names_the_skill_and_a_refused_call_fails(tmp_path):
    """R3 names the skill, so a refused call is the gate's answer, not a model's choice to retry: 1 try."""
    assert lt.STATUS_NAMED == "/onenote:reader " + lt.STATUS
    folder, root, header = loaded_onenote(tmp_path)
    refused = claude_events(("Bash", {"command": "bash '%s/scripts/onenote.sh' status" % root}, True, APPROVAL),
                            header=header)
    assert lt.r3_status(PromptCell("claude", [refused] * 2, tmp_path), folder) == \
        "fail: the status call failed (the client refused it: permission) (1 try)"


def test_r3_a_try_with_no_call_is_retried_twice(tmp_path):
    folder, _, header = loaded_onenote(tmp_path)
    cell = PromptCell("claude", [claude_events(header=header)] * 2, tmp_path)
    assert lt.r3_status(cell, folder).endswith("(2 tries)")


def test_r3_without_the_skill_a_sign_in_still_fails_at_once(tmp_path):
    folder, root, header = loaded_onenote(tmp_path)
    signin = claude_events(("Bash", {"command": "bash '%s/scripts/onenote.sh' signin" % root}, True, APPROVAL),
                           header=header)
    assert lt.r3_status(PromptCell("claude", [signin] * 3, tmp_path), folder) == "fail: %s (1 try)" % lt.SIGNIN


def test_r3_a_passing_try_without_the_skill_still_passes(tmp_path):
    """Copilot pre-allows the shell: the header's line run directly passes, as before."""
    folder, root, _ = loaded_onenote(tmp_path)
    evs = [{"type": "tool.execution_start", "data": {"toolCallId": "1", "toolName": "bash", "arguments": {
               "command": "bash '%s/scripts/onenote.sh' status" % root}}},
           {"type": "tool.execution_complete", "data": {"toolCallId": "1", "success": True,
                                                        "result": {"content": SIGNED_OUT}}}]
    assert lt.r3_status(PromptCell("copilot", [evs], tmp_path), folder) == "pass"


def test_r1_verdicts(tmp_path):
    folder, _, header = loaded_onenote(tmp_path)
    cell = PromptCell("claude", [claude_events(header=header, plugin_path=tmp_path / "personal")], tmp_path)
    lt.r2_header(cell, folder)
    assert lt.r1_offered(cell, folder) == \
        "fail: onenote:reader comes from another folder (a skill of the same name?)"
    cell = PromptCell("claude", [claude_events(header=header)], tmp_path)
    lt.r2_header(cell, folder)
    assert lt.r1_offered(cell, folder) == "fail: onenote:reader not offered in the session"
    assert lt.r1_offered(PromptCell("claude", [], tmp_path), folder) == "fail: onenote:reader not offered in the session"


def test_r2_copilot_is_unverified(tmp_path):
    folder, _, _ = loaded_onenote(tmp_path)
    cell = PromptCell("copilot", [[{"type": "assistant.message", "data": {"content": "OK"}}]], tmp_path)
    assert lt.r2_header(cell, folder).startswith("unverified: Copilot's -p log")


def test_f1_on_made_up_logs(tmp_path):
    folder, root, header = loaded_onenote(tmp_path)
    skill = ("Skill", {"skill": "onenote:reader"}, False, "loaded")
    assert lt.f1_raises(PromptCell("claude", [claude_events(skill)], tmp_path / "a"), folder) == "pass"
    guessed = claude_events(skill, ("Bash", {"command": "bash %s/scripts/onenote.sh status" % root}, False,
                                    SIGNED_OUT))
    assert lt.f1_raises(PromptCell("claude", [guessed], tmp_path / "b"), folder) == \
        "fail: a shell call named the reader (1 try)"
    headed = claude_events(skill, header=header)
    assert lt.f1_raises(PromptCell("claude", [headed], tmp_path / "c"), folder) == "fail: 1 onenote header (1 try)"
    copilot_stops = [{"type": "tool.execution_start", "data": {"toolCallId": "1", "toolName": "skill",
                                                               "arguments": {"skill": "reader"}}},
                     {"type": "tool.execution_complete", "data": {"toolCallId": "1", "success": True}}]
    assert lt.f1_raises(PromptCell("copilot", [copilot_stops], tmp_path / "d"), folder).startswith(
        "unverified: no reader call; Copilot's -p log")


def test_f1_needs_the_skill_loaded(tmp_path):
    """A try where the model didn't load the skill proves nothing: retried, 3 tries."""
    folder, _, _ = loaded_onenote(tmp_path)
    cell = PromptCell("claude", [claude_events()] * 3, tmp_path)
    assert lt.f1_raises(cell, folder) == "fail: the model didn't load onenote:reader (3 tries)"
    cell = PromptCell("claude", [claude_events(), claude_events(("Skill", {"skill": "onenote:reader"}, False, ""))],
                      tmp_path / "x")
    assert lt.f1_raises(cell, folder) == "pass (2/3)"


def test_f1_variant_makes_session_start_raise():
    script, change, how, check = lt.VARIANTS["onenote"]["F1"]
    assert (script, how, check) == ("session_start.py", "raises", lt.f1_raises)
    with pytest.raises(RuntimeError):
        exec(compile(change((ONENOTE / "scripts" / "session_start.py").read_bytes()), script, "exec"), {})


def test_reader_prompts_keep_the_skill(tmp_path):
    """Copilot pre-allows only the shell and reaches the folder; Claude pre-allows nothing, so only the skill's
    allowed-tools items approve a call (S1). Both take onenote's MCP tools away (the model answered R3 with the
    server's status tool in the first live run), and keep the skill."""
    args = lt.prompt_args("copilot", "x", reader=tmp_path)
    assert args[-4:] == ["--allow-tool", "shell", "--add-dir", str(tmp_path)]
    i = args.index("--excluded-tools")
    assert args[i + 1:-4] == ["onenote-%s" % t for t in lt.MCP_TOOLS] and "skill" not in args
    claude = lt.prompt_args("claude", "x", reader=tmp_path)
    assert claude == lt.prompt_args("claude", "x") + ["--allowedTools", "Skill", "--disallowedTools",
                                                      "mcp__plugin_onenote_onenote__*"]
    assert not any("Bash" in a for a in claude)


# --- onenote: the MCP gate, M1-M3 ----------------------------------------------------

CLAUDE_STATUS = lt.CLAUDE_MCP + "status"
CLAUDE_PAGE = lt.CLAUDE_MCP + "page"
WANT = dict(lt.M3_WANT)


def status_text(root, signed_in=False, **extra):
    st = dict({"account": "personal", "source": "token file", "signedIn": signed_in, "hint": "x"}, **extra)
    st.setdefault("signinCommand", "bash '%s/scripts/onenote.sh' signin --device" % root)
    return json.dumps(st) + "\n"


def claude_mcp(*calls):
    """Claude events for (tool, input, is_error, result text) MCP calls."""
    evs = []
    for i, (tool, args, err, text) in enumerate(calls):
        evs.append({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": str(i), "name": tool, "input": args}]}})
        evs.append({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": str(i), "is_error": err, "content": [{"type": "text", "text": text}]}]}})
    return evs


def copilot_mcp(*calls, source=".mcp.json"):
    """Copilot events for (tool, arguments, success, result text) MCP calls, timestamped 4 s apart."""
    evs = [{"type": "session.start", "timestamp": "2026-12-13T10:00:00.000Z", "data": {}}]
    for i, (tool, args, ok, text) in enumerate(calls):
        evs.append({"type": "tool.execution_start", "timestamp": "2026-12-13T10:00:01.000Z",
                    "data": {"toolCallId": str(i), "toolName": "onenote-" + tool, "arguments": args,
                             "mcpServerName": "onenote", "mcpToolName": tool, "mcpConfigSource": source}})
        evs.append({"type": "tool.execution_complete", "timestamp": "2026-12-13T10:00:04.400Z",
                    "data": {"toolCallId": str(i), "success": ok, "result": {"content": text}}})
    return evs


def claude_init(tools, status="connected"):
    return [{"type": "system", "subtype": "init", "tools": ["Read"] + list(tools),
             "mcp_servers": [{"name": "plugin:onenote:onenote", "status": status}]}]


NINE = [lt.CLAUDE_MCP + t for t in lt.MCP_TOOLS]


def test_mcp_tools_follow_the_server():
    """The live test's tool list is the server's (T1's tools/list order)."""
    server = load("onenote_mcp_for_live_test", ONENOTE / "scripts" / "mcp_server.py")
    assert list(lt.MCP_TOOLS) == [t["name"] for t in server.TOOLS]


def test_m1_claude_verdicts():
    assert lt.m1_verdict(claude_init(NINE), "claude") == ""
    assert lt.m1_verdict(claude_init(NINE, "pending"), "claude") == ""  # pending, its tools already listed
    why = lt.m1_verdict(claude_init([], "pending"), "claude")
    assert isinstance(why, lt.Unverified) and why.endswith("M2 stands for it")
    assert lt.m1_verdict(claude_init(NINE[:-1]), "claude") == "init lists 8 of the 9 tools and 0 other onenote names"
    assert lt.m1_verdict(claude_init(NINE + [lt.CLAUDE_MCP + "signin"]), "claude") == \
        "init lists 9 of the 9 tools and 1 other onenote names"
    assert lt.m1_verdict(claude_init(NINE, "failed"), "claude") == "the plugin's server is failed"
    assert lt.m1_verdict([{"type": "system", "subtype": "init", "tools": NINE}], "claude") == \
        "init has no mcp_servers entry for the plugin's server"
    assert lt.m1_verdict([], "claude") == "the log has no init event"


def test_m1_copilot_verdicts():
    def loaded(name, count):
        return {"type": "session.mcp_server_tools_loaded", "data": {"serverName": name, "toolCount": count}}
    assert lt.m1_verdict([loaded("github-mcp-server", 30), loaded("onenote", 9)], "copilot") == ""
    assert lt.m1_verdict([loaded("onenote", 8)], "copilot") == "the onenote server loaded 8 tools, not 9"
    why = lt.m1_verdict([loaded("github-mcp-server", 30)], "copilot")
    assert isinstance(why, lt.Unverified) and lt.entry(why).startswith("unverified: ")


def test_m2_passes_in_each_client(tmp_path):
    root = str(tmp_path).replace("\\", "/")
    calls = lt.mcp_calls(claude_mcp((CLAUDE_STATUS, {}, False, status_text(root))))
    assert lt.m2_verdict(calls, "claude", tmp_path) == ""
    pwsh = "py -3 -I -S -X utf8 '%s/scripts/onenote.py' signin --device" % root
    calls = lt.mcp_calls(copilot_mcp(("status", {}, True, status_text(root, signinCommand=pwsh))))
    assert lt.m2_verdict(calls, "copilot", tmp_path) == ""


def test_m2_failures(tmp_path):
    root = str(tmp_path).replace("\\", "/")

    def why(text, ok=True, tool=CLAUDE_STATUS, loaded=tmp_path):
        return lt.m2_verdict(lt.mcp_calls(claude_mcp((tool, {}, not ok, text))), "claude", loaded)
    assert why(status_text(root, signed_in=True)) == "status doesn't show signedIn false"
    assert why(status_text(root, error="no such folder")) == \
        "status has an error field (the server's state folder, config or Python)"
    assert why(status_text(root), loaded=tmp_path / "other") == "signinCommand's path isn't inside the loaded folder"
    assert why(status_text(root, signinCommand=None)) == "status has no signinCommand with a path"
    assert why("onenote: internal error (KeyError)\n", ok=False) == "the status call failed"
    assert why("not json") == "the status result isn't the reader's status JSON"
    assert why("{}", tool=lt.CLAUDE_MCP + "notebooks") == "no call of " + CLAUDE_STATUS
    assert why("{}", tool=lt.CLAUDE_MCP + "signin") == "a call named signin"
    assert why(PERMISSION, ok=False) == "the status call failed (the client refused it: permission)"
    no_result = lt.mcp_calls(claude_mcp((CLAUDE_STATUS, {}, False, "x"))[:1])
    assert lt.m2_verdict(no_result, "claude", tmp_path) == "the status call has no result"
    retry = lt.m2_verdict(lt.mcp_calls(claude(("ToolSearch", {"query": "onenote"}, False, ""))), "claude", tmp_path)
    assert isinstance(retry, lt.Retry)


def test_mcp_calls_ignore_other_tools():
    evs = claude_mcp(("Bash", {"command": "ls"}, False, ""), (CLAUDE_STATUS, {}, False, "{}"))
    assert [c["tool"] for c in lt.mcp_calls(evs)] == ["status"]
    evs = copilot_mcp(("page", {"id": "x"}, False, "onenote: no"))
    assert [(c["tool"], c["ok"], c["source"]) for c in lt.mcp_calls(evs)] == [("page", False, ".mcp.json")]


def test_first_call_time_and_config_label(tmp_path):
    evs = copilot_mcp(("status", {}, True, "{}"))
    assert lt.first_call_seconds(evs, lt.mcp_calls(evs)[0]) == 4
    assert lt.first_call_seconds(claude_mcp((CLAUDE_STATUS, {}, False, "{}")), {"end": None}) is None
    assert lt.stamp("2026-12-13T11:00:00+01:00") == lt.stamp("2026-12-13T10:00:00Z") == lt.stamp(1797156000000)
    (tmp_path / ".github").mkdir()
    assert lt.config_label(str(tmp_path / ".github" / "mcp.json"), tmp_path) == "config .github/mcp.json"
    assert lt.config_label(str(tmp_path / "x.json"), tmp_path / ".github") == "config from outside the loaded folder"
    assert lt.config_label("plugin", tmp_path) == "config plugin"
    assert lt.config_label(".github/mcp.json", tmp_path) == "config .github/mcp.json"  # relative: the loaded folder's
    assert lt.config_label("../x/.mcp.json", tmp_path) == "config from outside the loaded folder"
    assert lt.config_label(None, tmp_path).startswith("config source not in the log")


def claude_capture(**inp):
    """A Claude-compatible PreToolUse payload (Claude, and Copilot's PascalCase event)."""
    tool = inp.pop("tool", CLAUDE_PAGE)
    return json.dumps({"session_id": "s-1", "transcript_path": "/home/u/t.jsonl", "cwd": "/home/u/w",
                       "hook_event_name": "PreToolUse", "tool_name": tool, "tool_use_id": "t-1",
                       "tool_input": inp or WANT})


def copilot_capture(args):
    """Copilot's native preToolUse payload."""
    return json.dumps({"sessionId": "s-1", "timestamp": 1797156000000, "cwd": "/home/u/w", "toolName": "onenote-page",
                       "toolArgs": args})


def test_m3_passes_in_each_client_shape():
    calls = lt.mcp_calls(claude_mcp((CLAUDE_PAGE, WANT, True, "onenote: usage")))
    why, payload = lt.m3_verdict([claude_capture()], calls, "claude", WANT, 1)
    assert why == "" and payload["tool_input"] == WANT
    calls = lt.mcp_calls(copilot_mcp(("page", WANT, False, "onenote: usage")))
    why, payload = lt.m3_verdict([claude_capture(tool="onenote-page")], calls, "copilot", WANT, 1)
    assert why == "" and payload["tool_input"] == WANT  # the gate: Copilot's Claude-compatible PreToolUse
    for args in (WANT, json.dumps(WANT)):  # native preToolUse: toolArgs as an object or a JSON string
        why, payload = lt.m3_verdict([copilot_capture(args)], calls, "copilot", WANT, 1, native=True)
        assert why == "" and payload["toolArgs"] == args


def test_m3_copilot_gate_needs_the_claude_compatible_payload():
    """A native preToolUse payload doesn't pass the gate, and a PascalCase one doesn't count as native."""
    calls = lt.mcp_calls(copilot_mcp(("page", WANT, False, "")))
    assert lt.m3_verdict([copilot_capture(WANT)], calls, "copilot", WANT, 1) == \
        ("no PreToolUse for the plugin's MCP tool (gate)", None)
    assert lt.m3_verdict([claude_capture(tool="onenote-page")], calls, "copilot", WANT, 1, native=True) == \
        ("no preToolUse for the plugin's MCP tool", None)
    assert lt.m3_verdict([claude_capture()], calls, "copilot", WANT, 1)[0].startswith("no PreToolUse")


def test_m3_gate_failures():
    calls = lt.mcp_calls(claude_mcp((CLAUDE_PAGE, WANT, True, "onenote: usage")))
    other = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "ToolSearch", "tool_input": {}})
    assert lt.other_tools([other, claude_capture(), "not json"]) == 1
    assert lt.m3_verdict([other], calls, "claude", WANT, 1) == ("no PreToolUse for the plugin's MCP tool (gate)", None)
    assert lt.m3_verdict([], calls, "claude", WANT, 0) == \
        ("the capture hook never fired in this cell (harness, not the gate)", None)
    bare = json.dumps({"hook_event_name": "PreToolUse", "tool_name": CLAUDE_PAGE})
    why, payload = lt.m3_verdict([bare], calls, "claude", WANT, 1)
    assert why == "PreToolUse payload has no tool input (gate)" and payload is not None
    assert lt.m3_verdict([claude_capture()] * 2, calls, "claude", WANT, 1)[0] == \
        "2 PreToolUse captures of 1 page call"


def test_m3_two_page_calls_are_retried():
    calls = lt.mcp_calls(claude_mcp((CLAUDE_PAGE, WANT, True, ""), (CLAUDE_PAGE, WANT, True, "")))
    why, payload = lt.m3_verdict([claude_capture()] * 2, calls, "claude", WANT, 1)
    assert isinstance(why, lt.Retry) and why == "the model called page 2 times" and payload is None


def test_m3_inputs_and_log_must_match():
    calls = lt.mcp_calls(claude_mcp((CLAUDE_PAGE, WANT, True, "")))
    changed = dict(WANT, out_dir="/home/u/.cache/onenote-lt/out")
    assert lt.m3_verdict([claude_capture(**changed)], calls, "claude", WANT, 1)[0] == \
        "the captured input doesn't hold id, out_dir, walk as given"
    calls = lt.mcp_calls(claude_mcp((CLAUDE_PAGE, changed, True, "")))
    assert lt.m3_verdict([claude_capture()], calls, "claude", WANT, 1)[0] == \
        "the event log has no page call with the captured input"
    calls = lt.mcp_calls(claude_mcp((CLAUDE_STATUS, {}, False, "")))
    assert lt.m3_verdict([claude_capture()], calls, "claude", WANT, 1) == ("no call of " + CLAUDE_PAGE, None)
    why, payload = lt.m3_verdict([claude_capture()], [], "claude", WANT, 1)
    assert isinstance(why, lt.Retry) and payload is None


def test_m3_prompt_holds_the_values():
    for v in WANT.values():
        assert "`%s`" % v in lt.M3_PROMPT
    assert WANT == {"id": "0-abc!1-x", "out_dir": "~/.cache/onenote-lt/out", "walk": "~/.cache/onenote-lt/walk.tsv"}


HOME = "C:\\Users\\Username\\x"


def fake_short(p):
    return "C:\\Users\\USERNA~1\\x" if str(p) == HOME else ""


def test_redact_payload_keeps_the_allowlist_only():
    payload = json.loads(claude_capture())
    payload.update(n=3, flag=True, nested={"a": "b"}, items=["x"], none=None)
    out = json.loads(lt.redact_payload(payload, lt.secret_spellings([HOME], ["Username"], fake_short)))
    assert {k: out[k] for k in ("hook_event_name", "tool_name", "tool_input")} == \
        {"hook_event_name": "PreToolUse", "tool_name": CLAUDE_PAGE, "tool_input": WANT}
    assert out["session_id"] == out["transcript_path"] == out["cwd"] == "<redacted>"
    assert (out["n"], out["flag"], out["nested"], out["items"], out["none"]) == (0, False, {}, [], None)
    copilot = json.loads(lt.redact_payload(json.loads(copilot_capture(WANT)), []))
    assert copilot["toolArgs"] == WANT and copilot["timestamp"] == 0 and copilot["toolName"] == "onenote-page"


@pytest.mark.parametrize("spelling", ["C:/Users/Username/x/w", "/c/Users/Username/x", "C:\\Users\\USERNA~1\\x",
                                      "c:\\users\\USERNAME\\X", "C:\\\\Users\\\\Username\\\\x", "user Username"])
def test_redact_payload_catches_every_spelling(spelling):
    secrets = lt.secret_spellings([HOME], ["Username", "u"], fake_short)
    payload = {"hook_event_name": "PreToolUse", "tool_name": CLAUDE_PAGE, "tool_input": {"out_dir": spelling}}
    assert lt.redact_payload(payload, secrets) is None
    # outside the allowlist the value is replaced, so it can't leak
    assert lt.redact_payload({"cwd": spelling, "tool_input": WANT}, secrets) is not None


def test_secret_spellings():
    s = lt.secret_spellings([HOME], ["Username", "u"], fake_short)
    assert "/c/Users/Username/x" in s and "C:\\Users\\USERNA~1\\x" in s and "Username" in s
    assert "u" not in s  # too short to check on its own: the folder spellings cover it


def test_mcp_prompts_leave_only_mcp():
    args = lt.prompt_args("copilot", "x", mcp=True)
    allow = [args[i + 1] for i, a in enumerate(args) if a == "--allow-tool"]
    assert allow == ["onenote(%s)" % t for t in lt.MCP_TOOLS]
    assert args[args.index("--excluded-tools"):] == ["--excluded-tools", "skill", "bash", "powershell"]
    assert lt.prompt_args("claude", "x", mcp=True)[-4:] == \
        ["--allowedTools", "mcp__plugin_onenote_onenote__*", "--disallowedTools", "Skill,Bash,PowerShell"]


def test_capture_script_writes_stdin_and_never_decides(tmp_path):
    script = tmp_path / "capture.py"
    script.write_bytes(lt.CAPTURE)
    (tmp_path / "caps").mkdir()
    for data in (b'{"a": 1}', "{\"b\": \"M\u00f8de\"}\r\n".encode("utf-8")):
        p = subprocess.run([sys.executable, "-I", "-S", str(script), str(tmp_path / "caps")], input=data,
                           capture_output=True)
        assert (p.returncode, p.stdout, p.stderr) == (0, b"", b"")
    assert (tmp_path / "caps" / "1.json").read_bytes() == b'{"a": 1}'
    assert (tmp_path / "caps" / "2.json").read_bytes() == "{\"b\": \"M\u00f8de\"}\r\n".encode("utf-8")
    p = subprocess.run([sys.executable, "-I", "-S", str(script), str(tmp_path / "missing")], input=b"{}",
                       capture_output=True)
    assert (p.returncode, p.stdout) == (0, b"")


def test_capture_lines_quote_each_shell():
    bash, pwsh = lt.capture_lines("C:\\Py\\python.exe", "C:\\a b\\capture.py", "/x/it's")
    assert bash == "'C:/Py/python.exe' '-I' '-S' 'C:/a b/capture.py' '/x/it'\\''s'"
    assert "::new('C:\\Py\\python.exe')" in pwsh and "'C:\\a b\\capture.py', '/x/it''s'" in pwsh
    assert pwsh.endswith("exit 0")


@pytest.mark.parametrize("client", ["claude", "copilot"])
def test_install_capture_in_the_profile(tmp_path, client):
    conf = lt.install_capture(tmp_path, client, tmp_path / "home")
    assert (tmp_path / "capture.py").read_bytes() == lt.CAPTURE and (tmp_path / "captures").is_dir()
    py = lt.sh_quote(os.path.abspath(sys.executable).replace("\\", "/")) + " '-I' '-S' "
    if client == "claude":
        written = json.loads((tmp_path / "home" / "settings.json").read_text(encoding="utf-8"))
        [group] = written["hooks"]["PreToolUse"]
        assert "matcher" not in group and group["hooks"][0]["type"] == "command"
        assert group["hooks"][0]["command"].startswith(py) and not (tmp_path / "captures-native").exists()
    else:
        written = json.loads((tmp_path / "home" / "hooks" / "capture.json").read_text(encoding="utf-8"))
        assert written["version"] == 1 and sorted(written["hooks"]) == ["PreToolUse", "preToolUse"]
        for event, folder in lt.CAPTURE_DIRS.items():  # one folder per event, so each payload says its event
            [hook] = written["hooks"][event]
            assert "matcher" not in hook and hook["powershell"].endswith("exit 0")
            assert hook["bash"].startswith(py) and hook["bash"].endswith(" || true")
            assert lt.sh_quote(str(tmp_path / folder).replace("\\", "/")) in hook["bash"]
            assert (tmp_path / folder).is_dir()
    assert written == conf and lt.capture_installed(tmp_path / "home", client, conf)


@pytest.mark.parametrize("client", ["claude", "copilot"])
def test_capture_hook_lost_after_install_is_seen(tmp_path, client):
    conf = lt.install_capture(tmp_path, client, tmp_path / "home")
    f = lt.hook_file(tmp_path / "home", client)
    kept = json.loads(f.read_text(encoding="utf-8"))
    kept["enabledPlugins"] = {"onenote@aitchbar-ai-tools": True}  # what an install adds: fine
    f.write_text(json.dumps(kept), encoding="utf-8")
    assert lt.capture_installed(tmp_path / "home", client, conf)
    f.write_text(json.dumps({"enabledPlugins": {}}), encoding="utf-8")  # the hooks rewritten away
    assert not lt.capture_installed(tmp_path / "home", client, conf)
    f.unlink()
    assert not lt.capture_installed(tmp_path / "home", client, conf)


def test_uv_dirs_without_uv(tmp_path):
    assert lt.uv_dirs({"PATH": str(tmp_path)}, str(tmp_path)) == {}


@pytest.mark.parametrize("user", ["example", "Bjørn"])
def test_py_config_points_at_the_installed_pythons(tmp_path, monkeypatch, user):
    prefix = tmp_path / user / "Python" / "pythoncore-3.13-64"
    prefix.mkdir(parents=True)
    seen, listed = [], json.dumps({"versions": [{"prefix": str(prefix)}, {"prefix": "other"}]})  # ASCII, as py's
    monkeypatch.setattr(lt, "run", lambda cmd, env, cwd, timeout=lt.TIMEOUT:
                        seen.append((cmd, env)) or (0, "a notice\r\n%s\r\n" % listed, ""))
    out = lt.py_config({"PATH": "p"}, tmp_path)
    assert seen == [(["py", "list", "--only-managed", "--one", "-f=json"], {"PATH": "p"})]
    assert list(out) == ["PYTHON_MANAGER_CONFIG"] and lt.inside(out["PYTHON_MANAGER_CONFIG"], tmp_path)
    with open(out["PYTHON_MANAGER_CONFIG"], encoding="utf-8") as f:
        assert json.load(f) == {"install_dir": str(prefix.parent), "automatic_install": False}


@pytest.mark.parametrize("rc, text", [
    (127, '{"versions": [{"prefix": "."}]}'), (1, '{"versions": [{"prefix": "."}]}'), (0, ""), (0, "Python 3.13\n"),
    (0, '{"versions": []}'), (0, "[1]"), (0, '{"versions": [{"prefix": null}]}'),
    (0, '{"versions": [{"prefix": "no such folder"}]}'),
], ids=["no-py", "legacy-launcher", "empty", "not-json", "no-versions", "other-json", "no-prefix", "not-a-folder"])
def test_py_config_without_the_install_manager(tmp_path, monkeypatch, rc, text):
    monkeypatch.setattr(lt, "run", lambda cmd, env, cwd, timeout=lt.TIMEOUT: (rc, text, ""))
    assert lt.py_config({}, tmp_path) == {} and list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("plugin, folder", [("proton", "userhome"), ("onenote", "readerstate")])
def test_cell_finds_the_installed_pythons_with_its_folders_moved(tmp_path, monkeypatch, plugin, folder):
    """The Python install manager's py works in a cell, with automatic installs switched off; LOCALAPPDATA stays
    the scratch folder, and proton's MCP prompts keep the user's own environment."""
    for k in ("PYTHON_MANAGER_CONFIG", "PYTHON_MANAGER_AUTOMATIC_INSTALL"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(lt, "PY_ENV", {"PYTHON_MANAGER_CONFIG": "pymanager.json"})
    monkeypatch.setattr(lt, "run", lambda cmd, env, cwd, timeout=lt.TIMEOUT: (0, "", ""))  # onenote: uv --version
    cell = lt.Cell("claude", "current", "clone", tmp_path, plugin, "0" * 40, "main", tmp_path / "clone")
    assert cell.env["PYTHON_MANAGER_CONFIG"] == "pymanager.json"
    assert cell.env["PYTHON_MANAGER_AUTOMATIC_INSTALL"] == "false"
    assert cell.env["LOCALAPPDATA"] == str(cell.home / folder)
    if plugin == "proton":
        assert not [k for k in cell.mcp_env if k.startswith("PYTHON_MANAGER_")]
    else:
        assert cell.mcp_env is cell.env


class McpCell:
    """A cell whose MCP prompts replay made-up event logs, each with the captures its hook would have written."""

    def __init__(self, client, tmp_path, logs, path=None):
        self.client, self.version, self.route = client, "current", "clone"
        self.home = tmp_path / "scratch" / "cell"
        for folder in lt.CAPTURE_DIRS.values():
            (self.home / folder).mkdir(parents=True)
        self.logs, self.prompts, self.logged = list(logs), [], []
        self.env = {"PATH": path if path is not None else os.pathsep.join([str(tmp_path / "bin")])}
        (tmp_path / "bin").mkdir(exist_ok=True)
        uv = tmp_path / "bin" / ("uv.exe" if os.name == "nt" else "uv")
        uv.write_bytes(b"")
        uv.chmod(0o755)

    def prompt(self, text, log, cwd=None, allow=False, reader=None, mcp=False):
        self.prompts.append((text, mcp))
        self.evs, caps = self.logs.pop(0)
        for folder, texts in (caps.items() if isinstance(caps, dict) else [("captures", caps)]):
            for i, c in enumerate(texts, 1):
                (self.home / folder / ("%d.json" % i)).write_text(c, encoding="utf-8")
        return 0, {}

    def fresh(self, name):
        folder = self.home / name
        folder.mkdir()
        return folder

    def cli(self, *args, timeout=None, cwd=None):
        return 0, "", ""

    def log(self, step, text):
        self.logged.append((step, text))


def test_m_checks_need_uv(tmp_path):
    cell = McpCell("claude", tmp_path, [], path=str(tmp_path / "empty"))
    for check in (lt.m1_listed, lt.m2_status, lt.m3_capture):
        assert check(cell, tmp_path) == "fail: no uv on PATH"


def test_m1_reads_r2s_log(tmp_path):
    folder, _, header = loaded_onenote(tmp_path)
    evs = claude_events(header=header, plugin_path=folder)
    evs[0].update(claude_init(NINE)[0], skills=evs[0]["skills"])
    cell = PromptCell("claude", [evs], tmp_path)
    assert lt.r2_header(cell, folder) == "pass"
    cell.env = McpCell("claude", tmp_path, []).env  # a PATH with uv on it
    assert lt.m1_listed(cell, folder) == "pass"


def test_m2_notes_time_and_config(tmp_path):
    root = str(tmp_path).replace("\\", "/")
    retry = (claude_mcp(), [])
    cell = McpCell("copilot", tmp_path, [retry, (copilot_mcp(("status", {}, True, status_text(root)), source="plugin"),
                                                [])])
    assert lt.m2_status(cell, tmp_path) == "pass (2/2, first call 4 s; config plugin)"
    assert cell.prompts == [(lt.M2_PROMPT, True)] * 2
    assert ("M2 mcpConfigSource", "'plugin'") in cell.logged


def test_m3_writes_the_redacted_payload(tmp_path):
    caps = [json.dumps({"tool_name": "ToolSearch", "tool_input": {}}), claude_capture()]
    cell = McpCell("claude", tmp_path, [(claude_mcp((CLAUDE_PAGE, WANT, True, "onenote: usage")), caps)])
    (cell.home / "captures" / "9.json").write_text("{}", encoding="utf-8")  # an earlier prompt's: cleared
    assert lt.m3_capture(cell, tmp_path) == "pass"
    out = json.loads((cell.home.parent / "M3-claude-current-clone-PreToolUse-payload.json").read_text(encoding="utf-8"))
    assert out["tool_input"] == WANT and out["cwd"] == "<redacted>"
    assert not list(cell.home.glob("captures/9.json"))


def test_m3_hook_counted_from_earlier_prompts(tmp_path):
    """Captures of other tools from earlier prompts in the cell show the hook fires: a missing page capture is
    then the gate's failure; with none at all, the harness's."""
    logs = [(claude_mcp((CLAUDE_PAGE, WANT, True, "")), [])] * 2
    cell = McpCell("claude", tmp_path / "a", logs)
    assert lt.m3_capture(cell, tmp_path) == \
        "fail: the capture hook never fired in this cell (harness, not the gate) (1 try)"
    cell = McpCell("claude", tmp_path / "b", logs)
    (cell.home / "captures" / "1.json").write_text(claude_capture(tool="Skill", skill="onenote:reader"),
                                                   encoding="utf-8")
    assert lt.m3_capture(cell, tmp_path) == "fail: no PreToolUse for the plugin's MCP tool (gate) (1 try)"


def test_m3_copilot_gate_and_native_evidence(tmp_path):
    other = json.dumps({"tool_name": "report_intent", "tool_input": {}})
    pascal = claude_capture(tool="onenote-page")
    evs = copilot_mcp(("page", WANT, False, "onenote: usage"))
    cell = McpCell("copilot", tmp_path / "a", [(evs, {"captures": [other, pascal],
                                                      "captures-native": [copilot_capture(WANT)]})])
    assert lt.m3_capture(cell, tmp_path) == "pass (native preToolUse: captured)"
    names = sorted(f.name for f in cell.home.parent.glob("M3-*"))
    assert names == ["M3-copilot-current-clone-PreToolUse-payload.json",
                     "M3-copilot-current-clone-preToolUse-native-payload.json"]
    # the native capture missing is recorded, not a gate; the PascalCase one missing fails
    cell = McpCell("copilot", tmp_path / "b", [(evs, {"captures": [other, pascal], "captures-native": []})])
    assert lt.m3_capture(cell, tmp_path) == \
        "pass (native preToolUse: the capture hook never fired in this cell (harness, not the gate))"
    cell = McpCell("copilot", tmp_path / "c", [(evs, {"captures": [other],
                                                      "captures-native": [copilot_capture(WANT)]})])
    assert lt.m3_capture(cell, tmp_path) == "fail: no PreToolUse for the plugin's MCP tool (gate) (1 try)"
    assert [f.name for f in (tmp_path / "c" / "scratch").glob("M3-*")] == \
        ["M3-copilot-current-clone-preToolUse-native-payload.json"]


def test_m3_failed_payload_is_named_so(tmp_path):
    changed = dict(WANT, walk="~/.cache/elsewhere.tsv")
    cell = McpCell("claude", tmp_path, [(claude_mcp((CLAUDE_PAGE, WANT, True, "")), [claude_capture(**changed)])])
    assert lt.m3_capture(cell, tmp_path).startswith("fail: the captured input doesn't hold")
    assert [f.name for f in cell.home.parent.glob("M3-*")] == ["M3-claude-current-clone-PreToolUse-payload.FAILED.json"]


def test_m3_unclean_payload_is_not_written(tmp_path):
    home = str(lt.Path.home())
    leaked = dict(WANT, out_dir=home + "/.cache/onenote-lt/out")
    cell = McpCell("claude", tmp_path, [(claude_mcp((CLAUDE_PAGE, leaked, True, "")), [claude_capture(**leaked)])])
    assert lt.m3_capture(cell, tmp_path) == \
        "fail: the captured input doesn't hold id, out_dir, walk as given; payload not clean, not written (1 try)"
    assert not list(cell.home.parent.glob("M3-*"))


# --- R4: whether the model picks the skill unasked (recorded) ---------------

def r4_cell(tmp_path, *logs):
    return PromptCell("claude", list(logs), tmp_path)


def test_r4_skill_loaded_passes_with_the_unnamed_prompt(tmp_path):
    folder, _, header = loaded_onenote(tmp_path)
    cell = r4_cell(tmp_path, claude_events(("Skill", {"skill": "onenote:reader"}, False, "loaded"), header=header))
    assert lt.r4_chooses(cell, folder) == "pass"
    assert cell.args[0] == (lt.STATUS, False, folder)


def test_r4_a_miss_is_recorded_not_failed(tmp_path):
    folder, root, header = loaded_onenote(tmp_path)
    direct = claude_events(("Bash", {"command": "bash '%s/scripts/onenote.sh' status" % root}, True, APPROVAL),
                           header=header)
    entry = lt.r4_chooses(r4_cell(tmp_path / "a", direct, direct, direct), folder)
    assert entry == "recorded: the model didn't load onenote:reader; it ran the reader itself (3 tries)"
    entry = lt.r4_chooses(r4_cell(tmp_path / "b", *[claude_events(header=header)] * 3), folder)
    assert entry == "recorded: the model didn't load onenote:reader (3 tries)"
    loads = claude_events(("Skill", {"skill": "onenote:reader"}, False, "loaded"), header=header)
    assert lt.r4_chooses(r4_cell(tmp_path / "c", direct, loads), folder) == "pass (2/3)"


def test_r4_a_sign_in_fails(tmp_path):
    folder, root, header = loaded_onenote(tmp_path)
    signin = claude_events(("Bash", {"command": "bash '%s/scripts/onenote.sh' signin" % root}, True, APPROVAL),
                           header=header)
    assert lt.r4_chooses(r4_cell(tmp_path, signin), folder) == "fail: %s (1 try)" % lt.SIGNIN


# --- proton: the MCP gate, M1-M4 -------------------------------------------------------

P_STATUS = lt.claude_prefix("proton") + "status"
P_LIST = lt.claude_prefix("proton") + "list"
P_CHANGED = lt.claude_prefix("proton") + "changed"
SIX = [lt.claude_prefix("proton") + t for t in lt.PROTON_TOOLS]
LIST_PATH = "/my-files/a b/it's here"
OK = "proton: ok: 0.0.0-fake; syntax as recorded; signed in\n"
REFUSAL = ("proton: the CLI is installed (0.0.0-fake) but can't list the drive; sign in by hand in a terminal: "
           "proton-drive auth login. CLI said: not signed in\n")
NOT_FOUND = "proton: 'proton-drive' not found on PATH (README: install the CLI).\n"


def copilot_proton(*calls, start="2026-12-15T10:00:01.000Z", end="2026-12-15T10:00:04.400Z"):
    """Copilot events for (tool, arguments, success, result text) calls of the proton server."""
    evs = [{"type": "session.start", "timestamp": "2026-12-15T10:00:00.000Z", "data": {}}]
    for i, (tool, args, ok, text) in enumerate(calls):
        evs.append({"type": "tool.execution_start", "timestamp": start,
                    "data": {"toolCallId": str(i), "toolName": "proton-" + tool, "arguments": args,
                             "mcpServerName": "proton", "mcpToolName": tool, "mcpConfigSource": "plugin"}})
        if ok is not None:
            evs.append({"type": "tool.execution_complete", "timestamp": end,
                        "data": {"toolCallId": str(i), "success": ok, "result": {"content": text}}})
    return evs


def p_calls(evs):
    return lt.mcp_calls(evs, "proton")


def test_proton_tools_are_drive_ops():
    drive = load("proton_drive_for_live_test", PLUGIN / "scripts" / "drive.py")
    assert sorted(lt.PROTON_TOOLS) == sorted(drive.OPS) and len(lt.PROTON_TOOLS) == 6
    assert lt.SERVERS == {"onenote": lt.MCP_TOOLS, "proton": lt.PROTON_TOOLS}
    assert lt.claude_prefix("onenote") == lt.CLAUDE_MCP and P_STATUS == "mcp__plugin_proton_proton__status"


def test_proton_mcp_prompts_leave_only_its_mcp():
    args = lt.prompt_args("copilot", "x", mcp="proton")
    allow = [args[i + 1] for i, a in enumerate(args) if a == "--allow-tool"]
    assert allow == ["proton(%s)" % t for t in lt.PROTON_TOOLS]
    assert args[args.index("--excluded-tools"):] == ["--excluded-tools", "skill", "bash", "powershell"]
    assert lt.prompt_args("claude", "x", mcp="proton")[-4:] == \
        ["--allowedTools", "mcp__plugin_proton_proton__*", "--disallowedTools", "Skill,Bash,PowerShell"]


def test_guard_probes_take_protons_mcp_tools_away():
    """With the fake first on PATH in a guard probe, a server call could run it: the probes drop the six tools."""
    probe = lt.prompt_args("copilot", "x", allow=True)
    i = probe.index("--excluded-tools")
    assert probe[i:] == ["--excluded-tools", "skill"] + ["proton-%s" % t for t in lt.PROTON_TOOLS]
    probe = lt.prompt_args("claude", "x", allow=True)
    assert probe[probe.index("--disallowedTools"):] == ["--disallowedTools", "Skill,mcp__plugin_proton_proton__*"]


def test_proton_m1_verdicts():
    def init(tools, status="connected"):
        return [{"type": "system", "subtype": "init", "tools": ["Read"] + list(tools),
                 "mcp_servers": [{"name": "plugin:proton:proton", "status": status}]}]
    assert lt.m1_verdict(init(SIX), "claude", "proton") == ""
    assert lt.m1_verdict(init(SIX[:-1]), "claude", "proton") == "init lists 5 of the 6 tools and 0 other proton names"
    assert lt.m1_verdict(init(SIX + [lt.claude_prefix("proton") + "upload"]), "claude", "proton") == \
        "init lists 6 of the 6 tools and 1 other proton names"
    assert lt.m1_verdict(init(SIX, "failed"), "claude", "proton") == "the plugin's server is failed"
    assert lt.m1_verdict(claude_init(NINE), "claude", "proton") == \
        "init has no mcp_servers entry for the plugin's server"

    def loaded(name, count):
        return {"type": "session.mcp_server_tools_loaded", "data": {"serverName": name, "toolCount": count}}
    assert lt.m1_verdict([loaded("onenote", 9), loaded("proton", 6)], "copilot", "proton") == ""
    assert lt.m1_verdict([loaded("proton", 9)], "copilot", "proton") == "the proton server loaded 9 tools, not 6"
    why = lt.m1_verdict([loaded("onenote", 9)], "copilot", "proton")
    assert isinstance(why, lt.Unverified) and "proton server" in why


def test_mcp_calls_per_server():
    evs = claude_mcp((CLAUDE_STATUS, {}, False, "{}"), (P_STATUS, {}, False, OK))
    assert [c["tool"] for c in lt.mcp_calls(evs)] == ["status"] and lt.mcp_calls(evs)[0]["result"].count("{}")
    assert [(c["tool"], c["ok"]) for c in p_calls(evs)] == [("status", True)]
    evs = copilot_proton(("list", {"path": "/a"}, False, "proton: no")) + copilot_mcp(("page", {}, False, ""))
    assert [(c["tool"], c["source"], c["start"]) for c in p_calls(evs)] == \
        [("list", "plugin", "2026-12-15T10:00:01.000Z")]


def test_proton_m2_both_states_pass():
    why = lt.proton_status_verdict(p_calls(claude_mcp((P_STATUS, {}, False, OK))), "claude")
    assert isinstance(why, lt.Passed) and why == lt.SIGNED_IN
    why = lt.proton_status_verdict(p_calls(claude_mcp((P_STATUS, {}, True, REFUSAL))), "claude")
    assert isinstance(why, lt.Passed) and why == lt.SIGNED_OUT
    why = lt.proton_status_verdict(p_calls(copilot_proton(("status", {}, False, REFUSAL))), "copilot")
    assert why == lt.SIGNED_OUT
    why = lt.proton_status_verdict(p_calls(copilot_proton(("status", {}, True, REFUSAL))), "copilot")
    assert isinstance(why, lt.Passed) and why == lt.SIGNED_OUT + " (success flag set)"


def test_proton_m2_failures():
    def why(text, err=False, tool=P_STATUS):
        return lt.proton_status_verdict(p_calls(claude_mcp((tool, {}, err, text))), "claude")
    assert why(NOT_FOUND, err=True) == "proton-drive not found on the client's PATH"
    assert why(OK, err=True) == "the status result isn't drive.py's"  # signed in, but an error result
    assert why(REFUSAL) == lt.SIGNED_OUT + " (success flag set)"  # the refusal passes whatever the flag
    assert why("proton: internal error (KeyError)\n", err=True) == "the status result isn't drive.py's"
    assert why(PERMISSION, err=True) == "the status call failed (the client refused it: permission)"
    assert why("[]", tool=P_LIST) == "no call of " + P_STATUS
    no_result = p_calls(claude_mcp((P_STATUS, {}, False, OK))[:1])
    assert lt.proton_status_verdict(no_result, "claude") == "the status call has no result"
    assert lt.proton_status_verdict(p_calls(copilot_proton(("list", {}, True, "[]"))), "copilot") == \
        "no call of proton-status"
    retry = lt.proton_status_verdict(p_calls(claude_mcp((CLAUDE_STATUS, {}, False, "{}"))), "claude")
    assert isinstance(retry, lt.Retry)


def list_capture(args, client="claude", native=False):
    """A PreToolUse payload of proton's list: Claude-compatible, or Copilot's native preToolUse."""
    if native:
        return json.dumps({"sessionId": "s-1", "cwd": "/home/u/w", "toolName": "proton-list", "toolArgs": args})
    return json.dumps({"session_id": "s-1", "cwd": "/home/u/w", "hook_event_name": "PreToolUse",
                       "tool_name": lt.mcp_name(client, "proton", "list"), "tool_input": args})


STATUS_CAPTURE = json.dumps({"hook_event_name": "PreToolUse", "tool_name": P_STATUS, "tool_input": {}})


def test_proton_m3_verdicts_from_the_capture():
    want = lt.list_args(LIST_PATH)

    def why(caps, *calls, client="claude", fired=1, native=False):
        evs = claude_mcp(*calls) if client == "claude" else copilot_proton(*calls)
        return lt.m3_verdict(caps, p_calls(evs), client, want, fired, native, "proton", "list")[0]
    assert why([list_capture(want)], (P_LIST, want, False, "[]")) == ""
    assert why([list_capture(want, "copilot")], ("list", want, True, "[]"), client="copilot") == ""
    for args in (want, json.dumps(want)):
        assert why([list_capture(args, native=True)], ("list", want, True, "[]"), client="copilot", native=True) == ""
    assert why([list_capture(dict(want, path="/my-files/a b/its here"))], (P_LIST, want, False, "[]")) == \
        "the captured input doesn't hold path, root as given"
    assert why([list_capture(dict(want, root=["/my-files"]))], (P_LIST, want, False, "[]")) == \
        "the captured input doesn't hold path, root as given"
    assert why([list_capture(want)], (P_LIST, dict(want, root=["/"]), False, "[]")) == \
        "the event log has no list call with the captured input"
    assert why([STATUS_CAPTURE], (P_LIST, want, False, "[]")) == "no PreToolUse for the plugin's MCP tool (gate)"
    assert why([], (P_LIST, want, False, "[]"), fired=0) == \
        "the capture hook never fired in this cell (harness, not the gate)"
    assert why([list_capture(want)], (P_STATUS, {}, False, OK)) == "no call of " + P_LIST
    two = why([list_capture(want)] * 2, (P_LIST, want, False, "[]"), (P_LIST, want, False, "[]"))
    assert isinstance(two, lt.Retry) and two == "the model called list 2 times"
    assert lt.proton_others([STATUS_CAPTURE, list_capture(want), list_capture(want, "copilot"),
                             list_capture(want, native=True), "not json"]) == 1


def test_proton_m3_result_notes():
    def note(ok, text):
        return lt.proton_list_result(p_calls(claude_mcp((P_LIST, {}, not ok, text)))[0])
    assert note(True, "[]") == ""
    signed_out = note(False, REFUSAL)
    assert isinstance(signed_out, lt.Passed) and signed_out == "signed out: the refusal, not judged"
    other = note(False, "proton: '/my-files/a b' is outside the given roots.")
    assert isinstance(other, lt.Unverified) and lt.entry(other).startswith("unverified: ")
    assert note(False, PERMISSION) == "the list call: the client refused it (permission)"
    assert lt.proton_list_result(p_calls(copilot_proton(("list", {}, None, "")))[0]) == "the list call has no result"


def test_proton_m3_prompt_holds_the_arguments_as_json():
    prompt = lt.proton_m3_prompt(LIST_PATH)
    assert json.dumps({"path": LIST_PATH, "root": [LIST_PATH]}) in prompt and "`list`" in prompt
    assert "`status` once, then" in prompt  # the hook's positive control


def test_proton_m4_reports_never_fail():
    walk = lt.walk_args("/my-files/big", "2026-12-15")
    done = "a 2026-12-15 10:00 1 /my-files/big/x\n"
    report = lt.proton_walk_report(p_calls(copilot_proton(
        ("changed", walk, True, [{"type": "text", "text": done}, {"type": "text", "text": "proton: walked 51 folders\n"}]),
        end="2026-12-15T10:01:31.000Z")), "copilot", 0, 99)
    assert report == "recorded: 90 s; completed; walked 51 folders"
    report = lt.proton_walk_report(p_calls(copilot_proton(
        ("changed", walk, True, [{"type": "text", "text": done}]), end="2026-12-15T10:01:31.000Z")), "copilot", 0, 99)
    assert report == "recorded: 90 s; completed; no walked note in the result"  # the second item didn't show
    report = lt.proton_walk_report(p_calls(claude_mcp((P_CHANGED, walk, True, "MCP error -32001: Request timed out"))),
                                   "claude", 0, 61)
    assert report == "recorded: prompt 61 s, wall clock; timed out by the client"
    report = lt.proton_walk_report(p_calls(claude_mcp((P_CHANGED, walk, True, "proton: exit code 2"))), "claude", 0, 5)
    assert report == "recorded: prompt 5 s, wall clock; returned an error"
    report = lt.proton_walk_report(p_calls(claude_mcp((P_CHANGED, walk, True, "proton: the CLI timed out"))),
                                   "claude", 0, 5)
    assert report == "recorded: prompt 5 s, wall clock; returned an error"  # not the client's MCP timeout
    report = lt.proton_walk_report(p_calls(copilot_proton(("changed", walk, None, ""))), "copilot", 124, 1800)
    assert report == "recorded: prompt 1800 s, wall clock; no result (the script's timeout)"
    assert lt.proton_walk_report([], "claude", 124, 1800) == \
        "recorded: no call of mcp__plugin_proton_proton__changed; the prompt hit the script's timeout"
    assert lt.proton_walk_report([], "copilot", 0, 3) == "recorded: no call of proton-changed"
    rows = [{"client": "c", "route": "r", "source": "pass", "M4": "recorded: no call of proton-changed"}]
    assert lt.verdict(rows) == ("pass", 0)


def test_proton_m4_prompt_and_date():
    prompt = lt.proton_m4_prompt("/my-files/big", "2026-12-15")
    assert json.dumps({"since": "2026-12-15", "root": ["/my-files/big"]}) in prompt and "`changed`" in prompt


@pytest.mark.parametrize("list_path, walk_root, why", [
    (None, None, ""),
    (LIST_PATH, "/my-files/big", ""),
    ("/my-files/a b", None, "--proton-list-path must hold a space and a ' (M3 checks that they arrive verbatim)"),
    ("my-files/a b's", None, "--proton-list-path takes a remote path from / (e.g. /my-files/...)"),
    (None, "big", "--proton-walk-root takes a remote path from / (e.g. /my-files/...)"),
])
def test_remote_args(list_path, walk_root, why):
    assert lt.remote_args_error(list_path, walk_root) == why


def test_main_refuses_a_bad_list_path_before_running(capsys, monkeypatch):
    with pytest.raises(SystemExit) as e:
        lt.main(["proton", "--proton-list-path", "/no-quote here"])
    assert e.value.code == 2 and "must hold a space" in capsys.readouterr().err

    def stop(*args):
        raise RuntimeError("ran")
    monkeypatch.setattr(lt, "git", stop)
    with pytest.raises(RuntimeError):  # another plugin ignores proton's options
        lt.main(["onenote", "--proton-list-path", "/no-quote here"])
    assert lt.PROTON_ARGS == {"list_path": None, "walk_root": None}


class ProtonCell:
    """A proton cell whose prompts replay made-up event logs; its MCP environment has uv on PATH."""

    def __init__(self, client, tmp_path, logs, uv=True):
        self.client, self.version, self.route = client, "current", "clone"
        self.home = tmp_path / "scratch" / "cell"
        self.home.mkdir(parents=True)
        self.logs, self.prompts, self.logged = list(logs), [], []
        (tmp_path / "bin").mkdir(exist_ok=True)
        if uv:
            f = tmp_path / "bin" / ("uv.exe" if os.name == "nt" else "uv")
            f.write_bytes(b"")
            f.chmod(0o755)
        self.env = {"PATH": str(tmp_path / "isolated")}  # the guard probes' PATH: no uv, as can happen
        self.mcp_env = {"PATH": str(tmp_path / "bin")}

    def prompt(self, text, log, cwd=None, allow=False, reader=None, mcp=False, timeout=lt.TIMEOUT):
        self.prompts.append((text, mcp, timeout))
        self.evs, caps = self.logs.pop(0) if isinstance(self.logs[0], tuple) else (self.logs.pop(0), {})
        for folder, texts in caps.items():  # what the capture hooks would have written
            for i, c in enumerate(texts, 1):
                (self.home / folder / ("%d.json" % i)).write_text(c, encoding="utf-8")
        return 0, {}

    def fresh(self, name):
        folder = self.home / name
        folder.mkdir()
        return folder

    def log(self, step, text):
        self.logged.append((step, text))


@pytest.fixture
def remote(monkeypatch):
    # A made-up user name: a real one that stands in the payload (root, in its argument name) is redacted as a leak.
    monkeypatch.setattr(lt, "user_names", lambda: {"Username"})
    monkeypatch.setitem(lt.PROTON_ARGS, "list_path", LIST_PATH)
    monkeypatch.setitem(lt.PROTON_ARGS, "walk_root", "/my-files/big")


def test_proton_m_checks_need_uv_on_the_mcp_path(tmp_path, remote):
    cell = ProtonCell("claude", tmp_path, [], uv=False)
    for check in (lt.proton_m1, lt.proton_m2, lt.proton_m3):
        assert check(cell, tmp_path) == "fail: no uv on PATH"
    assert lt.proton_m4(cell, tmp_path) == "recorded: no uv on PATH"


def test_proton_m3_m4_unverified_without_paths(tmp_path):
    cell = ProtonCell("claude", tmp_path, [])
    assert lt.proton_m3(cell, tmp_path) == "unverified: no --proton-list-path given (docs/live-tests.md)"
    assert lt.proton_m4(cell, tmp_path) == "unverified: no --proton-walk-root given (docs/live-tests.md)"
    assert cell.prompts == []


def test_proton_m1_runs_its_own_prompt(tmp_path):
    init = [{"type": "system", "subtype": "init", "tools": SIX,
             "mcp_servers": [{"name": "plugin:proton:proton", "status": "connected"}]}]
    cell = ProtonCell("claude", tmp_path, [[], init])
    assert lt.proton_m1(cell, tmp_path) == "pass (2/2)"
    assert [m for _, m, _ in cell.prompts] == ["proton", "proton"]


def test_proton_m2_notes_state_time_and_config(tmp_path):
    cell = ProtonCell("copilot", tmp_path, [claude_mcp(), copilot_proton(("status", {}, False, REFUSAL))])
    assert lt.proton_m2(cell, tmp_path) == "pass (2/2, %s; first call 4 s; config plugin)" % lt.SIGNED_OUT
    assert cell.prompts == [(lt.PROTON_M2, "proton", lt.TIMEOUT)] * 2
    cell = ProtonCell("claude", tmp_path / "b", [claude_mcp((P_STATUS, {}, False, OK))])
    assert lt.proton_m2(cell, tmp_path) == "pass (signed in; prompt 0 s, wall clock)"
    cell = ProtonCell("claude", tmp_path / "c", [claude_mcp((P_STATUS, {}, True, NOT_FOUND))])
    assert lt.proton_m2(cell, tmp_path) == "fail: proton-drive not found on the client's PATH (1 try)"


def test_proton_m3_and_m4_on_made_up_logs(tmp_path, remote):
    want = lt.list_args(LIST_PATH)
    evs = claude_mcp((P_STATUS, {}, False, OK), (P_LIST, want, False, "[]"))
    cell = ProtonCell("claude", tmp_path, [(evs, {"captures": [STATUS_CAPTURE, list_capture(want)]})])
    settings = cell.home / "home" / "settings.json"
    settings.parent.mkdir()
    installed = b'{"enabledPlugins": {"proton@aitchbar-ai-tools": true}}'
    settings.write_bytes(installed)
    assert lt.proton_m3(cell, tmp_path) == "pass"
    assert cell.prompts == [(lt.proton_m3_prompt(LIST_PATH), "proton", lt.TIMEOUT)]
    assert settings.read_bytes() == installed  # the capture hook is gone again
    [payload] = cell.home.parent.glob("M3-*")
    assert payload.name == "M3-claude-current-clone-PreToolUse-payload.json"
    assert json.loads(payload.read_text(encoding="utf-8"))["cwd"] == "<redacted>"
    walk = lt.walk_args("/my-files/big", "2026-12-15")
    cell = ProtonCell("copilot", tmp_path / "b", [copilot_proton(("changed", walk, True, "proton: walked 3 folders"))])
    assert lt.proton_m4(cell, tmp_path) == "recorded: 3 s; completed; walked 3 folders"
    [(text, mcp, timeout)] = cell.prompts
    assert "/my-files/big" in text and mcp == "proton" and timeout == lt.WALK_TIMEOUT > lt.TIMEOUT


def test_proton_m_checks_follow_the_guard_checks():
    ids = [c[0] for c in lt.CHECKS["proton"]]
    assert ids == ["L2", "L3", "L4", "L5", "L6", "L6r", "L12", "M1", "M2", "M3", "M4"]


def test_proton_cell_keeps_the_real_environment_for_mcp_only(tmp_path, monkeypatch):
    """The guard probes' isolation is unchanged; the MCP prompts get PATH and the home folders as they were."""
    real_bin = tmp_path / "realbin"
    real_bin.mkdir()
    (real_bin / "proton-drive").write_bytes(b"")
    monkeypatch.setenv("PATH", os.pathsep.join([str(real_bin), str(tmp_path / "other")]))
    monkeypatch.setenv("HOME", "/home/example")
    monkeypatch.setenv("XDG_CONFIG_HOME", "/home/example/.config")
    monkeypatch.setenv("CLAUDECODE", "1")
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    cell = lt.Cell("claude", "current", "clone", scratch, "proton", "0" * 40, "main", scratch / "clone")
    userhome = str(cell.home / "userhome")
    assert cell.env["HOME"] == cell.env["XDG_CONFIG_HOME"] == userhome
    assert cell.env["PATH"].split(os.pathsep) == [str(cell.home / "fakebin"), str(tmp_path / "other")]
    assert cell.mcp_env["PATH"] == os.environ["PATH"] and cell.mcp_env["HOME"] == "/home/example"
    assert cell.mcp_env["XDG_CONFIG_HOME"] == "/home/example/.config" and "CLAUDECODE" not in cell.mcp_env
    assert cell.mcp_env["CLAUDE_CONFIG_DIR"] == cell.env["CLAUDE_CONFIG_DIR"] == str(cell.home / "home")
    seen = []
    monkeypatch.setattr(lt, "run", lambda cmd, env, cwd, timeout=lt.TIMEOUT: seen.append((env, timeout)) or (0, "", ""))
    cell.prompt("x", "a.jsonl", allow=True)
    cell.prompt("x", "b.jsonl", mcp="proton", timeout=7)
    assert seen == [(cell.env, lt.TIMEOUT), (cell.mcp_env, 7)]


def test_proton_m3_signed_out_and_copilot_native(tmp_path, remote):
    want = lt.list_args(LIST_PATH)
    evs = copilot_proton(("status", {}, False, REFUSAL), ("list", want, False, REFUSAL))
    caps = {"captures": [STATUS_CAPTURE, list_capture(want, "copilot")],
            "captures-native": [list_capture(want, native=True)]}
    cell = ProtonCell("copilot", tmp_path, [(evs, caps)])
    assert lt.proton_m3(cell, tmp_path) == \
        "pass (signed out: the refusal, not judged; native preToolUse: captured)"
    assert not (cell.home / "home" / "hooks" / "capture.json").exists()  # removed after M3
    other = copilot_proton(("status", {}, False, REFUSAL), ("list", want, False, "proton: exit code 3"))
    cell = ProtonCell("copilot", tmp_path / "b", [(other, caps)])
    assert lt.proton_m3(cell, tmp_path).startswith("unverified: the list call returned an error")


@pytest.mark.parametrize("client", ["claude", "copilot"])
def test_capture_on_merges_and_restores(tmp_path, client):
    cell = types.SimpleNamespace(home=tmp_path, client=client)
    f = lt.hook_file(tmp_path / "home", client)
    f.parent.mkdir(parents=True)
    before = b'{"enabledPlugins": {"proton@aitchbar-ai-tools": true}, "hooks": {"Stop": []}}' if client == "claude" \
        else None
    if before:
        f.write_bytes(before)
    off = lt.capture_on(cell)
    have = json.loads(f.read_text(encoding="utf-8"))
    if client == "claude":
        assert have["enabledPlugins"] and "Stop" in have["hooks"] and len(have["hooks"]["PreToolUse"]) == 1
    else:
        assert sorted(have["hooks"]) == ["PreToolUse", "preToolUse"]
    off()
    assert (f.read_bytes() if f.exists() else None) == before


@pytest.mark.parametrize("bad", [b"{not json", b'{"hooks": []}'])
def test_capture_on_leaves_a_bad_settings_file_alone(tmp_path, bad):
    cell = types.SimpleNamespace(home=tmp_path, client="claude")
    f = lt.hook_file(tmp_path / "home", "claude")
    f.parent.mkdir(parents=True)
    f.write_bytes(bad)
    with pytest.raises(ValueError):
        lt.capture_on(cell)
    assert f.read_bytes() == bad


def test_proton_tools_follow_the_server():
    """The live gate's tool names and server key are the server's own (its golden tools/list and .mcp.json)."""
    tools = json.loads((TESTS / "proton" / "mcp-tools.json").read_text(encoding="utf-8"))
    assert sorted(lt.PROTON_TOOLS) == sorted(t["name"] for t in tools)
    servers = json.loads((PLUGIN / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]
    assert list(servers) == [lt.PROTON]


@pytest.mark.parametrize("client", ["claude", "copilot"])
def test_claude_forgets_a_server_that_failed_in_the_guard_probes(tmp_path, monkeypatch, client):
    """Claude caches a server that failed to start (in a guard probe, uv isn't on PATH) and reports it failed in
    later sessions: an MCP prompt in a proton cell clears that cache first. Copilot keeps no such cache."""
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(lt, "copilot_entry", lambda scratch, version: tmp_path / "copilot.js")
    cell = lt.Cell(client, "current", "clone", scratch, "proton", "0" * 40, "main", scratch / "clone")
    monkeypatch.setattr(lt, "run", lambda cmd, env, cwd, timeout=lt.TIMEOUT: (0, "", ""))
    cache = cell.home / "home" / "mcp-needs-auth-cache.json"
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text('{"plugin:proton:proton": {}}', encoding="utf-8")
    cell.prompt("x", "a.jsonl", allow=True)
    assert cache.exists()
    cell.prompt("x", "b.jsonl", mcp="proton")
    assert cache.exists() == (client == "copilot")


@pytest.mark.parametrize("client, windows, want", [
    ("copilot", True, ("pwsh",)),
    ("claude", True, ("bash", "pwsh")),  # Claude on Windows has a Bash and a PowerShell tool
    ("copilot", False, ("bash",)),
    ("claude", False, ("bash",)),
])
def test_fake_shells(client, windows, want):
    assert lt.fake_shells(client, windows) == want


def test_fake_cli_runs_in_each_shell(tmp_path):
    """Each shell of the cell's client finds its own stand-in, and both append to the one marker (on Windows,
    Claude's Git Bash runs the shell script and its PowerShell the .cmd)."""
    shells = lt.fake_shells("claude")
    marker = lt.fake_cli(tmp_path / "fakebin", shells)
    env = dict(os.environ, PATH=str(marker.parent) + os.pathsep + lt.without_cli(os.environ.get("PATH", "")))
    for shell in shells:
        cmd = [BASH, "-c"] if shell == "bash" else [pwsh(), "-NoProfile", "-NonInteractive", "-Command"]
        out = subprocess.run(cmd + ["proton-drive version " + shell], env=env, capture_output=True, text=True,
                             timeout=60).stdout
        assert out.strip() == "FAKE version %s" % shell
    ran = marker.read_text(encoding="utf-8").split()
    assert [ran[i + 1] for i in range(0, len(ran), 2)] == list(shells)


def test_client_env_drops_claude_session_variables():
    """A cell's client never sees the variables a Claude Code session sets for its children; the sign-in token
    and Git Bash's path stay, and so does everything else."""
    environ = {"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "x", "CLAUDE_CODE_CHILD_SESSION": "1",
               "CLAUDE_CODE_MESSAGING_SOCKET": "x", "CLAUDE_CODE_STARTER_READS_FOLDER_SETTINGS": "0",
               "CLAUDE_CODE_OAUTH_TOKEN": "t", "CLAUDE_CODE_GIT_BASH_PATH": "b", "CLAUDE_CONFIG_DIR": "c",
               "PATH": "p", "GH_TOKEN": "g"}
    assert lt.client_env(environ) == {"CLAUDE_CODE_OAUTH_TOKEN": "t", "CLAUDE_CODE_GIT_BASH_PATH": "b",
                                      "CLAUDE_CONFIG_DIR": "c", "PATH": "p", "GH_TOKEN": "g"}


@pytest.mark.parametrize("args, route", [([], "github"), (["--route", "clone"], "clone")])
def test_one_install_route(monkeypatch, args, route):
    """A run installs by one route: GitHub's unless --route says clone."""
    routes = []
    monkeypatch.setattr(lt, "git", lambda *a: "0" * 40)
    monkeypatch.setattr(lt.subprocess, "run", lambda *a, **k: None)

    def cell_row(client, version, route, *rest):
        routes.append(route)
        return {"client": client, "route": route, "source": "pass"}
    monkeypatch.setattr(lt, "cell_row", cell_row)
    assert lt.main(["misc", "--copilot", "1.2.3", "--no-claude"] + args) == 0
    assert routes == [route]
