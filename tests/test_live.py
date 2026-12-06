"""The live-test runner's own logic (tests/live/run.py): reading the clients'
event logs, judging a check, the byte check and redaction. The runner itself
needs real clients and accounts, so it is run by hand (docs/live-tests.md);
these tests use made-up events only."""

import importlib.util
import json
import subprocess

import pytest
from conftest import TESTS

spec = importlib.util.spec_from_file_location("live_run", TESTS / "live" / "run.py")
run = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run)


def jsonl(*evs):
    return "\n".join(json.dumps(e) for e in evs) + "\nnot json\n"


def copilot_log(root, call=True, answer="- kort svar på dansk"):
    evs = [{"type": "session.skills_loaded", "data": {"skills": [
        {"name": "tldr", "commandName": "misc:tldr", "path": str(root / "skills" / "tldr" / "SKILL.md")}]}}]
    if call:
        evs += [{"type": "tool.execution_start", "data": {"toolCallId": "c1", "toolName": "skill",
                                                          "arguments": {"skill": "tldr"}}},
                {"type": "tool.execution_complete", "data": {"toolCallId": "c1", "success": True}}]
    evs += [{"type": "assistant.message", "ephemeral": True, "data": {"content": "partial"}},
            {"type": "assistant.message", "data": {"content": answer}}]
    return run.events(jsonl(*evs))


def claude_log(root, call=True, answer="- kort svar på dansk", error=False):
    evs = [{"type": "system", "subtype": "init", "slash_commands": ["misc:tldr", "compact"], "skills": [],
            "plugins": [{"name": "misc", "path": str(root)}]}]
    if call:
        evs.append({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "Skill", "input": {"skill": "misc:tldr", "args": "x"}}]}})
    evs.append({"type": "result", "result": answer, "is_error": error})
    return run.events(jsonl(*evs))


@pytest.fixture
def root(tmp_path):
    (tmp_path / "skills" / "tldr").mkdir(parents=True)
    return tmp_path


def test_copilot_log_read(root):
    s = run.read_copilot(copilot_log(root))
    assert s["calls"] == ["misc:tldr"]  # the short name maps back to the plugin skill
    assert s["answer"] == "- kort svar på dansk"
    assert "misc:tldr" in s["skills"]


def test_copilot_unfinished_call_not_counted(root):
    evs = [e for e in copilot_log(root) if e["type"] != "tool.execution_complete"]
    assert run.read_copilot(evs)["calls"] == []


def test_claude_log_read(root):
    s = run.read_claude(claude_log(root))
    assert s["calls"] == ["misc:tldr"]
    assert s["skills"] == {"misc:tldr": str(root)}
    assert not s["error"]


def test_claude_without_result_is_an_error(root):
    assert run.read_claude(claude_log(root)[:-1])["error"]


@pytest.mark.parametrize("read, log", [(run.read_copilot, copilot_log), (run.read_claude, claude_log)])
def test_judge(read, log, root, tmp_path_factory):
    other = tmp_path_factory.mktemp("other")
    j = run.judge
    assert j(read(log(root)), 0, "misc:tldr", False, "[æøå]", root) == ""
    assert j(read(log(root, call=False)), 0, "misc:tldr", True, None, root) == ""
    assert "did not load" in j(read(log(root, call=False)), 0, "misc:tldr", False, None, root)
    assert "exited" in j(read(log(root)), 1, "misc:tldr", True, None, root)
    assert "not offered" in j(read(log(root)), 0, "misc:other", True, None, root)
    assert "another folder" in j(read(log(root)), 0, "misc:tldr", True, None, other)
    assert "no answer" in j(read(log(root, answer=" ")), 0, "misc:tldr", True, None, root)
    assert "ignores" in j(read(log(root, answer="in English")), 0, "misc:tldr", True, "[æøå]", root)


def test_claude_error_result_fails(root):
    assert "exited" in run.judge(run.read_claude(claude_log(root, error=True)), 0, "misc:tldr", True, None, root)


def test_blob_id_matches_git(tmp_path):
    f = tmp_path / "f"
    f.write_bytes(b"a\r\nb\x00\xc3\xa6")
    out = subprocess.run(["git", "hash-object", "--no-filters", str(f)], capture_output=True, text=True, check=True)
    assert run.blob_id(f.read_bytes()) == out.stdout.strip()


def test_same_bytes_on_this_repo(tmp_path):
    sha = run.git("rev-parse", "HEAD")
    subprocess.run(["git", "-C", str(run.REPO), "archive", sha, "plugins/misc", "-o", str(tmp_path / "a.tar")],
                   check=True)
    subprocess.run(["tar", "-xf", "a.tar"], cwd=tmp_path, check=True)
    loaded = tmp_path / "plugins" / "misc"
    assert run.same_bytes(sha, "misc", loaded) == ""
    (loaded / "README.md").write_bytes(b"changed\n")
    assert "README.md" in run.same_bytes(sha, "misc", loaded)


def test_inside(tmp_path):
    (tmp_path / "a" / "b").mkdir(parents=True)
    assert run.inside(tmp_path / "a" / "b", tmp_path / "a")
    assert run.inside(tmp_path / "a", tmp_path / "a")
    assert not run.inside(tmp_path / "ab", tmp_path / "a")


def test_redact(tmp_path):
    home = tmp_path / "lt-user"  # a home that looks like a scratch folder is still <home>
    scratch = home / "tmp" / "lt-x1"
    text = run.redact("failed in %s and %s" % (scratch / "work", home / "x"), scratch, home)
    assert text == "failed in <scratch>%swork and <home>%sx" % (run.os.sep, run.os.sep)
