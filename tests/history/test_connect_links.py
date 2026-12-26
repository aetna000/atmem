"""Connecting agents whose settings files are links: dotfiles folders and one shared instructions file."""

from __future__ import annotations

import json
import os

import pytest

from atmem.history import connect

RULES = b"# My rules\n\nBe brief.\n"


@pytest.fixture
def linked(hist, tmp_path, monkeypatch):
    """Codex and Copilot instructions both linked to one file, as Omarchy sets them up."""
    copilot = tmp_path / "copilot-home"
    copilot.mkdir()
    monkeypatch.setenv("COPILOT_HOME", str(copilot))
    shared = tmp_path / "agents" / "AGENTS.md"
    shared.parent.mkdir()
    shared.write_bytes(RULES)
    links = {"codex": hist.codex / "AGENTS.md", "copilot": copilot / "copilot-instructions.md"}
    for link in links.values():
        link.unlink(missing_ok=True)
        symlink(link, shared)
    return shared, links


def symlink(link, target):
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable on this platform")


def test_link_is_kept_and_the_real_file_changes(linked):
    shared, links = linked
    entry = next(f for f in connect.preview("codex")["files"] if f["file"] == "agents")
    assert entry["path"] == str(shared.resolve()) and entry["linked_from"] == str(links["codex"])
    assert shared.read_bytes() == RULES
    connect.apply("codex")
    assert links["codex"].is_symlink()
    text = shared.read_text()
    assert text.startswith(RULES.decode()) and connect.SHARED_LINE in text
    assert not any(f["changed"] for f in connect.apply("codex")["files"])
    connect.restore("codex")
    assert links["codex"].is_symlink() and shared.read_bytes() == RULES


@pytest.mark.parametrize("order", [("codex", "copilot"), ("copilot", "codex")])
def test_shared_note_stays_until_the_last_agent_is_restored(linked, order):
    shared, _ = linked
    connect.apply("codex")
    connect.apply("copilot")
    assert shared.read_text().count(connect.AGENTS_START) == 1
    files = connect.restore(order[0])["files"]
    assert any("still uses it" in f.get("reason", "") for f in files)
    assert connect.AGENTS_START in shared.read_text()
    connect.restore(order[1])
    assert shared.read_bytes() == RULES


@pytest.mark.parametrize("order", [("codex", "copilot"), ("copilot", "codex")])
def test_edits_between_connecting_two_agents_survive(linked, order):
    shared, _ = linked
    connect.apply("codex")
    shared.write_text(shared.read_text() + "\nMy later rule.\n")
    connect.apply("copilot")
    for host in order:
        connect.restore(host)
    text = shared.read_text()
    assert "Be brief." in text and "My later rule." in text and connect.AGENTS_START not in text


def test_one_agent_linked_to_the_other_agents_own_file(linked):
    shared, links = linked
    links["codex"].unlink()
    links["codex"].write_bytes(RULES)
    links["copilot"].unlink()
    symlink(links["copilot"], links["codex"])
    connect.apply("codex")
    connect.apply("copilot")  # rewrites the note with the line for agents without AtMem
    assert connect.SHARED_LINE in links["codex"].read_text()
    assert not any(f["changed"] for f in connect.apply("codex")["files"])
    connect.restore("codex")
    connect.restore("copilot")
    assert links["codex"].read_bytes() == RULES and links["copilot"].is_symlink()


def test_linked_json_settings(hist, tmp_path, monkeypatch):
    monkeypatch.setattr(connect.shutil, "which", lambda name: None)
    real = tmp_path / "dotfiles-settings.json"
    real.write_text('{"theme": "dark"}')
    link = hist.claude / "settings.json"
    link.unlink(missing_ok=True)
    symlink(link, real)
    connect.apply("claude")
    assert link.is_symlink() and "SessionStart" in json.loads(real.read_text())["hooks"]
    connect.restore("claude")
    assert link.is_symlink() and real.read_text() == '{"theme": "dark"}'


def test_broken_link_leaves_every_file_alone(linked, hist):
    shared, links = linked
    before = (hist.codex / "config.toml").read_bytes() if (hist.codex / "config.toml").exists() else None
    shared.unlink()
    with pytest.raises(ValueError, match="broken link; nothing was changed"):
        connect.apply("codex")
    config = hist.codex / "config.toml"
    assert (config.read_bytes() if config.exists() else None) == before
    assert links["codex"].is_symlink() and not shared.exists()


@pytest.mark.skipif(os.name == "nt" or getattr(os, "getuid", lambda: 0)() == 0, reason="needs POSIX permissions")
def test_unwritable_real_file_prints_the_lines_to_add(linked, hist):
    shared, _ = linked
    shared.parent.chmod(0o500)
    try:
        with pytest.raises(ValueError, match="cannot change; nothing was changed") as error:
            connect.apply("codex")
    finally:
        shared.parent.chmod(0o700)
    assert "Call search_history" in str(error.value) and "Be brief" not in str(error.value)
    config = hist.codex / "config.toml"
    assert not config.exists() or "atmem" not in config.read_text()


def test_file_moved_behind_a_link_after_connecting(linked, hist):
    """AtMem created AGENTS.md; a tool then moved it and linked it back. Undo must not delete the real file."""
    shared, links = linked
    links["codex"].unlink()
    connect.apply("codex")
    links["codex"].replace(shared)
    symlink(links["codex"], shared)
    connect.restore("codex")
    assert links["codex"].is_symlink() and shared.exists()
    assert connect.AGENTS_START not in shared.read_text()


def test_a_failed_write_undoes_the_files_already_changed(linked, hist, monkeypatch):
    shared, _ = linked
    config = hist.codex / "config.toml"
    config.write_bytes(b'model = "x"\n')
    real_apply = connect.HostConfigTransaction.apply

    def fail_on_instructions(self):
        if self.before.path.name == "AGENTS.md":
            raise OSError("disk full")
        return real_apply(self)

    monkeypatch.setattr(connect.HostConfigTransaction, "apply", fail_on_instructions)
    with pytest.raises(OSError, match="disk full"):
        connect.apply("codex")
    assert config.read_bytes() == b'model = "x"\n' and shared.read_bytes() == RULES
    assert not connect._snapshot_file("codex", "config").exists()
