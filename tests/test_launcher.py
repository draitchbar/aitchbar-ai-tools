"""drive.sh's launcher: Python 3.9 or later, found by probing (no cache), or
refuse."""

import os
import shutil

import pytest
from conftest import DRIVE, IS_WIN, bash_out, case

# A PATH without Python, and the bash to run drive.sh with. Windows: a copied
# bash.exe can't find its DLLs outside /usr/bin, and Git Bash's /usr/bin has
# no Python anyway, so /usr/bin serves as the Python-free PATH there.
_RUN = '''
u() { if command -v cygpath >/dev/null 2>&1; then cygpath -u "$1"; else printf '%s' "$1"; fi; }
nopy=$(u "$4") nobash=$(u "$4")/bash
if command -v cygpath >/dev/null 2>&1; then nopy=/usr/bin nobash=/usr/bin/bash; fi
p="$(u "$3"):$nopy"
[ -z "$5" ] || p="$(u "$3"):$(u "$5"):$nopy"
cd "$1" && HOME="$2" PATH="$p" "$nobash" "$6" status 2>&1; echo "exit=$?"
'''


@pytest.fixture(scope="module")
def nopy(proton):
    d = proton.tmp / "nopy"
    d.mkdir()
    if not IS_WIN:
        for b in ("bash", "dirname", "cat"):
            os.symlink(shutil.which(b), str(d / b))
    return d


@pytest.fixture(scope="module")
def oldpy(proton):
    d = proton.tmp / "oldpy"
    d.mkdir()
    for n in ("python3", "python"):
        (d / n).write_bytes(b'#!/usr/bin/env bash\necho "old /usr/bin/python3"\n')
        os.chmod(str(d / n), 0o755)
    return d


@pytest.mark.parametrize("extra", [case("drive/launcher-no-python", None), case("drive/launcher-old-python", "oldpy")])
def test_launcher_refuses(proton, run, nopy, oldpy, extra):
    p = proton
    out = bash_out(run, _RUN, p.tmpl, p.Hl, str(p.fakebin), str(nopy), str(oldpy) if extra else "", DRIVE)
    assert "no Python 3.9 or later" in out and out.endswith("exit=1"), out
