"""PowerShell 7 is available for the tests that need it, and the helper's
fail-or-skip rule when it is not."""

import shutil
import subprocess

import pytest

import conftest


def test_pwsh_is_7_3_or_later():
    out = subprocess.run([conftest.pwsh(), "-NoProfile", "-NonInteractive", "-Command",
                          "$PSVersionTable.PSVersion.ToString()"],
                         capture_output=True, text=True, check=True).stdout.strip()
    major, minor = (int(x) for x in out.split(".")[:2])
    assert (major, minor) >= (7, 3), out


@pytest.mark.parametrize("is_win, ci, outcome", [
    (True, "1", pytest.fail.Exception),
    (True, "", pytest.fail.Exception),  # CI counts by presence, not value
    (True, None, pytest.skip.Exception),
    (False, "1", pytest.skip.Exception),
])
def test_helper_without_pwsh(monkeypatch, is_win, ci, outcome):
    monkeypatch.setattr(shutil, "which", lambda name: None)
    monkeypatch.setattr(conftest, "IS_WIN", is_win)
    if ci is None:
        monkeypatch.delenv("CI", raising=False)
    else:
        monkeypatch.setenv("CI", ci)
    with pytest.raises(outcome):
        conftest.pwsh()
