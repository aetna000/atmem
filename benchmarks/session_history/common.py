"""Paths, dataset pins and small helpers shared by the session-history benchmark.

Everything the benchmark writes (dataset, fake homes, indexes, results) lives under one
bench directory, given with ``--bench-dir`` or ``$ATMEM_SESSION_BENCH_DIR``. Nothing is
written to the repository and nothing is read from the user's own ``~/.claude``.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ENV_BENCH_DIR = "ATMEM_SESSION_BENCH_DIR"

# LongMemEval V1-S, cleaned (the file cocomem's harness uses). MIT licence.
DATASET_REPO = "xiaowu0162/longmemeval-cleaned"
DATASET_REVISION = "98d7416c24c778c2fee6e6f3006e7a073259d48f"
DATASET_FILE = "longmemeval_s_cleaned.json"
DATASET_SHA256 = "d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442"
DATASET_URL = (
    f"https://huggingface.co/datasets/{DATASET_REPO}/resolve/{DATASET_REVISION}/{DATASET_FILE}"
)

# Every fake session runs in this working directory; Claude Code names the project
# folder after it (every character that is not a letter or digit becomes "-").
SESSION_CWD = "/work"


def cwd_slug(cwd: str) -> str:
    return "".join(ch if ch.isascii() and ch.isalnum() else "-" for ch in cwd)


def bench_dir(explicit: str | Path | None = None) -> Path:
    raw = explicit or os.environ.get(ENV_BENCH_DIR)
    if not raw:
        raise SystemExit(f"Give --bench-dir or set {ENV_BENCH_DIR} (a folder outside the repo).")
    path = Path(raw).expanduser().resolve()
    assert_not_real_home(path)
    return path


def assert_not_real_home(path: Path) -> None:
    """Refuse a path that is, or is inside, the user's real Claude Code or Codex folders."""
    real_home = Path.home().resolve()
    resolved = path.expanduser().resolve()
    for guarded in (real_home / ".claude", real_home / ".codex", real_home / ".cocomem"):
        if resolved == guarded or guarded in resolved.parents:
            raise SystemExit(f"refusing to use {resolved}: it is real user data")
    if resolved == real_home:
        raise SystemExit("refusing to use the real home directory")


@dataclass(frozen=True)
class QuestionPaths:
    """Where one question's fake home, answer key and indexes live."""

    root: Path

    @property
    def home(self) -> Path:  # HOME for every system run on this question
        return self.root / "home"

    @property
    def claude_config_dir(self) -> Path:  # CLAUDE_CONFIG_DIR
        return self.home / ".claude"

    @property
    def projects(self) -> Path:
        return self.claude_config_dir / "projects"

    @property
    def project_dir(self) -> Path:
        return self.projects / cwd_slug(SESSION_CWD)

    @property
    def key_file(self) -> Path:
        """Session uuid -> dataset session id and evidence flag. Never inside ``home``."""
        return self.root / "key.json"

    def index_dir(self, system: str) -> Path:
        return self.root / "idx" / system


def question_paths(bench: Path, question_id: str) -> QuestionPaths:
    return QuestionPaths(bench / "w" / question_id)


def dataset_path(bench: Path) -> Path:
    return bench / "data" / DATASET_FILE


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def load_dataset(bench: Path, *, verify: bool = True) -> list[dict[str, Any]]:
    path = dataset_path(bench)
    if not path.is_file():
        raise SystemExit(f"{path} is missing. Download it with:\n  curl -L -o {path} {DATASET_URL}")
    if verify:
        got = sha256_file(path)
        if got != DATASET_SHA256:
            raise SystemExit(f"{path}: sha256 {got}, expected {DATASET_SHA256}")
    with path.open(encoding="utf-8") as f:
        data: list[dict[str, Any]] = json.load(f)
    return data


def is_abstention(question_id: str) -> bool:
    return question_id.endswith("_abs")


def select_questions(
    items: list[dict[str, Any]], *, sample: int | None = None, seed: int = 20261219
) -> list[dict[str, Any]]:
    """All questions in dataset order, or a fixed random sample of them (sorted back)."""
    if sample is None or sample >= len(items):
        return list(items)
    rng = random.Random(seed)
    chosen = set(rng.sample(range(len(items)), sample))
    return [item for i, item in enumerate(items) if i in chosen]


def dir_size(path: Path) -> int:
    total = 0
    if not path.exists():
        return 0
    for p in path.rglob("*"):
        try:
            if p.is_file() and not p.is_symlink():
                total += p.stat().st_size
        except OSError:
            continue
    return total


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))
