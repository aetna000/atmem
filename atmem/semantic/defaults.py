"""Which embedder AtMem uses when nobody configured one.

Selection order (first match wins):

1. explicit configuration: ``ATMEM_EMBEDDER`` (``onnx``, ``ollama``,
   ``hashing``), or a subject whose active epoch was built by
   ``atmem semantic setup`` with a learned provider (that epoch is kept);
2. a local Ollama that already has ``nomic-embed-text`` (reused, never pulled);
3. the built-in ``nomic-embed-text-v1.5`` on ONNX Runtime, downloaded once
   into AtMem Home;
4. deterministic hashing vectors, only when no learned model can be obtained
   (for example offline before the first download). Status says so and names
   the one command that fixes it.

Nothing here downloads or loads a model on import.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import os
from pathlib import Path
import sys
import time
from typing import Any

PREFERENCE_ENV = "ATMEM_EMBEDDER"
AUTO_DOWNLOAD_ENV = "ATMEM_MODEL_DOWNLOAD"
OLLAMA_ENDPOINT = "http://127.0.0.1:11434"
OLLAMA_MODEL = "nomic-embed-text"
FIX_COMMAND = "atmem semantic download"
EMBED_EXISTING_COMMAND = "atmem semantic setup"
# Hashing epochs AtMem created by itself (never one an operator chose).
AUTOMATIC_HASHING_DIMENSIONS = 256
# A store this small moves from hashing to learned vectors automatically
# (a few seconds of CPU); larger stores are embedded by `atmem init` or
# `atmem semantic setup` so no ordinary call ever stalls for minutes.
AUTO_UPGRADE_RECORD_LIMIT = 500
# Recall refreshes a dirty index first only when this few records need new
# vectors and the epoch is small enough to copy quickly.
RECALL_REFRESH_EMBED_LIMIT = 32
RECALL_REFRESH_RECORD_LIMIT = 5000
_BACKGROUND_RETRY_SECONDS = 3600.0
_HASHING_PROVIDERS = {"hashing", "hashing-diagnostic", "hash", "deterministic-hashing"}


@dataclass(frozen=True, slots=True)
class EmbedderChoice:
    provider: str
    model: str
    learned: bool
    runs: str
    reason: str
    fix: str | None = None
    endpoint: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def preference() -> str:
    value = (os.environ.get(PREFERENCE_ENV) or "auto").strip().casefold()
    aliases = {"": "auto", "builtin": "onnx", "built-in": "onnx", "off": "hashing", "none": "hashing"}
    value = aliases.get(value, value)
    return value if value in {"auto", "onnx", "ollama", "hashing"} else "auto"


def is_hashing(provider: str | None) -> bool:
    return str(provider or "").casefold() in _HASHING_PROVIDERS


_OLLAMA_PROBES: dict[tuple[str, str], tuple[float, bool]] = {}
_OLLAMA_PROBE_TTL_SECONDS = 30.0


def ollama_has_model(endpoint: str = OLLAMA_ENDPOINT, model: str = OLLAMA_MODEL) -> bool:
    """True when a loopback Ollama already serves ``model`` (no pull, short timeout)."""
    key = (endpoint, model)
    cached = _OLLAMA_PROBES.get(key)
    if cached is not None and time.monotonic() - cached[0] < _OLLAMA_PROBE_TTL_SECONDS:
        return cached[1]
    try:
        from atmem.semantic.providers import _ollama_model_digest

        _ollama_model_digest(endpoint, model, timeout=0.5)
        present = True
    except Exception:
        present = False
    _OLLAMA_PROBES[key] = (time.monotonic(), present)
    return present


def runtime_available() -> bool:
    """True when ONNX Runtime and tokenizers are installed (found, not imported).

    They are base dependencies wherever they publish a build. ONNX Runtime has
    no build for every new Python on release day, so there the install leaves
    it out and AtMem uses Ollama's nomic-embed-text when present.
    """
    import importlib.util

    return all(importlib.util.find_spec(name) is not None for name in ("onnxruntime", "tokenizers"))


def runtime_fix() -> str:
    version = f"{sys.version_info.major}.{sys.version_info.minor}"
    return (f"ONNX Runtime has no build for Python {version} yet: use Python 3.10-3.14 for the built-in "
            f"model, or run Ollama and `ollama pull {OLLAMA_MODEL}`")


def choose_default(*, probe_ollama: bool = True, home: str | Path | None = None) -> EmbedderChoice:
    """Decide the default embedder without downloading or loading anything."""
    from atmem.semantic import builtin

    wanted = preference()
    builtin_choice = EmbedderChoice(
        "onnx", builtin.MODEL_NAME, True,
        "on this computer (built in, ONNX Runtime on the CPU)", "built-in",
    )
    if wanted == "hashing":
        return EmbedderChoice(
            "hashing", "token-hash-256", False, "on this computer (keyword hashing)",
            "configured", fix=f"unset {PREFERENCE_ENV} to use the built-in model",
        )
    if wanted == "ollama" or (wanted == "auto" and probe_ollama):
        if ollama_has_model():
            return EmbedderChoice(
                "ollama", OLLAMA_MODEL, True, f"Ollama at {OLLAMA_ENDPOINT} (this computer)",
                "configured" if wanted == "ollama" else "ollama-present",
                endpoint=OLLAMA_ENDPOINT,
            )
        if wanted == "ollama":
            return EmbedderChoice(
                "hashing", "token-hash-256", False, "on this computer (keyword hashing)",
                "ollama-unavailable",
                fix=f"start Ollama and run `ollama pull {OLLAMA_MODEL}`, or unset {PREFERENCE_ENV}",
            )
    if not runtime_available():
        return EmbedderChoice(
            "hashing", "token-hash-256", False, "on this computer (keyword hashing)",
            "runtime-missing", fix=runtime_fix(),
        )
    if builtin.model_present(home):
        return builtin_choice if wanted == "auto" else EmbedderChoice(
            **{**builtin_choice.to_dict(), "reason": "configured"}
        )
    return EmbedderChoice(
        "hashing", "token-hash-256", False, "on this computer (keyword hashing)",
        "model-missing", fix=FIX_COMMAND,
    )


def create_default_embedder(choice: EmbedderChoice) -> Any:
    from atmem.semantic.providers import HashingEmbedder, OllamaEmbedder

    if choice.provider == "onnx":
        from atmem.semantic.builtin import OnnxEmbedder

        return OnnxEmbedder()
    if choice.provider == "ollama":
        return OllamaEmbedder(choice.model, endpoint=choice.endpoint or OLLAMA_ENDPOINT)
    return HashingEmbedder(dimensions=AUTOMATIC_HASHING_DIMENSIONS)


def automatic_download_allowed() -> bool:
    value = (os.environ.get(AUTO_DOWNLOAD_ENV) or "1").strip().casefold()
    return value not in {"0", "false", "no", "off"} and preference() in {"auto", "onnx"}


def start_background_download(home: str | Path | None = None) -> bool:
    """Fetch the built-in model in a detached process; at most one try per hour.

    Used on first use from Python so a call never waits for a 520 MiB download. The next
    sync after the files are verified moves the store to learned vectors.
    """
    if not automatic_download_allowed():
        return False
    from atmem.semantic import builtin

    if builtin.model_present(home):
        return False
    try:
        root = builtin.model_directory(home)
        root.mkdir(parents=True, exist_ok=True)
        marker = root / ".last-automatic-fetch"
        try:
            if time.time() - marker.stat().st_mtime < _BACKGROUND_RETRY_SECONDS:
                return False
        except OSError:
            pass
        marker.write_text(str(int(time.time())), encoding="utf-8")
        import subprocess

        environment = dict(os.environ)
        if home is not None:
            environment["ATMEM_HOME"] = str(home)
        options: dict[str, Any] = {
            "stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL, "env": environment, "close_fds": True,
        }
        if os.name == "nt":
            options["creationflags"] = (
                getattr(subprocess, "DETACHED_PROCESS", 0)
                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                | getattr(subprocess, "CREATE_NO_WINDOW", 0)
            )
        else:
            options["start_new_session"] = True
        subprocess.Popen(  # noqa: S603 - fixed module entry point, no shell
            [sys.executable, "-m", "atmem.semantic.builtin", "fetch", "--quiet"], **options
        )
        return True
    except OSError:
        return False


def needs_default_rebuild(epoch: dict[str, Any] | None) -> bool:
    """True for epochs AtMem may replace on its own with the default embedder.

    That is: no epoch, AtMem's automatic hashing epoch, or a built-in ONNX
    epoch whose model digest is not the model this AtMem release pins (an
    upgrade). Operator-chosen epochs are never replaced automatically.
    """
    if epoch is None:
        return True
    identity = epoch.get("identity") or {}
    provider = str(identity.get("provider") or epoch.get("provider") or "")
    if is_hashing(provider):
        return int(epoch.get("dimensions") or 0) == AUTOMATIC_HASHING_DIMENSIONS
    if provider == "onnx":
        from atmem.semantic.builtin import MODEL_DIGEST

        return str(identity.get("model_digest") or "") != MODEL_DIGEST
    return False


def semantic_summary(database: str | Path | None = None, *, probe_ollama: bool = True) -> dict[str, Any]:
    """What `atmem status` shows: on/off, model, where it runs, the fix.

    When a learned model is available it also reads the default store's
    vector index to report subjects still waiting for learned vectors and
    subjects whose Ollama epoch cannot be queried right now.
    """
    from atmem.semantic import builtin

    choice = choose_default(probe_ollama=probe_ollama)
    summary: dict[str, Any] = {
        "format": "atmem-semantic-summary-v1",
        "enabled": choice.learned,
        "provider": choice.provider,
        "model": choice.model,
        "runs": choice.runs,
        "reason": choice.reason,
        "fix": choice.fix,
        "builtin_model": {
            "name": builtin.MODEL_NAME,
            "revision": builtin.HF_REVISION,
            "file": builtin.ONNX_FILE.remote_path,
            "sha256": builtin.ONNX_FILE.sha256,
            "bytes": builtin.DOWNLOAD_BYTES,
            "present": builtin.model_present(),
            "path": str(builtin.model_directory()),
        },
        "subjects_waiting": [],
        "subjects_on_stopped_ollama": [],
    }
    if choice.learned:
        from atmem.show import memory_files

        epochs = [pair for path in ([database] if database is not None else memory_files())
                  for pair in _active_epochs(path)]
        summary["subjects_waiting"] = [
            subject for subject, epoch in epochs if needs_default_rebuild(epoch)
        ]
        if probe_ollama and not ollama_has_model():
            summary["subjects_on_stopped_ollama"] = [
                subject for subject, epoch in epochs
                if str((epoch.get("identity") or {}).get("provider")) == "ollama"
            ]
        if summary["subjects_waiting"]:
            summary["fix"] = EMBED_EXISTING_COMMAND
    return summary


def _active_epochs(database: str | Path | None) -> list[tuple[str, dict[str, Any]]]:
    try:
        if database is None:
            from atmem.memory import default_database_path

            database = default_database_path()
        from atmem.semantic.index import default_index_path

        index_path = default_index_path(database)
        if not index_path.exists():
            return []
        from atmem.core.storage import HouseholdPolicy
        from atmem.semantic.index import SemanticIndex

        index = SemanticIndex(index_path, policy=HouseholdPolicy.load(database))
        try:
            subjects = [
                str(row["subject_id"])
                for row in index._conn.execute(
                    "SELECT subject_id FROM vector_subjects ORDER BY subject_id"
                ).fetchall()
            ]
            pairs = [(subject, index.active_epoch(subject)) for subject in subjects]
        finally:
            index.close()
        return [(subject, epoch) for subject, epoch in pairs if epoch is not None]
    except Exception:
        return []
