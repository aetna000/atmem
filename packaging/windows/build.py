"""Build the Windows downloads: a folder with its own Python, as a zip and as an installer.

    python packaging/windows/build.py --wheel dist/atmem-X-py3-none-any.whl --output out

Runs on Windows with Visual Studio's C compiler and Inno Setup 6. The Python is the official
embeddable build, checked against a pinned SHA-256.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile

PYTHON = "3.12.10"
PYTHON_SHA256 = "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3"
HERE = Path(__file__).resolve().parent


def run(*command, **options):
    subprocess.run([str(part) for part in command], check=True, **options)


def compile_launcher(target: Path, work: Path) -> None:
    where = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft Visual Studio/Installer/vswhere.exe"
    studio = subprocess.run([str(where), "-latest", "-products", "*", "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                             "-property", "installationPath"], check=True, capture_output=True, text=True).stdout.strip()
    script = work / "compile.cmd"
    script.write_text(f'@call "{studio}\\VC\\Auxiliary\\Build\\vcvars64.bat" >nul || exit /b 1\r\n'
                      f'@cl /nologo /O1 /MT /W3 /D_CRT_SECURE_NO_WARNINGS "{HERE / "atmem.c"}" /Fo"{work}\\\\" /Fe"{target}" /link /SUBSYSTEM:CONSOLE || exit /b 1\r\n')
    run("cmd", "/c", script)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--wheel", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 12):
        raise SystemExit("run this with Python 3.12, so the packages match the bundled one")
    output, wheel = args.output.resolve(), args.wheel.resolve()
    version = wheel.name.split("-")[1]
    work, folder = output / "work", output / "atmem"
    for path in (work, folder / "python"):
        path.mkdir(parents=True)

    archive = work / "python.zip"
    urllib.request.urlretrieve(f"https://www.python.org/ftp/python/{PYTHON}/python-{PYTHON}-embed-amd64.zip", archive)
    found = sha256(archive.read_bytes()).hexdigest()
    if found != PYTHON_SHA256:
        raise SystemExit(f"the Python download has SHA-256 {found}, not the pinned one")
    with zipfile.ZipFile(archive) as source:
        source.extractall(folder / "python")
    # Only this folder's packages count, whatever Python the computer has.
    (folder / "python" / "python312._pth").write_text("python312.zip\n.\nLib\\site-packages\nimport site\n")
    packages = folder / "python" / "Lib" / "site-packages"
    run(sys.executable, "-m", "pip", "install", "--quiet", "--only-binary", ":all:", "--no-compile", "--target", packages, wheel)
    shutil.rmtree(packages / "bin", ignore_errors=True)
    # ONNX Runtime needs the C++ runtime, which a clean Windows does not have.
    for name in ("msvcp140.dll", "msvcp140_1.dll", "vcruntime140.dll", "vcruntime140_1.dll"):
        shutil.copy2(Path(os.environ["SystemRoot"]) / "System32" / name, folder / "python" / name)
    run(folder / "python" / "python.exe", "-m", "compileall", "-q", "-j", "0", packages)

    shutil.copy2(HERE / "atmem.cmd", folder / "atmem.cmd")
    shutil.copy2(HERE.parent.parent / "LICENSE", folder / "LICENSE.txt")
    compile_launcher(folder / "atmem.exe", work)
    run(folder / "atmem.exe", "--version")

    archive = output / "atmem-windows-x64.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as target:
        # Unpacked by hand, it is always the folder-only copy.
        target.writestr("portable", "AtMem keeps its memory in the data folder here.\r\n")
        target.writestr(".gitignore", "*\r\n")
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                target.write(path, path.relative_to(folder).as_posix())
    numbers = (re.findall(r"\d+", version) + ["0", "0", "0"])[:4]
    compiler = shutil.which("iscc") or Path(os.environ["ProgramFiles(x86)"]) / "Inno Setup 6" / "ISCC.exe"
    run(compiler, "/Qp", f"/DVersion={version}", f"/DFileVersion={'.'.join(numbers)}", f"/DSource={folder}", f"/DOutput={output}", HERE / "atmem.iss")
    for name in ("atmem-windows-x64.zip", "atmem-setup-windows-x64.exe"):
        path = output / name
        digest = sha256(path.read_bytes()).hexdigest()
        path.with_name(name + ".sha256").write_text(f"{digest}  {name}\n", newline="\n")
        print(f"{name}  {path.stat().st_size / 1e6:.0f} MB  {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
