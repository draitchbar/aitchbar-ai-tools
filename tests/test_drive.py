"""drive.sh (the proton reader) against the fake CLI: read operations,
downloads, refusals, status, `changed` (serial and parallel walk) and the
locked-database retries."""

import os
import re
import subprocess
from pathlib import Path

import pytest
from conftest import DL, DRIVE, IS_WIN, PLAN, PLUGIN_P, A, Result, W, bash_out, case, first, last, posix

# --- read operations ---------------------------------------------------------

READS = [
    case("drive/list", "FAKE filesystem list --json %s/2026" % A, lambda p: p.pd("list", A + "/2026", "--root", A)),
    case("drive/list-space", "FAKE filesystem list --json %s/offers" % PLAN, lambda p: p.pd("list", PLAN + "/offers", "--root", PLAN)),
    case("drive/list-two-roots", "FAKE filesystem list --json %s" % PLAN, lambda p: p.pd("list", PLAN, "--root", A, "--root", PLAN)),
    case("drive/list-root-slash", "FAKE filesystem list --json /my-files", lambda p: p.pd("list", "/my-files", "--root", "/")),
    case("drive/info", True, lambda p: '"type":"file"' in p.pd("info", A + "/a.pdf", "--root", A)),
    case("drive/size", "FAKE filesystem size --json %s" % PLAN, lambda p: p.pd("size", PLAN, "--root", PLAN)),
    case("drive/squeeze-slashes", "FAKE filesystem list --json %s/2026" % A, lambda p: p.pd("list", "/my-files//Archive/2026/", "--root", A)),
    case("drive/list-empty-root-ignored", "FAKE filesystem list --json %s" % A, lambda p: p.pd("list", A, "--root", "", "--root", A)),
]


@pytest.mark.parametrize("want,got", READS)
def test_read(proton, want, got):
    assert got(proton) == want


# --- download ----------------------------------------------------------------

def _dl(p, *args, **env):
    return p.pd("download", *args, **env)


def dl_call(text):
    """The first line, the CLI's download call, with its folder's random
    name as .proton-*: every file is downloaded into an empty folder next to
    its target (issue 43)."""
    return re.sub(r"/\.proton-[a-z0-9_]+$", "/.proton-*", first(text))


@pytest.mark.checks("drive/download-base", "drive/download-base-msg")
def test_download_base(proton):
    p = proton
    out = _dl(p, A + "/2026/contract.pdf", "--to", p.Cl + "/wiki-sources/w/drive", "--base", A)
    assert dl_call(out) == "%s %s/2026/contract.pdf %s/wiki-sources/w/drive/2026/.proton-*" % (DL, A, p.Cl)
    assert last(out) == "proton: downloaded to %s/wiki-sources/w/drive/2026/contract.pdf" % p.Cl


DOWNLOADS = [
    case("drive/download-top-level", dl_call, "{DL} {PLAN}/a.pdf {Cl}/wiki-sources/w/plans/.proton-*",
         (PLAN + "/a.pdf", "--to", "{Cl}/wiki-sources/w/plans", "--base", PLAN)),
    case("drive/download-file-root", last, "proton: downloaded to {Cl}/wiki-sources/w/drive/manual.pdf",
         ("/my-files/Projects/manual.pdf", "--to", "{Cl}/wiki-sources/w/drive", "--base", "/my-files/Projects/manual.pdf")),
    case("drive/download-default", last, "proton: downloaded to {Cl}/proton/contract.pdf", (A + "/2026/contract.pdf",)),
    case("drive/download-tilde", last, "proton: downloaded to {Cl}/x/contract.pdf", (A + "/2026/contract.pdf", "--to", "~/.cache/x")),
    case("drive/download-base-slash", last, "proton: downloaded to {Cl}/x/my-files/Archive/a.pdf", (A + "/a.pdf", "--to", "{Cl}/x", "--base", "/")),
]


@pytest.mark.parametrize("pick,want,args", DOWNLOADS)
def test_download(proton, pick, want, args):
    p = proton
    f = {"DL": DL, "PLAN": PLAN, "Cl": p.Cl}
    assert pick(_dl(p, *[a.format(**f) for a in args])) == want.format(**f)


SLASH = A + "/2026/a\\/b.pdf"     # a file named a/b.pdf


@pytest.mark.parametrize("cli_name", ["b.pdf", "a_b.pdf"])
@pytest.mark.parametrize("base,local", [(A, "2026/a\\/b.pdf"), (SLASH, "a\\/b.pdf"), (None, "a\\/b.pdf")])
def test_download_slash_in_name(proton, cli_name, base, local):
    """The file is at the reported path, whatever the CLI calls it; twice, since a stale copy is replaced."""
    to = proton.Cl + "/slash-" + cli_name
    for _ in range(2):
        r = proton.drive("download", SLASH, "--to", to, *(["--base", base] if base else []), merged=False, FAKE_PD_WRITE=cli_name)
        assert r.rc == 0 and Result.text(r.out).split("\n")[-1] == "proton: downloaded to %s/%s" % (to, local), r
        dest = Path(to + "/" + local)
        assert dest.read_bytes() == b"fake\n"
        assert os.listdir(str(dest.parent)) == ["b.pdf"]     # no temporary folder left


def test_download_replaces_an_older_copy(proton):
    """A plain name: a second download replaces the older copy, through the temporary folder."""
    to = proton.Cl + "/again"
    os.makedirs(to)
    Path(to + "/plain.pdf").write_bytes(b"old copy\n")
    r = proton.drive("download", A + "/2026/plain.pdf", "--to", to, merged=False)
    assert r.rc == 0 and Result.text(r.out).split("\n")[-1] == "proton: downloaded to %s/plain.pdf" % to, r
    assert Path(to + "/plain.pdf").read_bytes() == b"fake\n"
    assert os.listdir(to) == ["plain.pdf"]


@pytest.mark.parametrize("path", [SLASH, A + "/2026/plain.pdf"])
def test_download_nothing_written(proton, path):
    """A CLI success that leaves no file is refused, for every name (issue 43)."""
    to = proton.Cl + "/none"
    r = proton.drive("download", path, "--to", to, merged=False, FAKE_PD_WRITE="")
    assert r.rc == 1 and b"left 0 files" in r.err and b"downloaded to" not in r.out
    assert [f for _, ds, fs in os.walk(to) for f in ds + fs if f.startswith(".proton-") or f.endswith(".pdf")] == []


def test_download_stopped_keeps_the_older_copy(proton, tmp_path):
    """A download stopped while the CLI writes leaves the older complete copy
    as it was and no partial file or temporary folder (issue 43)."""
    d = proton.module()
    to = str(tmp_path / "cache" / "stop")
    os.makedirs(to)
    with open(to + "/a.pdf", "wb") as f:
        f.write(b"old copy\n")

    class Cli:
        def run(self, args):
            return 0, '{"type":"file","activeRevision":{"state":"active"}}', ""

        def passthrough(self, args):
            folder = args[-1]
            for name in ("a.pdf", "a.pdf.part"):     # half written, under its name and another
                with open(os.path.join(folder, name), "wb") as f:
                    f.write(b"par")
            raise d.Stopped()
    with pytest.raises(d.Stopped):
        d.op_download(Cli(), A + "/a.pdf", None, to, str(tmp_path / "cache"))
    assert os.listdir(to) == ["a.pdf"]
    assert Path(to + "/a.pdf").read_bytes() == b"old copy\n"


def test_refuse_dots_inside_a_name(proton):
    """A name such as ../x would leave the cache folder on Windows, where \\ separates too."""
    for path in ("/..\\/x.pdf", "/..\\/..\\/x.pdf", "/..\\/d/x.pdf"):
        r = proton.drive("download", A + path, "--to", proton.Cl + "/dots", "--base", A, merged=False, FAKE_PD_WRITE="x.pdf")
        assert r.rc == 1 and b"can't be a local path" in r.err, r
    assert not os.path.exists(proton.Cl + "/dots")


def test_refuse_proton_doc(proton):
    r = proton.drive("download", A + "/Plan.protondoc", "--to", proton.Cl + "/doc", merged=False)
    assert r.rc == 1 and r.out == b"" and b"is a Proton Doc or Sheet" in r.err, r
    assert not os.path.exists(proton.Cl + "/doc")


def test_slash_in_paths(proton):
    d = proton.module()
    assert [d.norm_remote(p) for p in ("/a//b/", "/a\\/", "/a\\//b", "/")] == ["/a/b", "/a\\/", "/a\\//b", ""]
    assert d.split_last("/r/a\\/b") == ("/r", "a\\/b") and d.split_last("/r/a/b") == ("/r/a", "b")


def test_changed_root_with_slash_in_name(monkeypatch, proton):
    """A root that is itself a file named a/b.pdf prints its own path."""
    d = proton.module()
    node = '{"name":{"ok":true,"value":"a/b.pdf"},"type":"file","modificationTime":"2026-10-22T08:00:00.000Z"}'
    real = d.Cli.run
    monkeypatch.setattr(d.Cli, "run", lambda self, args, merge=False:
                        (0, node, "") if args[1] == "info" else real(self, args, merge))
    r = proton.drive("changed", "never", "--root", SLASH, merged=False)
    assert r.rc == 0 and Result.text(r.out) == "f 2026-10-22 08:00 0 " + SLASH


@pytest.mark.checks("drive/download-xdg")
def test_download_xdg(proton):
    p = proton
    out = _dl(p, A + "/a.pdf", XDG_CACHE_HOME=p.tmpl + "/xdg")
    assert last(out) == "proton: downloaded to %s/xdg/proton/a.pdf" % p.tmpl


# Refusals: each must be refused for the reason it names, so the messages are
# checked, not only the exit code (a /tmp/... path on Windows used to be
# refused as "not absolute" before reaching the check under test).
REFUSALS = [
    case("drive/refuse-to-outside-cache",
         "proton: --to must be below {Cl} (the CLI replaces existing files there), not '{Hl}/.local/bin'.", "{Hl}/.local/bin"),
    case("drive/refuse-to-cache-sibling",
         "proton: --to must be below {Cl} (the CLI replaces existing files there), not '{Hl}/.cache-old'.", "{Hl}/.cache-old"),
    case("drive/refuse-to-dotdot",
         "proton: '.' and '..' are not allowed in --to ('{Cl}/../.local/bin').", "{Cl}/../.local/bin"),
    # Windows: a Git Bash path (not /c/...) is refused with its own message.
    case("drive/refuse-to-gitbash-path",
         "proton: --to '/tmp/x' is a Git Bash path, which Python on Windows can't use; give it as ~/.cache/... or C:/..." if IS_WIN
         else "proton: --to must be below {Cl} (the CLI replaces existing files there), not '/tmp/x'.", "/tmp/x"),
]


@pytest.mark.parametrize("want,to", REFUSALS)
def test_refuse_to(proton, want, to):
    p = proton
    f = {"Cl": p.Cl, "Hl": p.Hl}
    assert p.pdmsg("download", A + "/a.pdf", "--to", to.format(**f)) == want.format(**f)


EXIT_ONE = [
    case("drive/refuse-to-relative", ("download", A + "/a.pdf", "--to", ".cache/x")),
    case("drive/refuse-outside-base", ("download", "/my-files/Projects/a.pdf", "--to", "{Cl}/x", "--base", A)),
    case("drive/refuse-empty-base", ("download", A + "/a.pdf", "--to", "{Cl}/x", "--base", "")),
    case("drive/refuse-download-folder", ("download", PLAN + "/offers", "--base", PLAN)),
    case("drive/refuse-no-root", ("list", A)),
    case("drive/refuse-outside", ("list", "/my-files/Projects", "--root", A)),
    case("drive/refuse-sibling", ("list", PLAN + "-old", "--root", PLAN)),
    case("drive/refuse-dotdot", ("list", A + "/../Projects", "--root", A)),
    case("drive/refuse-relative", ("list", "my-files/Archive", "--root", A)),
    case("drive/refuse-unknown-opt", ("list", A, "--root", A, "--force", "x")),
    case("drive/refuse-opt-no-value", ("list", A, "--root")),
    case("drive/refuse-root-on-download", ("download", A + "/a.pdf", "--root", A)),
    case("drive/refuse-to-on-list", ("list", A, "--root", A, "--to", "{C}")),
    case("drive/refuse-no-args", ()),
    case("drive/refuse-no-path", ("list",)),
    case("drive/refuse-status-args", ("status", "x")),
]


@pytest.mark.parametrize("args", EXIT_ONE)
def test_refuse_exit(proton, args):
    p = proton
    f = {"Cl": p.Cl, "C": posix(p.C)}
    assert p.pdx(*[a.format(**f) for a in args]) == "1"


@pytest.mark.checks("drive/refuse-write-ops")
def test_refuse_write_ops(proton):
    p = proton
    got = [p.pdx("upload", A, "--root", A), p.pdx("trash", A + "/a.pdf", "--root", A),
           p.pdx("delete", A + "/a.pdf"), p.pdx("auth", "login")]
    assert got == ["1"] * 4


@pytest.fixture(scope="module")
def link(proton, run):
    """$C/link -> $tmp/elsewhere: a symlink, or on Windows a directory
    junction when no symlink can be made (drive.py refuses junctions too).
    None when neither could be made."""
    p = proton
    target, ln = p.tmp / "elsewhere", p.C / "link"
    target.mkdir(exist_ok=True)
    p.C.mkdir(parents=True, exist_ok=True)
    try:
        os.symlink(str(target), str(ln), target_is_directory=True)
    except OSError:
        if IS_WIN:
            subprocess.run(["cmd", "/c", "mklink", "/J", str(ln), str(target)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    # As the reader's bash sees it: Git Bash shows a junction as a link.
    ok = bash_out(run, '[ -L "$1" ] && echo yes', posix(ln)) == "yes"
    return ln if ok else None


@pytest.mark.parametrize("args", [
    case("drive/refuse-to-symlink", ("download", A + "/a.pdf", "--to", "{Cl}/link/sub")),
    case("drive/refuse-base-symlink", ("download", A + "/link/x.pdf", "--to", "{Cl}", "--base", A)),
])
def test_refuse_symlink(proton, link, args):
    if link is None:
        pytest.skip("no symlink or junction could be made")
    p = proton
    assert p.pdx(*[a.format(Cl=p.Cl) for a in args]) == "1"


# --- Git Bash path conversion ---------------------------------------------------
# Path conversion is off for Python and so for every CLI call (it turned
# /my-files/... into C:/Program Files/Git/my-files/...); the launcher converts
# drive.py's own path with cygpath instead. Fakes show both on Linux.

@pytest.mark.checks("drive/no-msys-pathconv")
def test_no_msys_pathconv(proton):
    r = proton.drive("list", A, "--root", A, merged=False, sh=True, FAKE_PD_ENV="1")
    lines = sorted(set(r.err.decode().splitlines()))
    assert "\n".join(lines) == "FAKE env MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL=*"


@pytest.mark.checks("drive/launcher-cygpath", "drive/download-native")
def test_launcher_cygpath(proton, run):
    """A fake cygpath logs its call, then hands over to the real one where
    there is one (Windows), so Python still gets a path it can open."""
    p = proton
    realcyg = bash_out(run, "command -v cygpath 2>/dev/null || true")
    cygbin = p.tmp / "cygbin"
    cygbin.mkdir()
    log = p.tmpl + "/cygpath.log"
    script = '#!/usr/bin/env bash\nprintf "%%s\\n" "$*" >> "%s"\n[ -z "%s" ] || exec "%s" "$@"\nprintf "%%s\\n" "$2"\n' % (
        log, realcyg, realcyg)
    (cygbin / "cygpath").write_bytes(script.encode())
    os.chmod(str(cygbin / "cygpath"), 0o755)
    # Put first on PATH from inside bash: Git's bin/bash.exe puts /usr/bin
    # (the real cygpath) ahead of a PATH handed to it.
    first_on_path = 'c=$1; ! command -v cygpath >/dev/null 2>&1 || c=$(cygpath -u "$1"); PATH="$c:$PATH"; shift; exec bash "$@"'
    r = p.run(["bash", "-c", first_on_path, "_", str(cygbin), DRIVE, "download", A + "/a.pdf", "--to", p.Cl + "/w", "--base", A],
              cwd=str(p.tmp), env=p.env(), merged=True)
    out = r.text(r.merged)
    with open(log) as f:
        assert f.read().rstrip("\n") == "-m %s/scripts/drive.py" % PLUGIN_P
    assert dl_call(out) == "%s %s/a.pdf %s/w/.proton-*" % (DL, A, p.Cl)


# --- refusals: the CLI --------------------------------------------------------

@pytest.mark.checks("drive/refuse-changed-syntax")
def test_refuse_changed_syntax(proton):
    r = proton.drive("download", A + "/a.pdf", FAKE_PD_SYNTAX="changed")
    assert r.rc == 1 and b"syntax changed" in r.merged, r


@pytest.mark.checks("drive/refuse-no-cli")
def test_refuse_no_cli(proton, run):
    """No CLI on PATH, but Python still there (on Windows it lives outside /usr/bin)."""
    p = proton
    out = bash_out(run, 'pydir=$(dirname "$(command -v python || command -v python3)")\n'
                   'cd "$1" && HOME="$2" PATH="/usr/bin:/bin:$pydir" bash "$3" list "$4" --root "$4" 2>&1; echo "exit=$?"',
                   p.tmpl, p.Hl, DRIVE, A)
    assert "not found on PATH" in out and out.endswith("exit=1"), out


# --- status ---------------------------------------------------------------------

@pytest.mark.checks("drive/status")
def test_status(proton):
    assert proton.pd("status", sh=True) == "proton: ok: Proton Drive CLI cli-drive@0.9.0+fake; syntax as recorded; signed in"


@pytest.mark.checks("drive/status-signed-out")
def test_status_signed_out(proton):
    r = proton.drive("status", FAKE_PD_SIGNEDOUT="1")
    assert r.rc == 1 and b"auth login" in r.merged, r


# --- changed (the fake's canned tree, FAKE_PD_TREE=1) ---------------------------

@pytest.fixture(scope="module")
def changed(proton):
    return proton.pdtree("changed", "2026-10-20", "--root", A, "--root", "/my-files/Projects/manual.pdf").split("\n")


@pytest.mark.parametrize("want,line", [
    case("drive/changed-same-day", True, "f 2026-10-20 15:21 12 %s/2026/contract.pdf" % A),
    case("drive/changed-quoted-name", True, 'f 2026-10-20 12:00 21 %s/a "quoted" name.pdf' % A),
    case("drive/changed-deep-escaped", True, "f 2026-10-25 07:00 8 %s/2026/sub\\/slash/deep.pdf" % A),
    case("drive/changed-proton-doc", True, "p 2026-10-21 09:30 5 %s/Notes" % A),
    case("drive/changed-file-root", True, "f 2026-10-22 08:00 10 /my-files/Projects/manual.pdf"),
    case("drive/changed-walk-count", True, "proton: walked 3 folders"),
])
def test_changed_lines(changed, want, line):
    assert (line in changed) == want, changed


@pytest.mark.parametrize("ok", [
    case("drive/changed-older-dropped", lambda out: not any("old.pdf" in ln for ln in out)),
    case("drive/changed-no-folders", lambda out: not any(ln.startswith("d ") for ln in out)),
    case("drive/changed-undecryptable", lambda out: any("cannot be decrypted" in ln for ln in out)),
    case("drive/changed-sorted", lambda out: [ln.split(" ")[1] for ln in out if ln[:2] in ("f ", "p ")]
         == ["2026-10-20", "2026-10-20", "2026-10-21", "2026-10-22", "2026-10-25"]),
])
def test_changed_other(changed, ok):
    assert ok(changed), changed


@pytest.mark.checks("drive/changed-newline-name")
def test_changed_newline_name(proton):
    out = [ln for ln in proton.pdtree("changed", "never", "--root", "/my-files/Odd").split("\n") if not ln.startswith("proton:")]
    assert out == ["f 2026-10-26 10:00 15 /my-files/Odd/line\\nbreak.pdf"]


@pytest.mark.checks("drive/changed-never")
def test_changed_never(proton):
    assert "old.pdf" in proton.pdtree("changed", "never", "--root", A)


@pytest.mark.parametrize("args", [
    case("drive/refuse-changed-no-root", ("changed", "never")),
    case("drive/refuse-changed-bad-date", ("changed", "yesterday", "--root", A)),
    case("drive/refuse-changed-path", ("changed", A, "--root", A)),
])
def test_refuse_changed(proton, args):
    assert proton.pdx(*args, FAKE_PD_TREE="1") == "1"


@pytest.mark.checks("drive/changed-format-changed")
def test_changed_format_changed(proton):
    r = proton.drive("changed", "never", "--root", A, FAKE_PD_TREE="1", FAKE_PD_FORMAT="changed")
    assert r.rc == 1 and b"no longer has the shape" in r.merged, r


# --- changed, parallel walk (the fake's /my-files/Wide tree) ------------------
# Several list calls run at once; the output must be what a serial walk
# prints. w1 is made slow so it finishes after its siblings: its warning must
# still come first, and its failure must win over a later one.

def _wide(p, **env):
    r = p.drive("changed", "never", "--root", W, FAKE_PD_TREE="1", **env)
    return r.merged.decode("utf-8", errors="surrogateescape") + "exit=%d" % r.rc


@pytest.mark.checks("drive/changed-parallel-order")
def test_parallel_order(proton):
    assert _wide(proton, FAKE_PD_SLOW=W + "/w1") == f"""\
proton: skipped a node whose name cannot be decrypted, in {W}/w1
proton: skipped a node whose name cannot be decrypted, in {W}/w2
f 2026-10-26 10:00 6 {W}/w3/a3.pdf
f 2026-10-27 10:00 6 {W}/w2/a2.pdf
f 2026-10-28 10:00 6 {W}/w1/a1.pdf
f 2026-10-29 10:00 5 {W}/w1/deep/d.pdf
f 2026-10-30 10:00 7 {W}/top.pdf
proton: walked 10 folders
exit=0"""


@pytest.mark.checks("drive/changed-info-roots-only", "drive/changed-list-each-once")
def test_parallel_calls(proton):
    log = proton.tmp / "calls.log"
    log.write_bytes(b"")
    _wide(proton, FAKE_PD_LOG=posix(log))
    calls = log.read_text().splitlines()
    assert [c for c in calls if c.startswith("filesystem info")] == ["filesystem info --json " + W]
    assert len([c for c in calls if c.startswith("filesystem list")]) == 10


@pytest.mark.checks("drive/changed-parallel-first-error", "drive/changed-parallel-error-exit",
                    "drive/changed-parallel-error-quiet")
def test_parallel_error(proton):
    out = _wide(proton, FAKE_PD_SLOW=W + "/w1", FAKE_PD_FAIL="%s/w1:%s/w3" % (W, W))
    lines = out.split("\n")
    assert "cannot list '%s/w1'" % W in out
    assert lines[-1] == "exit=1"
    assert [ln for ln in lines if ln.startswith("f ") or "walked" in ln or ("in %s/w2" % W) in ln] == []


@pytest.mark.checks("drive/changed-parallel-cancel")
def test_parallel_cancel(proton):
    """w1 fails at once while w2..w7 are slow. w1's worker takes w7 straight
    away (before the reader sees the failure); w8 is still queued and must
    be cancelled, not listed."""
    log = proton.tmp / "calls.log"
    log.write_bytes(b"")
    slow = ":".join("%s/w%d" % (W, i) for i in range(2, 8))
    out = _wide(proton, FAKE_PD_LOG=posix(log), FAKE_PD_FAIL=W + "/w1", FAKE_PD_SLOW=slow, FAKE_PD_SLOW_S="1")
    assert last(out) == "exit=1"
    assert [c for c in log.read_text().splitlines() if c.endswith(W + "/w8")] == []


# --- a locked CLI database (FAKE_PD_LOCKED) ------------------------------------
# CLI processes starting at once can fail with "database is locked"; the
# reader retries such a call three times (waits 1, 2, 4 s, plus up to 1 s at
# random), then refuses. In-process, the sleeps are recorded instead of
# slept; one test runs a retry through drive.sh and sleeps one wait for real.


@pytest.fixture
def indrive(proton, monkeypatch):
    """indrive(n, *argv) -> (exit code, stdout, stderr, calls, waits): the
    reader in-process against the fake CLI whose first n filesystem calls find
    the database locked, its sleeps recorded."""
    d = proton.module()
    waits = []
    monkeypatch.setattr(d.STOP, "wait", waits.append)
    monkeypatch.setattr(d.random, "random", lambda: 0.0)
    count = proton.tmp / "lock.count"

    def _run(n, *argv):
        if count.exists():
            count.unlink()
        r = proton.drive(*argv, merged=False, FAKE_PD_LOCKED=str(n), FAKE_PD_LOCK_COUNT=posix(count))
        return r.rc, r.out.decode(), r.err.decode(), count.read_text().strip(), waits
    return _run


@pytest.mark.checks("drive/lock-retried")
def test_lock_retried(indrive):
    assert indrive(2, "list", A + "/2026", "--root", A) == (
        0, "FAKE filesystem list --json %s/2026\n" % A, "", "3", [1, 2])


@pytest.mark.checks("drive/lock-retried-download")
def test_lock_retried_download(indrive, proton):
    to = proton.Cl + "/wiki-sources/lock"
    rc, out, err, calls, waits = indrive(2, "download", A + "/2026/contract.pdf", "--base", A, "--to", to)
    assert (rc, err, calls, waits) == (0, "", "4", [1, 2])
    assert out.split("\n")[-2:] == ["proton: downloaded to %s/2026/contract.pdf" % to, ""]


@pytest.mark.checks("drive/lock-refused")
def test_lock_refused(indrive):
    rc, out, err, calls, waits = indrive(5, "list", A + "/2026", "--root", A)
    assert (rc, calls, waits) == (1, "4", [1, 2, 4])
    assert "still locked after 3 retries" in err and "database is locked" in out + err, (out, err)


@pytest.mark.checks("drive/lock-retried-launcher")
def test_lock_retried_launcher(proton):
    """The whole reader, one real wait (1-2 s)."""
    count = proton.tmp / "lock.count"
    if count.exists():
        count.unlink()
    r = proton.drive("list", A + "/2026", "--root", A, sh=True, FAKE_PD_LOCKED="1", FAKE_PD_LOCK_COUNT=posix(count))
    assert (r.rc, Result.text(r.merged), count.read_text().strip()) == (
        0, "FAKE filesystem list --json %s/2026" % A, "2")
