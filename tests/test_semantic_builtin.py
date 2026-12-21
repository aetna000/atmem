"""Built-in ONNX embedder: pinned files, pooling, default selection, no downloads.

Unit tests use a fake model directory and a fake ONNX session; the real model
test downloads ~523 MiB and runs only with ATMEM_REAL_MODEL=1.
"""

from __future__ import annotations

from hashlib import sha256
import io
import json
import math
import os
from pathlib import Path
import subprocess
import sys
from urllib.error import URLError

import pytest

from atmem import Memory
from atmem.semantic import SemanticIndex, builtin, default_index_path, defaults


def _digest(data: bytes) -> str:
    return sha256(data).hexdigest()


class FakeSession:
    """Deterministic stand-in for an ONNX BERT: hidden state per token id."""

    def __init__(self) -> None:
        self.calls: list[tuple[int, int]] = []

    def run(self, _outputs, feeds):
        import numpy

        ids = feeds["input_ids"]
        assert set(feeds) == {"input_ids", "attention_mask", "token_type_ids"}
        self.calls.append(ids.shape)
        hidden = numpy.zeros(ids.shape + (builtin.DIMENSIONS,), dtype=numpy.float32)
        for row in range(ids.shape[0]):
            for column in range(ids.shape[1]):
                token = int(ids[row, column])
                # Padding (id 0) gets a large value so leaking it is visible.
                hidden[row, column, token % builtin.DIMENSIONS] = 1.0 if token else 50.0
                hidden[row, column, (token * 7 + 3) % builtin.DIMENSIONS] += 0.5
        return [hidden]


def _fake_encode(texts):
    return [[101] + [sum(word.encode()) % 997 + 1000 for word in text.split()] + [102] for text in texts]


@pytest.fixture
def fake_model(tmp_path, monkeypatch):
    """A verified fake model in a temporary AtMem Home, with a fake runtime."""
    home = tmp_path / "home"
    monkeypatch.setenv("ATMEM_HOME", str(home))
    monkeypatch.delenv("ATMEM_EMBEDDER", raising=False)
    onnx_bytes = b"fake-onnx-weights" * 64
    tokenizer_bytes = b'{"fake": "tokenizer"}'
    onnx_file = builtin.ModelFile("onnx/model_quantized.onnx", "model_quantized.onnx", _digest(onnx_bytes), len(onnx_bytes))
    tokenizer_file = builtin.ModelFile("tokenizer.json", "tokenizer.json", _digest(tokenizer_bytes), len(tokenizer_bytes))
    monkeypatch.setattr(builtin, "ONNX_FILE", onnx_file)
    monkeypatch.setattr(builtin, "TOKENIZER_FILE", tokenizer_file)
    monkeypatch.setattr(builtin, "MODEL_FILES", (tokenizer_file, onnx_file))
    monkeypatch.setattr(builtin, "MODEL_DIGEST", f"sha256:{onnx_file.sha256}")
    monkeypatch.setattr(builtin, "DOWNLOAD_BYTES", onnx_file.size + tokenizer_file.size)
    monkeypatch.setattr(builtin, "_VERIFIED", {})
    session = FakeSession()
    encoded: list[str] = []

    def encode(texts):
        encoded.extend(texts)
        return _fake_encode(texts)

    monkeypatch.setattr(builtin, "_load_runtime", lambda *_args: (session, encode))
    monkeypatch.setattr(defaults, "_OLLAMA_PROBES", {})
    monkeypatch.setattr(defaults, "ollama_has_model", lambda *a, **k: False)
    directory = builtin.model_directory()
    directory.mkdir(parents=True)
    (directory / onnx_file.local_name).write_bytes(onnx_bytes)
    (directory / tokenizer_file.local_name).write_bytes(tokenizer_bytes)
    return {
        "home": home, "directory": directory, "session": session, "encoded": encoded,
        "onnx": onnx_bytes, "tokenizer": tokenizer_bytes,
    }


def test_mean_pooling_ignores_padding_and_preserves_order(fake_model) -> None:
    embedder = builtin.OnnxEmbedder()
    alone = embedder.embed_documents(["short text"])[0]
    batch = embedder.embed_documents(["a much longer text with many more words", "short text"])
    assert len(batch) == 2 and len(alone) == builtin.DIMENSIONS
    assert math.isclose(sum(value * value for value in alone), 1.0, rel_tol=1e-6)
    # Padding the short text to the long one's width must not change it.
    assert max(abs(a - b) for a, b in zip(alone, batch[1])) < 1e-6
    assert batch[0] != batch[1]


def test_model_prefixes_are_applied_per_role(fake_model) -> None:
    embedder = builtin.OnnxEmbedder()
    embedder.embed_documents(["I am allergic to peanuts."])
    embedder.embed_query("what food should I avoid?")
    assert fake_model["encoded"] == [
        "search_document: I am allergic to peanuts.",
        "search_query: what food should I avoid?",
    ]


def test_batches_respect_the_token_budget(fake_model) -> None:
    embedder = builtin.OnnxEmbedder(max_tokens=16, batch_tokens=16)
    embedder.embed_documents(["one two three four five six"] * 5)
    # 8 tokens per text and a 16-token budget: never more than 2 per call.
    assert all(rows * width <= 16 for rows, width in fake_model["session"].calls)


def test_identity_is_bound_to_the_exact_onnx_digest(fake_model) -> None:
    embedder = builtin.OnnxEmbedder()
    identity = embedder.identity
    assert identity["provider"] == "onnx"
    assert identity["model"] == builtin.MODEL_NAME
    assert identity["model_digest"] == identity["version"] == builtin.MODEL_DIGEST
    assert identity["dimensions"] == 768
    assert identity["query_prefix"] == "search_query: "
    assert identity["document_prefix"] == "search_document: "
    with pytest.raises(ValueError, match="digest mismatch"):
        builtin.OnnxEmbedder(model_version="sha256:" + "0" * 64)


def test_a_changed_model_file_is_never_used(fake_model) -> None:
    embedder = builtin.OnnxEmbedder()
    path = fake_model["directory"] / builtin.ONNX_FILE.local_name
    path.write_bytes(b"X" * len(fake_model["onnx"]))  # same size, other bytes
    os.utime(path, ns=(1, 1))
    with pytest.raises(builtin.ModelUnavailableError, match="pinned"):
        embedder.verify_identity()
    with pytest.raises(builtin.ModelUnavailableError):
        builtin.OnnxEmbedder()


def test_missing_model_names_the_fix(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("ATMEM_HOME", str(tmp_path))
    with pytest.raises(builtin.ModelUnavailableError, match="atmem semantic download"):
        builtin.OnnxEmbedder()


class _Response(io.BytesIO):
    def __init__(self, data: bytes, status: int) -> None:
        super().__init__(data)
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()


def test_download_resumes_verifies_and_moves_atomically(fake_model, monkeypatch) -> None:
    import urllib.request

    directory = fake_model["directory"]
    for item in builtin.MODEL_FILES:
        (directory / item.local_name).unlink()
    payloads = {
        builtin.ONNX_FILE.remote_path: fake_model["onnx"],
        builtin.TOKENIZER_FILE.remote_path: fake_model["tokenizer"],
    }
    requests: list[tuple[str, str | None]] = []
    failed_once: set[str] = set()

    def fake_urlopen(request, timeout):
        url = request.full_url
        assert f"/resolve/{builtin.HF_REVISION}/" in url
        path = url.split(f"/resolve/{builtin.HF_REVISION}/", 1)[1]
        data = payloads[path]
        header = request.get_header("Range")
        requests.append((path, header))
        start = int(header.split("=")[1].rstrip("-")) if header else 0
        if path not in failed_once:
            failed_once.add(path)
            # Deliver half, then drop the connection.
            class Broken(_Response):
                def read(self, size=-1):
                    chunk = super().read(size)
                    if not chunk:
                        raise URLError("connection reset")
                    return chunk
            return Broken(data[: len(data) // 2], 200)
        return _Response(data[start:], 206 if start else 200)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(builtin.time, "sleep", lambda _s: None)
    seen: list[tuple[int, int]] = []
    builtin.download_model(progress=lambda done, total: seen.append((done, total)))
    assert builtin.verify_model() == builtin.MODEL_DIGEST
    assert not list(directory.glob("*.part"))
    # The second request for each file resumed from where the first stopped.
    assert any(header and header.startswith("bytes=") for _path, header in requests)
    assert seen[-1] == (builtin.DOWNLOAD_BYTES, builtin.DOWNLOAD_BYTES)


def test_download_with_a_wrong_checksum_leaves_no_model(fake_model, monkeypatch) -> None:
    import urllib.request

    directory = fake_model["directory"]
    for item in builtin.MODEL_FILES:
        (directory / item.local_name).unlink()

    def fake_urlopen(request, timeout):
        size = next(item.size for item in builtin.MODEL_FILES if request.full_url.endswith(item.remote_path))
        return _Response(b"Z" * size, 200)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(builtin.time, "sleep", lambda _s: None)
    with pytest.raises(builtin.ModelUnavailableError, match="SHA-256"):
        builtin.download_model(retries=2)
    assert not builtin.model_present()
    assert not any(directory.iterdir()) or all(
        path.name.startswith(".") for path in directory.iterdir()
    )


def test_default_selection_order(fake_model, monkeypatch) -> None:
    assert defaults.choose_default().provider == "onnx"
    monkeypatch.setattr(defaults, "ollama_has_model", lambda *a, **k: True)
    choice = defaults.choose_default()
    assert (choice.provider, choice.reason) == ("ollama", "ollama-present")
    monkeypatch.setenv("ATMEM_EMBEDDER", "onnx")
    assert defaults.choose_default().provider == "onnx"
    monkeypatch.setenv("ATMEM_EMBEDDER", "hashing")
    assert defaults.choose_default().learned is False
    monkeypatch.delenv("ATMEM_EMBEDDER")
    monkeypatch.setattr(defaults, "ollama_has_model", lambda *a, **k: False)
    for item in builtin.MODEL_FILES:
        (fake_model["directory"] / item.local_name).unlink()
    choice = defaults.choose_default()
    assert (choice.provider, choice.learned, choice.fix) == ("hashing", False, "atmem semantic download")


def test_mem0_api_uses_learned_vectors_by_default(fake_model, tmp_path) -> None:
    memory = Memory(tmp_path / "m.db")
    memory.add("I am allergic to peanuts.", user_id="alex")
    memory.add("My sister lives in Lisbon.", user_id="alex")
    memory.search("peanuts", user_id="alex")
    index = SemanticIndex(default_index_path(tmp_path / "m.db"), policy=memory.policy)
    try:
        epoch = index.active_epoch("alex")
        assert epoch["provider"] == "onnx" and epoch["dimensions"] == 768
        assert epoch["identity"]["model_digest"] == builtin.MODEL_DIGEST
    finally:
        index.close()
    memory.close()


def test_recall_uses_the_onnx_epoch_after_reopening(fake_model, tmp_path) -> None:
    database = tmp_path / "m.db"
    memory = Memory(database)
    memory.add("I am allergic to peanuts.", user_id="alex")
    memory.close()
    reopened = Memory(database)
    similarities, provider = reopened._semantic_similarities("alex", "peanuts")
    reopened.close()
    assert provider == "onnx" and similarities


def test_missing_model_keeps_hashing_and_never_blocks(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("ATMEM_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("ATMEM_EMBEDDER", raising=False)
    monkeypatch.setattr(defaults, "ollama_has_model", lambda *a, **k: False)
    started: list[bool] = []
    monkeypatch.setattr(defaults, "start_background_download", lambda *a, **k: started.append(True) or True)
    memory = Memory(tmp_path / "m.db")
    memory.add("I am allergic to peanuts.", user_id="alex")
    assert memory.search("peanuts", user_id="alex")["results"]
    report = memory.sync_default_vectors("alex")
    memory.close()
    assert report["embedder"]["provider"] == "hashing-diagnostic"
    assert started
    summary = defaults.semantic_summary(tmp_path / "m.db", probe_ollama=False)
    assert summary["enabled"] is False
    assert summary["fix"] == "atmem semantic download"


def test_large_hashing_store_waits_for_explicit_setup(fake_model, tmp_path, monkeypatch) -> None:
    database = tmp_path / "m.db"
    monkeypatch.setenv("ATMEM_EMBEDDER", "hashing")
    memory = Memory(database)
    for text in ("I like tea.", "I live in Oslo.", "My cat is Max."):
        memory.remember("u1", text)
    memory.close()
    monkeypatch.delenv("ATMEM_EMBEDDER")
    monkeypatch.setattr(defaults, "AUTO_UPGRADE_RECORD_LIMIT", 2)
    memory = Memory(database)
    memory.remember("u1", "I drive a blue car.")
    report = memory.sync_default_vectors("u1")
    memory.close()
    assert report["embedder"]["provider"] == "hashing-diagnostic"
    assert report["learned_upgrade"]["command"] == "atmem semantic setup"
    summary = defaults.semantic_summary(database, probe_ollama=False)
    assert summary["enabled"] is True and summary["subjects_waiting"] == ["u1"]
    assert summary["fix"] == "atmem semantic setup"


def test_small_hashing_store_upgrades_and_an_operator_choice_is_kept(fake_model, tmp_path, monkeypatch) -> None:
    from atmem.semantic import HashingEmbedder

    database = tmp_path / "m.db"
    monkeypatch.setenv("ATMEM_EMBEDDER", "hashing")
    memory = Memory(database)
    memory.remember("u1", "I like tea.")
    memory.remember("u2", "I like coffee.")
    memory.close()
    memory = Memory(database, auto_vectors=False)
    index = SemanticIndex(default_index_path(database), policy=memory.policy)
    index.build(memory, "u2", HashingEmbedder(dimensions=64))  # operator's explicit choice
    index.close()
    memory.close()
    monkeypatch.delenv("ATMEM_EMBEDDER")
    memory = Memory(database)
    upgraded = memory.sync_default_vectors("u1")
    kept = memory.sync_default_vectors("u2")
    memory.close()
    assert upgraded["embedder"]["provider"] == "onnx"
    assert kept["embedder"]["provider"] == "hashing-diagnostic" and kept["dimensions"] == 64


def test_semantic_setup_without_arguments_embeds_every_subject(fake_model, tmp_path, monkeypatch, capsys) -> None:
    from atmem import cli

    database = tmp_path / "m.db"
    monkeypatch.setenv("ATMEM_DB", str(database))
    monkeypatch.setenv("ATMEM_EMBEDDER", "hashing")
    memory = Memory(database)
    memory.remember("u1", "I prefer aisle seats.")
    memory.remember("u2", "I prefer window seats.")
    memory.close()
    monkeypatch.delenv("ATMEM_EMBEDDER")
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: False)
    monkeypatch.setattr(sys, "argv", ["atmem", "semantic", "setup", "--json"])
    cli.main()
    result = json.loads(capsys.readouterr().out)
    assert {row["subject_id"] for row in result["subjects"]} == {"u1", "u2"}
    assert {row["build"]["embedder"]["provider"] for row in result["subjects"]} == {"onnx"}


def test_status_text_says_on_model_and_where(fake_model, capsys) -> None:
    from atmem import cli

    cli._print_semantic_summary(defaults.semantic_summary(probe_ollama=False), heading="Semantic search")
    output = capsys.readouterr().out
    assert "Status            on" in output
    assert "nomic-embed-text v1.5 (768-d)" in output
    assert "on this computer (built in, ONNX Runtime on the CPU)" in output


def test_status_text_says_off_and_the_one_fix(tmp_path, monkeypatch, capsys) -> None:
    from atmem import cli

    monkeypatch.setenv("ATMEM_HOME", str(tmp_path))
    monkeypatch.delenv("ATMEM_EMBEDDER", raising=False)
    cli._print_semantic_summary(defaults.semantic_summary(probe_ollama=False), heading="Semantic search")
    output = capsys.readouterr().out
    assert "off (keyword matching only)" in output
    assert "run `atmem semantic download`" in output


def test_builtin_module_import_stays_light() -> None:
    probe = (
        "import sys, atmem.semantic.builtin, atmem.semantic.defaults;"
        "print([m for m in ('onnxruntime','tokenizers','numpy','urllib.request','ssl') if m in sys.modules])"
    )
    result = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, check=True)
    assert result.stdout.strip() == "[]"


@pytest.mark.skipif(os.environ.get("ATMEM_REAL_MODEL") != "1", reason="downloads ~523 MiB; set ATMEM_REAL_MODEL=1")
def test_real_model_download_and_parity(tmp_path, monkeypatch) -> None:
    home = os.environ.get("ATMEM_REAL_MODEL_HOME") or str(tmp_path / "home")
    monkeypatch.setenv("ATMEM_HOME", home)
    builtin.download_model(progress=builtin.terminal_progress())
    assert builtin.verify_model() == builtin.MODEL_DIGEST
    embedder = builtin.OnnxEmbedder()
    documents = embedder.embed_documents(["I am allergic to peanuts.", "My preferred editor is Vim."])
    query = embedder.embed_query("what food should I avoid?")
    similarity = [sum(a * b for a, b in zip(query, vector)) for vector in documents]
    assert similarity[0] > similarity[1]
    try:
        from atmem.semantic import OllamaEmbedder

        reference = OllamaEmbedder("nomic-embed-text")
    except Exception:
        return
    expected = reference.embed_documents(["I am allergic to peanuts."])[0]
    cosine = sum(a * b for a, b in zip(expected, documents[0]))
    assert cosine > 0.9


def test_missing_onnx_runtime_names_the_fix_and_skips_the_download(monkeypatch):
    """On a Python ONNX Runtime has no build for, AtMem says so instead of downloading a model it cannot run."""
    import importlib.util

    from atmem.semantic import defaults

    real = importlib.util.find_spec
    monkeypatch.setattr(importlib.util, "find_spec",
                        lambda name, *a, **k: None if name == "onnxruntime" else real(name, *a, **k))
    monkeypatch.setenv("ATMEM_EMBEDDER", "auto")
    monkeypatch.setattr(defaults, "ollama_has_model", lambda *a, **k: False)
    choice = defaults.choose_default()
    assert choice.provider == "hashing" and choice.reason == "runtime-missing"
    assert "ONNX Runtime has no build for Python" in choice.fix and "ollama pull nomic-embed-text" in choice.fix
