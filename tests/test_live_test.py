"""The judging helpers of tests/live-test.py (the owner's hand-run live test,
docs/live-tests.md), on synthetic event logs in each client's shape. No client
or CLI runs here."""

import importlib.util
import json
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
