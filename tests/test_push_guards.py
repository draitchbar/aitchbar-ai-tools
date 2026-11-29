"""The repo's push guards: scripts/check-commit-emails.sh, .githooks/pre-push
(which runs it, and refuses pushes to main) and the Claude hook
.claude/hooks/no-push-main.sh, run as .claude/settings.json does.

The no-push-main commands are written as the bash runner's printf put them
into the JSON, escapes included (raw strings)."""

import json
import os
import subprocess

import pytest
from conftest import REPO, case, posix

CHECK = posix(REPO / "scripts" / "check-commit-emails.sh")
OK = "12345+someone@users.noreply.github.com"
BAD = "someone@example.com"  # made up, on a reserved domain
Z = "0" * 40


@pytest.fixture(scope="module")
def er(tmp_path_factory):
    """A scratch repo of made-up identities -> (its path, {name: SHA}).
    History, oldest first: g1 g2 ba bc bm g3. The remote "upstream" has bm;
    "origin" has nothing."""
    d = tmp_path_factory.mktemp("emails")
    r, nohooks = d / "repo", d / "nohooks"
    nohooks.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "init", "-q", str(r)], check=True, env=env)
    shas = {}

    def mk(name, author, committer, msg):
        e = dict(env, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL=author,
                 GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL=committer)
        git = ["git", "-C", str(r), "-c", "core.hooksPath=" + str(nohooks), "-c", "commit.gpgsign=false"]
        subprocess.run(git + ["commit", "-q", "--allow-empty", "-m", msg], check=True, env=e)
        shas[name] = subprocess.run(git + ["rev-parse", "HEAD"], check=True, env=e,
                                    stdout=subprocess.PIPE).stdout.decode().strip()

    mk("g1", OK, OK, "good")
    mk("g2", "12345+Someone@Users.Noreply.GitHub.com", "noreply@github.com",
       "good\n\nCo-Authored-By: Claude <noreply@anthropic.com>")
    mk("ba", BAD, OK, "bad author")
    mk("bc", OK, BAD, "bad committer")
    mk("bm", OK, OK, "bad trailer\n\nCo-Authored-By: x <%s>" % BAD)
    mk("g3", OK, OK, "good again")
    subprocess.run(["git", "-C", str(r), "update-ref", "refs/remotes/upstream/base", shas["bm"]],
                   check=True, env=env)
    # Off every branch (HEAD stays at g3): a message with three emails, two bad.
    e = dict(env, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL=OK, GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL=OK)
    msg = "two bad\n\nsee %s and B.%s\nCo-Authored-By: Claude <noreply@anthropic.com>\n" % (BAD, BAD)
    shas["b2"] = subprocess.run(["git", "-C", str(r), "commit-tree", shas["g3"] + "^{tree}", "-p", shas["g3"], "-m", msg],
                                check=True, env=e, stdout=subprocess.PIPE).stdout.decode().strip()
    return str(r), shas


def emails(run, er, *args):
    r, shas = er
    return run(["bash", CHECK] + [a.format(**shas) for a in args], cwd=r)


@pytest.mark.parametrize("want,args", [
    case("emails/clean", 0, ["-1", "{g1}"]),
    case("emails/case-and-trailer", 0, ["-1", "{g2}"]),
    case("emails/bad-author", 1, ["-1", "{ba}"]),
    case("emails/bad-committer", 1, ["-1", "{bc}"]),
    case("emails/bad-message", 1, ["-1", "{bm}"]),
    case("emails/range-clean", 0, ["{bm}..{g3}"]),
    case("emails/range-dirty", 1, ["{g2}..{g3}"]),
    case("emails/git-error", 2, ["no-such-rev"]),
])
def test_emails(run, er, want, args):
    assert emails(run, er, *args).rc == want


@pytest.mark.checks("emails/count", "emails/address-not-shown")
def test_emails_report(run, er):
    err = emails(run, er, "{g2}..{g3}").err.decode()
    assert "3 finding(s)" in err
    assert "example" not in err


@pytest.mark.checks("emails/message-count")
def test_emails_message_count(run, er):
    r = emails(run, er, "-1", "{b2}")
    err = r.err.decode()
    assert r.rc == 1 and "an email in the message (2)" in err and "1 finding(s)" in err, err


def prepush(run, er, refs, remote="origin"):
    """git's argv (remote name, URL) and ref lines on stdin, in the scratch repo."""
    r, shas = er
    return run(["bash", posix(REPO / ".githooks" / "pre-push"), remote, "https://x"],
               cwd=r, input=refs.format(z=Z, **shas)).rc


@pytest.mark.parametrize("want,refs,remote", [
    case("prepush/branch", 0, "refs/heads/f {g2} refs/heads/f {g1}\n", "origin"),
    case("prepush/main", 1, "refs/heads/main {g1} refs/heads/main {z}\n", "origin"),
    case("prepush/head-to-main", 1, "refs/heads/f {g1} refs/heads/main {z}\n", "origin"),
    case("prepush/delete-main", 1, "(delete) {z} refs/heads/main {g1}\n", "origin"),
    case("prepush/mixed", 1, "refs/heads/f {g2} refs/heads/f {g1}\nrefs/heads/main {g1} refs/heads/main {z}\n", "origin"),
    case("prepush/main-ish", 0, "refs/heads/main-x {g2} refs/heads/main-x {g1}\n", "origin"),
    case("prepush/empty", 0, "", "origin"),
    case("prepush/delete-branch", 0, "(delete) {z} refs/heads/f {g3}\n", "origin"),
    case("prepush/bad-commit", 1, "refs/heads/f {g3} refs/heads/f {g2}\n", "origin"),
    case("prepush/bad-then-good", 0, "refs/heads/f {g3} refs/heads/f {bm}\n", "origin"),
    case("prepush/new-branch", 0, "refs/heads/f {g2} refs/heads/f {z}\n", "origin"),
    case("prepush/new-dirty", 1, "refs/heads/f {g3} refs/heads/f {z}\n", "origin"),
    case("prepush/new-past-remote", 0, "refs/heads/f {g3} refs/heads/f {z}\n", "upstream"),
    case("prepush/unknown-tip", 0, "refs/heads/f {g3} refs/heads/f %s\n" % ("ab" * 20), "upstream"),
])
def test_prepush(run, er, want, refs, remote):
    assert prepush(run, er, refs, remote) == want


def _npcmd():
    with open(str(REPO / ".claude" / "settings.json"), encoding="utf-8") as f:
        settings = json.load(f)
    return settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"]


NPCMD = _npcmd()


@pytest.fixture(scope="module")
def repos(tmp_path_factory):
    """A repo on branch feat and one on main (the cwd a case runs in)."""
    d = tmp_path_factory.mktemp("np")
    for b in ("feat", "main"):
        r = d / ("on-" + b)
        subprocess.run(["git", "init", "-q", str(r)], check=True)
        subprocess.run(["git", "-C", str(r), "symbolic-ref", "HEAD", "refs/heads/" + b], check=True)
    return posix(d)


def _np(cmd, branch=None, want=0, name=None):
    n = name or cmd
    return case("no-push-main/%s%s" % (n, " (on %s)" % branch if branch else ""), want, cmd, branch or "feat")


NP = [
    _np("ls -la"),
    _np("git push -u origin feat"),
    _np("git -c push.negotiate=true push -u origin feat"),
    _np("git push origin feat:feat"),
    _np("git push origin HEAD:refs/heads/feat"),
    _np("git fetch origin main && git push -u origin feat"),
    _np("git log main; git push"),
    _np("git push origin main-x"),
    _np("echo push main"),
    _np("git push"),
    _np("git push origin main", want=2),
    _np(r"git push origin \"main\"", want=2),
    _np("git push origin 'main'", want=2),
    _np("git push origin HEAD:main", want=2),
    _np("git push origin HEAD:refs/heads/main", want=2),
    _np("git push -f origin +main", want=2),
    _np("git push origin --delete main", want=2),
    _np("git push origin feat main", want=2),
    _np("git push --all origin", want=2),
    _np("git push --mirror", want=2),
    _np("git -C /x push origin main", want=2),
    _np("cd /x && git push origin main", want=2),
    _np(r"git status\ngit push origin main", want=2),
    _np("git push", "main", 2),
    _np("git push -u origin", "main", 2),
    _np("git -c push.negotiate=true push", "main", 2),
    _np("git push origin feat", "main", 0),
    _np("git push -u origin feat", "main", 0),
    # The bash runner named it with its temp folder; <tmp> stands for that.
    _np("git -C {tmp}/on-main push", "feat", 2, name="git -C <tmp>/on-main push"),
    _np("{}"),
]


NPHOOK = posix(REPO / ".claude" / "hooks" / "no-push-main.sh")


def _npdata(repos, cmd, branch):
    cmd = cmd.replace("{tmp}", repos)
    return ('{"session_id":"t","cwd":"%s/on-%s","hook_event_name":"PreToolUse","tool_name":"Bash",'
            '"tool_input":{"command":"%s","description":"x"}}' % (repos, branch, cmd))


@pytest.mark.parametrize("want,cmd,branch", NP)
def test_no_push_main(run, repos, want, cmd, branch):
    """The hook script itself, one bash start a case (the settings command
    adds sh and is checked below)."""
    assert run(["bash", NPHOOK], env={"CLAUDE_PROJECT_DIR": posix(REPO)}, input=_npdata(repos, cmd, branch)).rc == want


@pytest.mark.checks("no-push-main/settings-command")
@pytest.mark.parametrize("want,cmd", [(0, "git push -u origin feat"), (2, "git push origin main")])
def test_no_push_main_settings(run, repos, want, cmd):
    """The hook as .claude/settings.json runs it."""
    assert run(["sh", "-c", NPCMD], env={"CLAUDE_PROJECT_DIR": posix(REPO)}, input=_npdata(repos, cmd, "feat")).rc == want


@pytest.mark.checks("no-push-main/no-command")
def test_no_push_main_no_command(run):
    assert run(["sh", "-c", NPCMD], env={"CLAUDE_PROJECT_DIR": posix(REPO)}, input='{"tool_name":"Bash"}').rc == 0


@pytest.mark.checks("no-push-main/key-as-value", "no-push-main/pretty-json")
@pytest.mark.parametrize("data", [
    # "command" also as a later value: the key's own string is the one read.
    '{"cwd":"{r}/on-main","tool_input":{"command":"git push","description":"command"}}',
    # Pretty-printed, one key a line.
    '{\n  "cwd": "{r}/on-main",\n  "tool_input": {\n    "command": "git push"\n  }\n}',
])
def test_no_push_main_json(run, repos, data):
    assert run(["bash", NPHOOK], input=data.replace("{r}", repos)).rc == 2
