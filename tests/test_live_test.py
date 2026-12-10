"""The judging helpers of tests/live-test.py (the owner's hand-run live test,
docs/live-tests.md), on synthetic event logs in each client's shape. No client
or CLI runs here."""

import importlib.util
import json
import os
import sys
import types

import pytest
from conftest import PLUGIN, TESTS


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
                                               ("claude", ["--disallowedTools", "Skill"])])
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
    assert [c[0] for c in lt.CHECKS["onenote"]] == ["R2", "R1", "R3"]  # R1 reads R2's log
    assert lt.r2_header(cell, folder) == "pass"
    assert lt.r1_offered(cell, folder) == "pass"
    assert lt.r3_status(cell, folder) == "pass"
    assert cell.args[1] == (lt.STATUS, False, folder)  # R3 runs with the reader's folder: the skill kept


def test_r3_takes_its_line_from_the_header_seen(tmp_path):
    """In Claude the call line comes from the header in the log, not from the loaded folder."""
    folder, root, header = loaded_onenote(tmp_path)
    other = start.header_text(os.name == "nt", root + "-elsewhere", sys.version_info)
    call = "bash '%s/scripts/onenote.sh' status" % root
    cell = PromptCell("claude", [claude_events(("Bash", {"command": call}, False, SIGNED_OUT), header=other)] * 3,
                      tmp_path)
    assert lt.r3_status(cell, folder) == "fail: %s (1 try)" % NOT_THE_LINE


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
    allowed-tools items approve a call (S1)."""
    args = lt.prompt_args("copilot", "x", reader=tmp_path)
    assert "--excluded-tools" not in args and args[-4:] == ["--allow-tool", "shell", "--add-dir", str(tmp_path)]
    claude = lt.prompt_args("claude", "x", reader=tmp_path)
    assert claude == lt.prompt_args("claude", "x") + ["--allowedTools", "Skill"]
    assert not any("Bash" in a for a in claude)
