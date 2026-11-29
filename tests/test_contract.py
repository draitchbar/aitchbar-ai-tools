"""The wiki contract's golden transcript, through drive.sh as a wiki runs it.
wiki-tools' proton-files contract (plugins/wiki/sources/proton-files/SOURCE.md
there) relies on these outputs.
Change the golden file only together with that contract."""

import difflib

import pytest
from conftest import IS_WIN, TESTS, A, bash_out, last


def _transcript(p):
    out = []
    out.append("# changed 2026-10-20, two roots\n")
    r = p.drive("changed", "2026-10-20", "--root", A, "--root", "/my-files/Projects/manual.pdf", FAKE_PD_TREE="1", sh=True)
    out.append(r.merged.decode("utf-8", errors="surrogateescape"))
    out.append("# download with --to and --base\n")
    out.append(last(p.pd("download", A + "/2026/sub\\/slash/deep.pdf", "--to", "~/.cache/wiki-sources/w/drive", "--base", A, sh=True)) + "\n")
    out.append("# refusals: exit codes\n")
    out.append("outside root %s\n" % p.pdx("list", "/my-files/Projects", "--root", A, sh=True))
    out.append("unknown op %s\n" % p.pdx("upload", A, "--root", A, sh=True))
    out.append("to outside cache %s\n" % p.pdx("download", A + "/a.pdf", "--to", "/tmp", sh=True))
    return "".join(out).rstrip("\n")


@pytest.mark.checks("contract/golden")
def test_golden(proton, run):
    out = _transcript(proton)
    # The home as Python prints it, then as bash would.
    homes = [proton.Hl]
    if IS_WIN:
        homes.append(bash_out(run, 'cygpath -u "$1"', proton.Hl))
    for h in homes:
        out = out.replace(h, "<HOME>")
    with open(str(TESTS / "proton" / "wiki-contract.golden"), encoding="utf-8", newline="") as f:
        want = f.read().rstrip("\n")
    if out != want:
        diff = "\n".join(difflib.unified_diff(want.split("\n"), out.split("\n"), "golden", "now", lineterm=""))
        pytest.fail("a different transcript:\n" + diff)
