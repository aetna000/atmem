"""AtMem Home created from an elevated Windows session stays usable unelevated."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from atmem.private_paths import adopt_user_as_default_owner


def test_noop_off_windows():
    if os.name == "nt":
        pytest.skip("POSIX behaviour")
    assert adopt_user_as_default_owner() is False


@pytest.mark.skipif(os.name != "nt", reason="Windows token owner")
def test_new_private_directories_are_owned_by_the_user(tmp_path):
    script = (
        "import os, atmem, ctypes, sys\n"
        "from atmem.private_paths import _current_sid, _sid_text, _windows_api\n"
        "p = sys.argv[1]; os.mkdir(p, 0o700)\n"
        "c, w, adv, kernel = _windows_api()\n"
        "owner = c.c_void_p(); sd = c.c_void_p()\n"
        "assert adv.GetNamedSecurityInfoW(p, 1, 1, c.byref(owner), None, None, None, c.byref(sd)) == 0\n"
        "print(_sid_text(owner) == _current_sid())\n"
    )
    target = tmp_path / "home"
    out = subprocess.run([sys.executable, "-c", script, str(target)], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "True", out.stderr
    # A second call is a no-op once the owner is already the user.
    assert adopt_user_as_default_owner() is False
