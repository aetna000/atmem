"""Install exactly one locally built AtBot and AtMem wheel cross-platform."""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys


def one(pattern: str) -> Path:
    matches = sorted(Path().glob(pattern))
    if len(matches) != 1:
        raise SystemExit(f"expected one {pattern}, found {len(matches)}")
    return matches[0]


atbot = one("atbot-dist/atmem_atbot-*.whl")
# pip is present in every installation-test environment. Match using the
# same compatibility tags it will apply when installing the release.
from pip._vendor.packaging.tags import sys_tags
from pip._vendor.packaging.utils import parse_wheel_filename

supported = set(sys_tags())
candidates = [wheel for wheel in Path("dist").glob("atmem-*.whl")
              if supported.intersection(parse_wheel_filename(wheel.name)[3])]
if len(candidates) != 1:
    raise SystemExit(f"expected one compatible AtMem wheel, found {candidates}")
atmem = candidates[0]
subprocess.run(
    [sys.executable, "-m", "pip", "install", str(atbot), str(atmem)],
    check=True,
)
