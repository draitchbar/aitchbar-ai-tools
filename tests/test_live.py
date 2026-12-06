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


class FakeCell:
    """Stands in for a client: set-up fails `setup_fails` times, then each prompt answers in turn."""
    setup_fails, answers, made = 0, [], 0

    def __init__(self, *args):
        FakeCell.made += 1

    def install(self):
        if FakeCell.made <= FakeCell.setup_fails:
            raise RuntimeError("`plugin install` failed (client crashed, see setup.log)")
        return FakeCell.root

    def prompt(self, text, log):
        return FakeCell.answers.pop(0)


@pytest.fixture
def fake(monkeypatch, root):
    monkeypatch.setattr(run, "Cell", FakeCell)
    monkeypatch.setattr(run, "same_bytes", lambda *a: "")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "x")
    FakeCell.root, FakeCell.setup_fails, FakeCell.made = root, 0, 0
    return root


def row(tmp_path, answers):
    FakeCell.answers = list(answers)
    a = type("A", (), {"plugin": "misc", "ref": "main"})
    return run.cell_row("copilot", "1.0.117", "clone", tmp_path, a, "0" * 40, tmp_path)


def test_cell_row_bookkeeping(fake, tmp_path):
    ok, unused = (0, run.read_copilot(copilot_log(fake))), (0, run.read_copilot(copilot_log(fake, call=False)))
    english = (0, run.read_copilot(copilot_log(fake, answer="in English")))
    assert row(tmp_path, [ok, ok]) == {"client": "Copilot 1.0.117", "route": "clone", "source": "pass",
                                       "R2": "pass", "F4": "pass"}
    r = row(tmp_path, [english, ok, unused, unused, ok])
    assert (r["R2"], r["F4"]) == ("pass (2/2)", "pass (3/3)")
    r = row(tmp_path, [english, english, unused, unused, unused])
    assert r["R2"].startswith("fail: answer ignores") and r["F4"].startswith("recorded: the model did not load")


def test_cell_row_setup_retry(fake, tmp_path):
    FakeCell.setup_fails = 1
    ok = (0, run.read_copilot(copilot_log(fake)))
    assert row(tmp_path, [ok, ok])["source"] == "pass"
    FakeCell.setup_fails, FakeCell.made = 2, 0
    assert row(tmp_path, [])["source"] == "fail: `plugin install` failed (client crashed, see setup.log) (2 tries)"


def test_cell_row_claude_without_token(fake, tmp_path, monkeypatch):
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN")
    a = type("A", (), {"plugin": "misc", "ref": "main"})
    assert run.cell_row("claude", "current", "github", tmp_path, a, "0" * 40, tmp_path)["source"].startswith("not run")
