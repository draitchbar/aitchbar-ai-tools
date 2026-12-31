"""The repo's push guards: scripts/check-commit-emails.sh and
.githooks/pre-push (which runs it, and refuses pushes to main)."""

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


# The text rule, for a pull request's text and a commit message alike. Made-up
# ids; the marker "example" stands in every text that must not be shown.
SESSION = "https://claude.ai/code/session_example"
TEXTS = [
    ("clean", None, "good\n\nCo-Authored-By: Claude <noreply@anthropic.com>\n"),
    ("empty-body", None, "good\n"),
    ("bad-email", "an email in the message (1)", "good\n\nask someone@example.com\n"),
    ("trailer", "a Claude-Session: line", "good\n\nClaude-Session: example\n"),
    ("trailer-first-line", "a Claude-Session: line", "Claude-Session: example\n"),
    ("trailer-case", "a Claude-Session: line", "good\n\nclaude-session: example\n"),
    ("link", "a link to a Claude session", "good\n\nmade in [a session](%s).\n" % SESSION),
    ("link-case", "a link to a Claude session", "good\n\n%s\n" % SESSION.replace("claude.ai", "Claude.AI")),
    ("prose", None, "good\n\nno `Claude-Session:` trailers, no Claude-Session: lines,\n"
                    "no links (`claude.ai/code/session_…`, claude.ai/code/session_<id>)\n"),
]


def text_cases(kind):
    return [case("%s/%s%s" % (kind, name, tag), hit, text.replace("\n", eol))
            for name, hit, text in TEXTS for tag, eol in (("", "\n"), ("-crlf", "\r\n"))]


def assert_text(r, name, hit):
    err = r.err.decode()
    assert r.rc == (1 if hit else 0), err
    if hit:
        assert name in err and hit in err and "1 finding(s)" in err, err
        assert "example" not in err
    else:
        assert err == ""


@pytest.mark.parametrize("hit,text", text_cases("text"))
def test_text(run, hit, text):
    assert_text(run(["bash", CHECK, "--text", "the label"], input=text), "the label", hit)


@pytest.mark.parametrize("hit,text", text_cases("message"))
def test_message(run, er, hit, text):
    r, shas = er
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL=OK, GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL=OK)
    sha = subprocess.run(["git", "-C", r, "commit-tree", shas["g1"] + "^{tree}"], input=text.encode("utf-8"),
                         check=True, env=env, stdout=subprocess.PIPE).stdout.decode().strip()
    assert_text(emails(run, er, "-1", sha), "commit " + sha[:4], hit)


@pytest.mark.checks("message/cut-character")
def test_message_ends_in_a_cut_character(run, er):
    """In a UTF-8 locale bash's read joins it with the record's NUL: the commit
    was skipped. Written raw, as commit-tree would repair the bytes."""
    r, shas = er
    tree = subprocess.run(["git", "-C", r, "rev-parse", shas["g1"] + "^{tree}"], check=True, stdout=subprocess.PIPE).stdout.strip()
    raw = b"tree %s\nauthor t <%s> 0 +0000\ncommitter t <%s> 0 +0000\n\nx\xe9" % (tree, BAD.encode(), OK.encode())
    sha = subprocess.run(["git", "-C", r, "hash-object", "-t", "commit", "-w", "--stdin"], input=raw,
                         check=True, stdout=subprocess.PIPE).stdout.decode().strip()
    assert run(["bash", CHECK, "-1", sha], cwd=r, env={"LC_ALL": "C.UTF-8"}).rc == 1


@pytest.mark.checks("text/all-rules")
def test_text_all_rules(run):
    text = "x@example.com y@example.com\nClaude-Session: %s\n" % SESSION
    r = run(["bash", CHECK, "--text", "the label"], input=text)
    err = r.err.decode()
    assert r.rc == 1 and "(2)" in err and "3 finding(s)" in err and "example" not in err, err


@pytest.mark.parametrize("args", [
    case("text/no-label", ["--text"]),
    case("text/empty-label", ["--text", ""]),
    case("text/extra-argument", ["--text", "a", "b"]),
])
def test_text_usage(run, args):
    assert run(["bash", CHECK] + args, input="good").rc == 2


@pytest.mark.checks("text/closed-stdin")
def test_text_closed_stdin(run):
    assert run(["bash", "-c", 'bash "$1" --text x <&-', "_", CHECK]).rc == 2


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
