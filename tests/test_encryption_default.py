"""Encryption at rest is on by default for AtMem's default memory store."""

from __future__ import annotations

from argparse import Namespace
import os
from pathlib import Path
import sqlite3
import stat
import subprocess
import sys

import pytest

from atmem import Memory, cli
from atmem.core.storage import HouseholdPolicy, SQLITE_HEADER

pytestmark = pytest.mark.skipif(
    not __import__("atmem.core.keys", fromlist=["x"]).sqlcipher_runtime_status()["available"],
    reason="sqlcipher3 is a base dependency; this environment lacks it",
)


@pytest.fixture
def home(tmp_path, monkeypatch):
    root = tmp_path / "atmem-home"
    monkeypatch.setenv("ATMEM_HOME", str(root))
    monkeypatch.delenv("ATMEM_DB", raising=False)
    monkeypatch.delenv("ATMEM_DB_KEY", raising=False)
    # Never touch the developer's real dashboard from a test.
    from atmem import dashboard_daemon

    monkeypatch.setattr(dashboard_daemon, "manage_dashboard_daemon",
                        lambda action, **_kw: {"running": False})
    return root


def _store(root: Path) -> Path:
    return root / "memory" / "memories.db"


def _key(root: Path) -> Path:
    return root / "identity" / "keys" / "db.key"


def _header(path: Path) -> bytes:
    return path.read_bytes()[: len(SQLITE_HEADER)]


def _args(**values) -> Namespace:
    return Namespace(**{"json": False, "encrypt": None, "key_backend": None, **values})


def _plaintext_store(root: Path, text: str = "My favourite editor is Helix") -> None:
    memory = Memory(encrypted=False)
    try:
        memory.remember("user", text, force=True)
    finally:
        memory.close()
    assert _header(_store(root)) == SQLITE_HEADER


def _assert_owner_only(path: Path) -> None:
    if os.name == "nt":
        from atmem.private_paths import private_path

        assert private_path(path)
    else:
        assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_init_creates_a_new_default_store_encrypted(home, capsys) -> None:
    result = cli._init_encryption(_args())

    output = capsys.readouterr().out
    assert result["action"] == "created"
    assert HouseholdPolicy.load(_store(home)).state == "encrypted"
    assert _header(_store(home)) != SQLITE_HEADER
    _assert_owner_only(_key(home))
    assert str(_key(home)) in output
    assert "without it the memory cannot be read" in output
    assert "atmem household status" in output
    # The key lives in AtMem Home but outside the database folder.
    assert _store(home).parent not in _key(home).parents
    key_text = _key(home).read_text(encoding="utf-8").strip()
    assert key_text not in output


def test_memory_with_no_path_opens_the_encrypted_default_store(home) -> None:
    cli._init_encryption(_args())
    memory = Memory()
    try:
        assert memory.policy.state == "encrypted"
        memory.remember("user", "I prefer TypeScript for frontend work", force=True)
    finally:
        memory.close()
    reopened = Memory()
    try:
        assert reopened.recall("user", "TypeScript")
    finally:
        reopened.close()
    with pytest.raises(sqlite3.DatabaseError):
        sqlite3.connect(_store(home)).execute("SELECT count(*) FROM sqlite_master").fetchone()


def test_memory_creates_the_default_store_encrypted_without_init(home) -> None:
    memory = Memory()
    try:
        assert memory.policy.state == "encrypted"
    finally:
        memory.close()
    vectors = Path(f"{_store(home)}.vectors.db")
    assert vectors.is_file() and _header(vectors) != SQLITE_HEADER
    _assert_owner_only(_key(home))


def test_custom_paths_stay_plaintext_unless_asked(home, tmp_path) -> None:
    plain = Memory(tmp_path / "custom.db")
    try:
        assert plain.policy.state == "plaintext"
    finally:
        plain.close()
    assert _header(tmp_path / "custom.db") == SQLITE_HEADER
    encrypted = Memory(tmp_path / "custom-encrypted.db", encrypted=True)
    try:
        assert encrypted.policy.state == "encrypted"
    finally:
        encrypted.close()
    with pytest.raises(ValueError, match="atmem household migrate"):
        Memory(tmp_path / "custom.db", encrypted=True)


def test_init_leaves_an_existing_plaintext_store_when_not_interactive(home, capsys) -> None:
    _plaintext_store(home)
    capsys.readouterr()

    result = cli._init_encryption(_args())

    output = capsys.readouterr().out
    assert result["action"] == "left_plaintext"
    assert f"atmem household migrate {_store(home)}" in output
    assert HouseholdPolicy.load(_store(home)).state == "plaintext"
    assert _header(_store(home)) == SQLITE_HEADER


def test_init_encrypt_yes_migrates_store_and_history(home, capsys) -> None:
    from atmem.history.store import HistoryStore

    _plaintext_store(home)
    history = HistoryStore.open_default()
    try:
        history.save_session("claude", "session-1", title="Plaintext before encryption")
    finally:
        history.close()
    history_path = home / "history" / "history.db"
    assert _header(history_path) == SQLITE_HEADER
    capsys.readouterr()

    result = cli._init_encryption(_args(encrypt="yes"))

    output = capsys.readouterr().out
    assert result["action"] == "migrated", result
    assert result["history_index_encrypted"] is True
    assert "existing memories were encrypted" in output
    assert str(_key(home)) in output
    assert _header(_store(home)) != SQLITE_HEADER
    assert _header(history_path) != SQLITE_HEADER
    memory = Memory()
    try:
        assert memory.policy.state == "encrypted"
        assert memory.recall("user", "editor Helix")
    finally:
        memory.close()
    reopened = HistoryStore.open_default()
    try:
        assert reopened.status()["hosts"]["claude"]["sessions"] == 1
    finally:
        reopened.close()


@pytest.mark.parametrize(("answer", "expected"), [("", "encrypted"), ("y", "encrypted"), ("n", "plaintext")])
@pytest.mark.parametrize("has_keyring", [False, True])
def test_init_asks_before_encrypting_an_existing_store(home, monkeypatch, capsys, answer, expected, has_keyring) -> None:
    # The optional package changes the interactive prompts on developer machines.
    monkeypatch.setitem(sys.modules, "keyring", object() if has_keyring else None)
    _plaintext_store(home)
    questions: list[str] = []
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setattr("builtins.input", lambda prompt="": questions.append(prompt) or answer)

    cli._init_encryption(_args())

    prompts = ["\nEncrypt your memory store now? It keeps working the same way. [Y/n] "]
    if has_keyring and expected == "encrypted":
        prompts.append("Keep the encryption key in a file in AtMem Home (f) or in the system keyring (k)? [F/k] ")
    assert questions == prompts
    assert HouseholdPolicy.load(_store(home)).state == expected
    if expected == "plaintext":
        assert "atmem household migrate" in capsys.readouterr().out


def test_init_question_treats_end_of_input_as_no(home, monkeypatch) -> None:
    _plaintext_store(home)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)

    def closed(_prompt=""):
        raise EOFError

    monkeypatch.setattr("builtins.input", closed)
    assert cli._init_encryption(_args())["action"] == "declined"
    assert HouseholdPolicy.load(_store(home)).state == "plaintext"


def test_init_encrypt_no_creates_a_plaintext_store_that_stays_plaintext(home, capsys) -> None:
    result = cli._init_encryption(_args(encrypt="no"))

    assert result["action"] == "declined"
    assert "atmem household migrate" in capsys.readouterr().out
    assert _header(_store(home)) == SQLITE_HEADER
    memory = Memory()
    try:
        assert memory.policy.state == "plaintext"
    finally:
        memory.close()


def test_init_stops_a_running_dashboard_before_migrating(home, monkeypatch) -> None:
    from atmem import dashboard_daemon

    _plaintext_store(home)
    actions: list[str] = []
    monkeypatch.setattr(dashboard_daemon, "manage_dashboard_daemon",
                        lambda action, **_kw: actions.append(action) or {"running": action == "status"})

    assert cli._init_encryption(_args(encrypt="yes"))["action"] == "migrated"
    assert actions == ["status", "stop"]


def test_status_line_reports_on_and_off(home) -> None:
    from atmem.service.household import encryption_summary

    assert cli._encryption_line(encryption_summary(_store(home))).startswith("on for the new store")
    _plaintext_store(home)
    off = cli._encryption_line(encryption_summary(_store(home)))
    assert off == f"off — run `atmem household migrate {_store(home)}`"
    cli._init_encryption(_args(encrypt="yes"))
    on = cli._encryption_line(encryption_summary(_store(home)))
    assert on == f"on (SQLCipher, key in {_key(home)})"


def test_household_status_defaults_to_the_default_store(home) -> None:
    cli._init_encryption(_args())
    environment = {**os.environ, "ATMEM_HOME": str(home)}
    environment.pop("NODE_OPTIONS", None)
    result = subprocess.run(
        [sys.executable, "-m", "atmem", "household", "status"],
        cwd=Path(__file__).parents[1], env=environment, text=True, capture_output=True, check=True,
    )
    assert str(_store(home)) in result.stdout
    assert "encrypted" in result.stdout
    assert f"Key file    {_key(home)}" in result.stdout
    assert _key(home).read_text(encoding="utf-8").strip() not in result.stdout


def test_key_follows_the_home_selected_after_import(tmp_path, monkeypatch) -> None:
    from atmem.core import keys

    monkeypatch.setenv("ATMEM_HOME", str(tmp_path / "second-home"))
    assert keys.default_key_path() == tmp_path / "second-home" / "identity" / "keys" / "db.key"


def test_discover_reads_and_labels_an_encrypted_store(home) -> None:
    from atmem.discover import atmem_home
    from atmem.discover.render import atmem_line

    memory = Memory()
    try:
        memory.remember("user", "I live in Brisbane", force=True)
    finally:
        memory.close()
    summary = atmem_home.summary(home.parent, {"ATMEM_HOME": str(home)})
    assert summary["store"]["encrypted"] is True
    assert summary["store"]["records"].get("active") == 1
    assert summary["problems"] == []
    line = atmem_line({"atmem": {**summary, "memory_count": 1, "home": "~/.atmem"}})
    assert "encryption on" in line


def test_mcp_encrypts_new_files_in_the_home_and_leaves_shared_and_existing_ones(home, tmp_path) -> None:
    def serve(path: Path, home: Path = home) -> None:
        done = subprocess.run([sys.executable, "-m", "atmem.cli", "mcp", "--db", str(path)], input="",
                              text=True, capture_output=True, timeout=60, env={**os.environ, "ATMEM_HOME": str(home)})
        assert done.returncode == 0, done.stderr

    new, plain, shared = home / "memories.db", home / "plain.db", tmp_path / "shared.db"
    home.mkdir()
    serve(new)
    assert new.read_bytes()[:16] != SQLITE_HEADER
    memory = Memory(new, auto_vectors=False)
    memory.add("The office is in Leuven", user_id="ann", infer=False)
    memory.close()
    serve(new)
    memory = Memory(new, auto_vectors=False)
    assert "Leuven" in str(memory.get_all(user_id="ann"))
    memory.close()

    Memory(plain, auto_vectors=False).close()
    serve(plain)
    assert plain.read_bytes()[:16] == SQLITE_HEADER

    # Two agents with their own homes, and so their own keys, share one file.
    serve(shared)
    serve(shared, tmp_path / "other-home")
    assert shared.read_bytes()[:16] == SQLITE_HEADER
