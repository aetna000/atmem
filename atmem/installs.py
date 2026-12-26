"""Which AtMem runs: the command agents are given, and other copies that come first in a terminal."""

from __future__ import annotations

import os
from pathlib import Path
from importlib.metadata import PackageNotFoundError, version
import re
import shlex
import shutil
import site
import subprocess
import sys

NAMES = ("atmem.exe", "atmem.cmd", "atmem.bat") if os.name == "nt" else ("atmem",)


def _safe_path_flags() -> list[str]:
    # Without one of these, `python -m atmem` run in a project loads that project's own `atmem` folder.
    if sys.version_info >= (3, 11):
        return ["-P"]
    # -I also hides `pip install --user` packages and PYTHONPATH, so only when AtMem does not need them.
    here = Path(__file__).resolve()
    inside = any(here.is_relative_to(Path(folder).resolve()) for folder in site.getsitepackages())
    return ["-I"] if inside else []


def module_arguments(module: str, *arguments: str) -> list[str]:
    """Python's arguments to run one of AtMem's modules, whatever folder it is started in."""
    return [*_safe_path_flags(), "-m", module, *arguments]


def without_flags(arguments: object) -> list:
    """The arguments of a saved command without the flags above, which older versions did not write."""
    if not isinstance(arguments, list):
        return []
    return arguments[1:] if arguments[:1] in (["-P"], ["-I"]) else arguments


def _program_command() -> Path | None:
    """The command of a copy put here by AtMem's own installer: APP/bin/atmem, or APP/atmem.exe on Windows."""
    app = Path(sys.executable).parent.parent if os.name == "nt" else Path(sys.executable).parent.parent.parent
    if os.name == "nt":
        return next((app / name for name in NAMES if (app / name).is_file()), None)
    found = app / "bin" / "atmem"
    try:
        return found if "/python/bin/python" in found.read_text(encoding="utf-8") else None
    except (OSError, UnicodeDecodeError):
        return None


def own_command() -> Path | None:
    """The full path of the ``atmem`` command that belongs to this copy."""
    folder = Path(sys.executable).parent
    folders = [folder, folder / "Scripts"] if os.name == "nt" else [folder]
    return _program_command() or next((place / name for place in folders for name in NAMES if (place / name).is_file()), None)


def _version_of(command: str) -> str | None:
    try:
        shown = subprocess.run([command, "--version"], capture_output=True, text=True, timeout=15, cwd=Path.home(),
                               stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    found = re.search(r"\batmem (\d+\.\d+\.\d+\S*)", shown.stdout)
    return found.group(1) if found else None


def other_copy_first() -> dict | None:
    """The AtMem of another version that typing ``atmem`` starts instead of this one, and how to change that."""
    if ".atmem-app" in Path(sys.executable).parts:
        return None  # A copy for one folder is always started by its path.
    try:
        this, first, own = version("atmem"), shutil.which("atmem"), own_command()
        if first is None or (own is not None and Path(first).resolve() == own.resolve()):
            return None
        found = _version_of(first)
    except (OSError, PackageNotFoundError):
        return None
    if found is None or found == this:
        return None
    fix = None
    # A Python environment has its own atmem on purpose, so only an installed program offers to go first.
    if _program_command() is not None and not (Path(first).parent.parent / "conda-meta").is_dir() and not (
            Path(first).parent.parent / "pyvenv.cfg").is_file():
        sudo = "" if os.access(Path(first).parent, os.W_OK) else "sudo "
        kept = f"{first}-{found}"
        if os.name == "nt":
            fix = f'ren "{first}" "atmem-{found}{Path(first).suffix}"'
        elif Path(first).is_symlink():
            fix = f"{sudo}ln -sf {shlex.quote(str(own))} {shlex.quote(first)}"
        else:
            fix = (f"{sudo}mv {shlex.quote(first)} {shlex.quote(kept)} && "
                   f"{sudo}ln -s {shlex.quote(str(own))} {shlex.quote(first)}")
    return {"path": first, "version": found, "this_version": this, "this_command": str(own) if own else None, "fix": fix}


def describe(other: dict) -> str:
    text = f"Typing atmem starts AtMem {other['version']} ({other['path']}), not this {other['this_version']}."
    if other["fix"]:
        return f"{text} To change that, run: {other['fix']}"
    return f"{text} Start this one with: {other['this_command']}" if other["this_command"] else text
