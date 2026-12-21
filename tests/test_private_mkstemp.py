"""Temporary files in a folder the user may not write fail fast instead of hanging (Windows ACL case)."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from atmem import private_paths


def test_mkstemp_works_in_a_writable_folder(tmp_path):
    descriptor, name = private_paths.mkstemp(prefix=".t-", dir=tmp_path)
    os.close(descriptor)
    assert os.path.dirname(name) == str(tmp_path)
    folder = private_paths.mkdtemp(prefix=".d-", dir=tmp_path)
    assert os.path.isdir(folder)
    assert [p.name for p in tmp_path.iterdir() if p.name.startswith(".atmem-probe-")] == []


@pytest.mark.skipif(os.name != "nt", reason="Windows ACL deny")
def test_acl_denied_folder_raises_instead_of_spinning(tmp_path):
    denied = tmp_path / "denied"
    denied.mkdir()
    user = os.environ.get("USERNAME")
    subprocess.run(["icacls", str(denied), "/deny", f"{user}:(W,AD)"], check=True, capture_output=True)
    try:
        script = ("import sys; from atmem import private_paths\n"
                  "try:\n    private_paths.mkstemp(dir=sys.argv[1])\n"
                  "except PermissionError as e:\n    print('denied', e.filename)\n")
        result = subprocess.run([sys.executable, "-c", script, str(denied)], capture_output=True, text=True,
                                timeout=60)
        assert result.stdout.startswith("denied"), result.stderr
    finally:
        subprocess.run(["icacls", str(denied), "/remove:d", user], capture_output=True)
