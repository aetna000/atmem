"""Package and validate leaderboard submissions. CI runs `validate` on every pull request."""
from __future__ import annotations

import hashlib
import io
import json
import platform
import zipfile
from pathlib import Path

from . import score

HARNESS_VERSION = "atmem-bench-incident-1.0.0-draft"
REQUIRED = ("manifest.json", "trials.jsonl")


def _sha256(path: str) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def package(trials: str, cases: str, out: str, *, notes: str = "") -> dict:
    rows = [json.loads(line) for line in open(trials, encoding="utf-8")]
    systems = sorted({(r["system"], r["version"], r["procedure"]) for r in rows})
    manifest = {"harness": HARNESS_VERSION, "cases_sha256": _sha256(cases), "trials": len(rows),
                "systems": [{"system": s, "version": v, "procedure": p} for s, v, p in systems],
                "python": platform.python_version(), "platform": platform.platform(), "notes": notes}
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("manifest.json", json.dumps(manifest, indent=2))
        bundle.write(trials, "trials.jsonl")
    return manifest


def validate(zip_path: str, cases: str, *, split: str = "test") -> dict:
    """Check a submission against the frozen case file and recompute every score."""
    problems = []
    with zipfile.ZipFile(zip_path) as bundle:
        names = set(bundle.namelist())
        for name in REQUIRED:
            if name not in names:
                problems.append(f"missing {name}")
        if problems:
            return {"ok": False, "problems": problems}
        manifest = json.loads(bundle.read("manifest.json"))
        rows = [json.loads(line) for line in io.TextIOWrapper(bundle.open("trials.jsonl"), encoding="utf-8")]
    if manifest.get("cases_sha256") != _sha256(cases):
        problems.append("trials were not produced from the frozen case file")
    if manifest.get("harness") != HARNESS_VERSION:
        problems.append(f"harness {manifest.get('harness')} differs from {HARNESS_VERSION}")
    expected = {json.loads(line)["case_id"] for line in open(cases, encoding="utf-8") if json.loads(line)["split"] == split}
    for system in manifest["systems"]:
        ran = {r["case_id"] for r in rows if (r["system"], r["version"], r["procedure"]) ==
               (system["system"], system["version"], system["procedure"])}
        missing = expected - ran
        if missing and not manifest.get("subset"):
            problems.append(f"{system['system']} {system['procedure']}: {len(missing)} cases missing")
        if ran - expected:
            problems.append(f"{system['system']}: trials for unknown cases")
    return {"ok": not problems, "problems": problems, "scores": score.summarize(rows)}
