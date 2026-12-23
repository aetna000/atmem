"""Built-in local embedder: nomic-embed-text-v1.5 on ONNX Runtime.

This is the default learned embedder of a base ``pip install atmem``. The model
files come from one pinned Hugging Face revision and every file is checked
against a SHA-256 recorded here, so an index built on one machine can only be
queried with byte-identical weights. The model digest bound into every vector
epoch is the SHA-256 of the ONNX file; a changed file is a different model and
forces re-embedding, never mixing.

Nothing heavy is imported with this module: ``onnxruntime``, ``tokenizers`` and
``numpy`` load on the first embedding, and ``urllib.request`` only when a
download actually starts.
"""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from threading import RLock
import time
from typing import Any, Callable, Sequence


MODEL_NAME = "nomic-ai/nomic-embed-text-v1.5"
MODEL_SLUG = "nomic-embed-text-v1.5"
DISPLAY_NAME = "nomic-embed-text v1.5"
HF_REPOSITORY = "nomic-ai/nomic-embed-text-v1.5"
HF_REVISION = "e9b6763023c676ca8431644204f50c2b100d9aab"
DIMENSIONS = 768
DEFAULT_MAX_TOKENS = 2048
# Upper bound on padded tokens per ONNX call. Attention memory grows with
# batch x length^2, so long inputs run in small batches and short ones in large.
DEFAULT_BATCH_TOKENS = 8192
DEFAULT_MAX_BATCH = 32
MIRROR_ENV = "ATMEM_MODEL_MIRROR"
DOWNLOAD_HOST = "https://huggingface.co"


@dataclass(frozen=True, slots=True)
class ModelFile:
    remote_path: str
    local_name: str
    sha256: str
    size: int


# The full-precision export. Measured against Ollama `nomic-embed-text` (the
# model behind the published DolphinBench run): cosine 1.0000 on 60 texts.
# The int8 `model_quantized.onnx` (131 MiB) was rejected: cosine 0.955 to this
# model, nDCG@10 0.828 vs 0.842 on a SciFact subset, and its dynamic
# activation quantization makes a vector depend on what it is batched with.
ONNX_FILE = ModelFile(
    "onnx/model.onnx",
    "model.onnx",
    "147d5aa88c2101237358e17796cf3a227cead1ec304ec34b465bb08e9d952965",
    547_310_275,
)
TOKENIZER_FILE = ModelFile(
    "tokenizer.json",
    "tokenizer.json",
    "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
    711_396,
)
MODEL_FILES = (TOKENIZER_FILE, ONNX_FILE)
MODEL_DIGEST = f"sha256:{ONNX_FILE.sha256}"
DOWNLOAD_BYTES = sum(item.size for item in MODEL_FILES)

ProgressCallback = Callable[[int, int], None]

_RUNTIME_LOCK = RLock()
_RUNTIMES: dict[tuple[str, str, int], tuple[Any, Any]] = {}
_VERIFIED: dict[tuple[str, int, int], str] = {}


class ModelUnavailableError(RuntimeError):
    """The built-in model files are absent or do not match their pinned digests."""


def model_directory(home: str | Path | None = None) -> Path:
    """``<AtMem Home>/models/nomic-embed-text-v1.5/<revision>/``."""
    from atmem.home.layout import resolve_home

    shared = os.environ.get("ATMEM_MODEL_DIR")
    if shared and home is None:
        # One verified copy shared by several AtMem homes (tests, CI, multi-user boxes).
        return Path(shared).expanduser() / MODEL_SLUG / HF_REVISION
    from atmem.show import main_home

    own = resolve_home(home)
    shared, private = (root / "models" / MODEL_SLUG / HF_REVISION for root in (main_home(own), own))
    # One copy for every agent of this AtMem Home; an agent that already fetched its own keeps using it.
    return private if not (shared / ONNX_FILE.local_name).exists() and (private / ONNX_FILE.local_name).exists() else shared


def model_present(home: str | Path | None = None) -> bool:
    """Cheap presence check (sizes only); :func:`verify_model` checks digests."""
    root = model_directory(home)
    try:
        return all((root / item.local_name).stat().st_size == item.size for item in MODEL_FILES)
    except OSError:
        return False


def verify_model(home: str | Path | None = None) -> str:
    """Return the model digest after checking every file's pinned SHA-256.

    A digest is recomputed only when a file's size or mtime changed since it
    was last verified (a marker beside the files records that), so recall does
    not re-hash 520 MiB on every query.
    """
    root = model_directory(home)
    for item in MODEL_FILES:
        path = root / item.local_name
        actual = _verified_sha256(path, item)
        if actual != item.sha256:
            raise ModelUnavailableError(
                f"built-in model file {item.local_name} does not match its pinned "
                f"SHA-256; run `atmem semantic download` to replace it"
            )
    return MODEL_DIGEST


def _verified_sha256(path: Path, item: ModelFile) -> str:
    try:
        stat = path.stat()
    except OSError as exc:
        raise ModelUnavailableError(
            "the built-in embedding model is not downloaded; "
            "run `atmem semantic download` (or `atmem init`)"
        ) from exc
    if stat.st_size != item.size:
        raise ModelUnavailableError(
            f"built-in model file {item.local_name} is incomplete; "
            "run `atmem semantic download`"
        )
    key = (str(path), stat.st_size, stat.st_mtime_ns)
    cached = _VERIFIED.get(key)
    if cached is not None:
        return cached
    marker = path.parent / ".verified.json"
    try:
        recorded = json.loads(marker.read_text(encoding="utf-8")).get(item.local_name) or {}
    except (OSError, ValueError):
        recorded = {}
    if (
        recorded.get("size") == stat.st_size
        and recorded.get("mtime_ns") == stat.st_mtime_ns
        and recorded.get("sha256") == item.sha256
    ):
        _VERIFIED[key] = item.sha256
        return item.sha256
    actual = _file_sha256(path)
    if actual == item.sha256:
        _record_verified(marker, item.local_name, stat.st_size, stat.st_mtime_ns, actual)
        _VERIFIED[key] = actual
    return actual


def _record_verified(marker: Path, name: str, size: int, mtime_ns: int, digest: str) -> None:
    try:
        current = json.loads(marker.read_text(encoding="utf-8"))
        if not isinstance(current, dict):
            current = {}
    except (OSError, ValueError):
        current = {}
    current[name] = {"size": size, "mtime_ns": mtime_ns, "sha256": digest}
    temporary = marker.with_name(f"{marker.name}.{os.getpid()}.tmp")
    try:
        temporary.write_text(json.dumps(current, sort_keys=True), encoding="utf-8")
        os.replace(temporary, marker)
    except OSError:
        # The marker is an optimisation only; verification already happened.
        try:
            temporary.unlink()
        except OSError:
            pass


def _file_sha256(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _file_url(item: ModelFile) -> str:
    base = (os.environ.get(MIRROR_ENV) or DOWNLOAD_HOST).rstrip("/")
    return f"{base}/{HF_REPOSITORY}/resolve/{HF_REVISION}/{item.remote_path}"


def download_model(
    home: str | Path | None = None,
    *,
    progress: ProgressCallback | None = None,
    retries: int = 4,
    timeout: float = 60.0,
) -> Path:
    """Fetch the pinned model files once, resumably, then verify them.

    Each file is written to ``<name>.part``; an interrupted download resumes
    with an HTTP range request. A file is moved into place only after its
    SHA-256 matches the pinned value, so a reader never sees a partial or
    substituted model. ``progress(done_bytes, total_bytes)`` covers all files.
    One process downloads at a time (others wait on a lock file).
    """
    from atmem.locking import ProcessFileLock

    root = model_directory(home)
    root.mkdir(parents=True, exist_ok=True)
    with ProcessFileLock(root / ".download.lock", blocking=True):
        done = 0
        for item in MODEL_FILES:
            target = root / item.local_name
            if target.exists() and target.stat().st_size == item.size:
                try:
                    if _verified_sha256(target, item) == item.sha256:
                        done += item.size
                        if progress:
                            progress(done, DOWNLOAD_BYTES)
                        continue
                except ModelUnavailableError:
                    pass
                target.unlink()
            _download_file(
                item, target, offset=done, progress=progress,
                retries=retries, timeout=timeout,
            )
            done += item.size
        verify_model(home)
    return root


def _download_file(
    item: ModelFile,
    target: Path,
    *,
    offset: int,
    progress: ProgressCallback | None,
    retries: int,
    timeout: float,
) -> None:
    from urllib.error import HTTPError, URLError
    from urllib.request import Request, urlopen

    partial = target.with_name(target.name + ".part")
    url = _file_url(item)
    last_error: Exception | None = None
    for attempt in range(max(1, retries)):
        have = partial.stat().st_size if partial.exists() else 0
        if have > item.size:
            partial.unlink()
            have = 0
        if have < item.size:
            headers = {"User-Agent": "atmem-model-fetch"}
            if have:
                headers["Range"] = f"bytes={have}-"
            try:
                with urlopen(Request(url, headers=headers), timeout=timeout) as response:  # noqa: S310
                    status = getattr(response, "status", 200)
                    if have and status != 206:
                        # The server ignored the range; start this file over.
                        have = 0
                    mode = "ab" if have else "wb"
                    with partial.open(mode) as handle:
                        while True:
                            chunk = response.read(1024 * 256)
                            if not chunk:
                                break
                            handle.write(chunk)
                            have += len(chunk)
                            if have > item.size:
                                break
                            if progress:
                                progress(offset + have, DOWNLOAD_BYTES)
            except (HTTPError, URLError, OSError, TimeoutError) as exc:
                last_error = exc
                if isinstance(exc, HTTPError) and exc.code == 416:
                    partial.unlink(missing_ok=True)
                time.sleep(min(8.0, 0.5 * 2 ** attempt))
                continue
        if partial.exists() and partial.stat().st_size == item.size:
            if _file_sha256(partial) == item.sha256:
                os.replace(partial, target)
                stat = target.stat()
                _record_verified(
                    target.parent / ".verified.json", item.local_name,
                    stat.st_size, stat.st_mtime_ns, item.sha256,
                )
                return
            last_error = ModelUnavailableError(
                f"downloaded {item.local_name} does not match its pinned SHA-256"
            )
        partial.unlink(missing_ok=True)
    raise ModelUnavailableError(
        f"could not download the built-in embedding model ({item.local_name}): "
        f"{last_error}. Check the network and run `atmem semantic download`."
    )


def terminal_progress(stream: Any = None) -> ProgressCallback:
    """One self-overwriting progress line on a terminal, sparse lines otherwise."""
    output = stream or sys.stderr
    interactive = bool(getattr(output, "isatty", lambda: False)())
    state = {"last": -1.0, "shown": -1}

    def show(done: int, total: int) -> None:
        percent = int(100 * done / max(1, total))
        now = time.monotonic()
        if done < total and (
            percent == state["shown"]
            or (not interactive and percent - state["shown"] < 25)
            or now - state["last"] < 0.1
        ):
            return
        state["last"], state["shown"] = now, percent
        line = (
            f"Downloading {DISPLAY_NAME} embedding model  {percent:3d}%  "
            f"{done / 2**20:6.1f}/{total / 2**20:.1f} MiB"
        )
        if interactive:
            output.write("\r" + line + ("\n" if done >= total else ""))
        else:
            output.write(line + "\n")
        output.flush()

    return show


def _load_runtime(onnx_path: Path, tokenizer_path: Path, max_tokens: int) -> tuple[Any, Any]:
    key = (str(onnx_path), MODEL_DIGEST, int(max_tokens))
    with _RUNTIME_LOCK:
        runtime = _RUNTIMES.get(key)
        if runtime is not None:
            return runtime
        try:
            import onnxruntime
            from tokenizers import Tokenizer
        except ImportError as exc:  # pragma: no cover - base dependencies
            raise ModelUnavailableError(
                "onnxruntime and tokenizers are required for the built-in embedder; "
                "reinstall with `pip install --upgrade atmem`"
            ) from exc
        options = onnxruntime.SessionOptions()
        options.graph_optimization_level = onnxruntime.GraphOptimizationLevel.ORT_ENABLE_ALL
        options.log_severity_level = 3
        session = onnxruntime.InferenceSession(
            str(onnx_path), options, providers=["CPUExecutionProvider"]
        )
        runtime = (session, _tokenizer_encoder(Tokenizer, tokenizer_path, max_tokens))
        _RUNTIMES[key] = runtime
        return runtime


def _tokenizer_encoder(tokenizer_class: Any, path: Path, max_tokens: int) -> Callable[[list[str]], list[list[int]]]:
    """Encode a batch to unpadded, truncated token ids on tokenizers 0.x and 1.x."""
    tokenizer = tokenizer_class.from_file(str(path))
    if hasattr(tokenizer, "enable_truncation"):
        tokenizer.no_padding()
        tokenizer.enable_truncation(max_length=int(max_tokens))
        encode = tokenizer.encode_batch
    else:  # tokenizers >= 1.0 compiles an immutable encoder
        from tokenizers import Truncation

        tokenizer.truncation = Truncation(max_length=int(max_tokens))
        tokenizer.padding = None
        encode = tokenizer.compile().encode_batch

    def encode_ids(texts: list[str]) -> list[list[int]]:
        return [list(item.ids) for item in encode(texts)]

    return encode_ids


class OnnxEmbedder:
    """nomic-embed-text-v1.5 through ONNX Runtime, entirely on this computer.

    Pooling follows the model card for full-width (768-d) vectors: mean over
    the attention mask, then L2 normalisation. The Matryoshka layer norm only
    matters when vectors are truncated, which AtMem never does.
    """

    def __init__(
        self,
        model: str = MODEL_NAME,
        *,
        model_version: str = "unverified",
        dimensions: int | None = None,
        home: str | Path | None = None,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        batch_tokens: int = DEFAULT_BATCH_TOKENS,
    ) -> None:
        if model not in {MODEL_NAME, MODEL_SLUG, "nomic-embed-text"}:
            raise ValueError(f"the built-in ONNX embedder only provides {MODEL_NAME}")
        if dimensions not in (None, DIMENSIONS):
            raise ValueError(f"{MODEL_NAME} produces {DIMENSIONS}-dimensional vectors")
        if not 16 <= int(max_tokens) <= 8192:
            raise ValueError("max_tokens must be between 16 and 8192")
        from atmem.semantic.providers import _model_profile

        self.model = MODEL_NAME
        self.home = home
        self.max_tokens = int(max_tokens)
        self.batch_tokens = max(self.max_tokens, int(batch_tokens))
        self.directory = model_directory(home)
        self.model_digest = verify_model(home)
        if model_version.startswith("sha256:") and model_version != self.model_digest:
            raise ValueError(
                "built-in model digest mismatch: "
                f"expected {model_version!r}, current {self.model_digest!r}"
            )
        self.model_version = self.model_digest
        self.profile = _model_profile("onnx", MODEL_NAME)
        self.profile["dimensions"] = DIMENSIONS

    @property
    def identity(self) -> dict[str, Any]:
        return {
            "provider": "onnx",
            "model": self.model,
            "version": self.model_version,
            "revision": self.model_version,
            "model_digest": self.model_digest,
            "source": f"huggingface:{HF_REPOSITORY}@{HF_REVISION}/{ONNX_FILE.remote_path}",
            "tokenizer_sha256": f"sha256:{TOKENIZER_FILE.sha256}",
            "runtime": "onnxruntime-cpu",
            "pooling": "mean",
            "max_tokens": self.max_tokens,
            "normalization": "l2",
            "distance": "cosine",
            **self.profile,
        }

    def verify_identity(self) -> None:
        current = verify_model(self.home)
        if current != self.model_digest:
            raise ValueError(
                "built-in model changed after embedder initialization: "
                f"expected {self.model_digest!r}, current {current!r}"
            )

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        from atmem.semantic.providers import _embedding_text

        return self._embed([_embedding_text(text, self.profile, "document") for text in texts])

    def embed_query(self, text: str) -> list[float]:
        from atmem.semantic.providers import _embedding_text

        return self._embed([_embedding_text(text, self.profile, "query")])[0]

    def _embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        import numpy

        session, encode = _load_runtime(
            self.directory / ONNX_FILE.local_name,
            self.directory / TOKENIZER_FILE.local_name,
            self.max_tokens,
        )
        encoded = encode(list(texts))
        order = sorted(range(len(encoded)), key=lambda index: len(encoded[index]))
        results: list[list[float] | None] = [None] * len(encoded)
        start = 0
        while start < len(order):
            longest = max(1, len(encoded[order[start]]))
            stop = start + 1
            while stop < len(order) and stop - start < DEFAULT_MAX_BATCH:
                longest = max(longest, len(encoded[order[stop]]))
                if longest * (stop - start + 1) > self.batch_tokens:
                    break
                stop += 1
            batch = order[start:stop]
            width = max(len(encoded[index]) for index in batch)
            ids = numpy.zeros((len(batch), width), dtype=numpy.int64)
            mask = numpy.zeros((len(batch), width), dtype=numpy.int64)
            for row, index in enumerate(batch):
                tokens = encoded[index]
                ids[row, : len(tokens)] = tokens
                mask[row, : len(tokens)] = 1
            hidden = session.run(
                None,
                {
                    "input_ids": ids,
                    "attention_mask": mask,
                    "token_type_ids": numpy.zeros_like(ids),
                },
            )[0]
            weights = mask[..., None].astype(hidden.dtype)
            pooled = (hidden * weights).sum(axis=1) / numpy.clip(
                weights.sum(axis=1), 1e-9, None
            )
            norms = numpy.linalg.norm(pooled, axis=1, keepdims=True)
            pooled = pooled / numpy.clip(norms, 1e-12, None)
            if not numpy.isfinite(pooled).all():
                raise ValueError("built-in embedder produced a non-finite vector")
            for row, index in enumerate(batch):
                results[index] = pooled[row].astype(float).tolist()
            start = stop
        return [vector for vector in results if vector is not None]


def _main(argv: Sequence[str] | None = None) -> int:
    """``python -m atmem.semantic.builtin fetch [--quiet]`` (background fetch)."""
    arguments = list(sys.argv[1:] if argv is None else argv)
    if not arguments or arguments[0] != "fetch":
        print("usage: python -m atmem.semantic.builtin fetch [--quiet]", file=sys.stderr)
        return 2
    try:
        download_model(progress=None if "--quiet" in arguments else terminal_progress())
    except (ModelUnavailableError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(_main())
