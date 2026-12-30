from __future__ import annotations

import os
import json
from pathlib import Path
import stat
import subprocess
try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib

import pytest

from atmem.private_paths import private_path
from atmem.control.atbot_service import (
    ATBOT_DISTRIBUTION,
    AtBotServiceManager,
    PINNED_ATBOT_VERSION,
    provider_profiles,
)


def test_pinned_version_matches_the_monorepo_package() -> None:
    value = tomllib.loads(Path("packages/atbot/pyproject.toml").read_text(encoding="utf-8"))
    assert ATBOT_DISTRIBUTION == value["project"]["name"]
    assert PINNED_ATBOT_VERSION == value["project"]["version"]


def test_atbot_is_an_optional_pinned_extra() -> None:
    value = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))
    pinned = f"{ATBOT_DISTRIBUTION}=={PINNED_ATBOT_VERSION}"
    assert pinned in value["project"]["optional-dependencies"]["atbot"]
    assert pinned not in value["project"]["dependencies"]


def test_private_installer_resolves_only_the_owned_distribution(
    tmp_path: Path, monkeypatch
) -> None:
    manager = AtBotServiceManager(tmp_path / "atbot")
    commands: list[list[str]] = []

    def run(command, **kwargs):
        commands.append([str(value) for value in command])

    monkeypatch.setattr("atmem.control.atbot_service.subprocess.run", run)
    result = manager.install()

    assert commands[1][-1] == f"atmem-atbot=={PINNED_ATBOT_VERSION}"
    assert all(command[-1] != f"atbot=={PINNED_ATBOT_VERSION}" for command in commands)
    assert result["package"] == f"atmem-atbot=={PINNED_ATBOT_VERSION}"


def test_profiles_cover_local_frontier_and_custom_providers_without_secrets() -> None:
    profiles = provider_profiles()
    assert {
        "local-ollama",
        "local-openai",
        "openrouter",
        "openai",
        "deepseek",
        "xai",
        "anthropic",
        "huggingface",
        "custom-api",
    } <= set(profiles)
    assert profiles["anthropic"]["kind"] == "anthropic"
    assert profiles["huggingface"]["endpoint"] == "https://router.huggingface.co/v1"
    assert all("api_key" not in row for row in profiles.values())


def test_configure_is_private_local_first_and_has_no_authority_fields(tmp_path: Path) -> None:
    manager = AtBotServiceManager(tmp_path / "atbot")
    result = manager.configure()
    value = json.loads(Path(result["config_path"]).read_text(encoding="utf-8"))

    from atmem.private_paths import private_path
    assert private_path(Path(result['config_path']))
    assert value["remote_egress_allowed"] is False
    assert value["providers"][0]["endpoint"] == "http://127.0.0.1:11434"
    assert not ({"memory_path", "subject_id", "workspace_id", "agent_id"} & set(value))


def test_configure_requires_explicit_remote_egress(tmp_path: Path) -> None:
    manager = AtBotServiceManager(tmp_path / "atbot")
    with pytest.raises(ValueError, match="remote-egress-allowed"):
        manager.configure(endpoint="https://models.example.test/v1")


def test_hosted_profile_stores_only_the_key_variable_name(tmp_path: Path) -> None:
    manager = AtBotServiceManager(tmp_path / "atbot")
    result = manager.configure(profile="openrouter", model="anthropic/claude-sonnet-4.5")
    provider = result["config"]["providers"][0]
    assert result["config"]["remote_egress_allowed"] is True
    assert provider["api_key_env"] == "OPENROUTER_API_KEY"
    assert provider["endpoint"] == "https://openrouter.ai/api/v1"
    assert "OPENROUTER_API_KEY" in result["setup_actions"][0]
    assert "sk-" not in json.dumps(result)


def test_skip_preference_prevents_repeated_first_run_prompt(tmp_path: Path) -> None:
    manager = AtBotServiceManager(tmp_path / "atbot")
    assert manager.skip_setup()["skipped"] is True
    assert manager.preference_path.is_file()
    manager.configure(force=True)
    assert not manager.preference_path.exists()


def test_missing_service_reports_exact_setup_actions(tmp_path: Path, monkeypatch) -> None:
    manager = AtBotServiceManager(tmp_path / "atbot")
    monkeypatch.setattr(manager, "_executable", lambda: None)
    monkeypatch.setattr(
        "atmem.control.atbot_companion.AtBotCompanionClient.health",
        lambda self: {"available": False, "reason": "not running"},
    )

    status = manager.status()
    assert status["running"] is False
    assert status["compatible"] is False
    assert status["setup_actions"] == [
        "Safe fallback is selected. Run `atmem atbot setup` whenever you want model-assisted intelligence.",
    ]
    assert manager.doctor()["degraded_safe"] is True


def test_status_never_exposes_csrf_and_fallback_disables_available_state(
    tmp_path: Path, monkeypatch
) -> None:
    manager = AtBotServiceManager(tmp_path / "atbot")
    manager.skip_setup()
    monkeypatch.setattr(manager, "_executable", lambda: None)
    monkeypatch.setattr(
        "atmem.control.atbot_companion.AtBotCompanionClient.health",
        lambda self: {
            "available": True,
            "csrf_token": "private-companion-secret",
            "canonical_storage": False,
        },
    )

    status = manager.status()
    assert status["running"] is True
    assert status["available"] is False
    assert status["fallback_selected"] is True
    assert "csrf_token" not in status["health"]
    assert "private-companion-secret" not in json.dumps(status)


def test_user_cli_profile_configures_private_argv_and_explicit_egress(tmp_path):
    manager = AtBotServiceManager(tmp_path / "atbot")
    result = manager.configure(profile="user-cli", command=["trusted-wrapper"], command_egress="local")
    assert result["config"]["providers"][0]["command"] == ["trusted-wrapper"]
    assert result["config"]["providers"][0]["egress_class"] == "local"
    assert result["config"]["remote_egress_allowed"] is False
    # POSIX mode bits, or the owner-only protected DACL on Windows.
    assert not manager.config_path.stat().st_mode & 0o077 if os.name != 'nt' else private_path(manager.config_path)
    with pytest.raises(ValueError, match="argv"):
        manager.configure(profile="user-cli", command="echo {}", force=True)
    assert json.loads(manager.config_path.read_text())["providers"][0]["command"] == ["trusted-wrapper"]


def test_status_probes_fail_closed_on_timeout(monkeypatch, tmp_path):
    def timeout(command, **kwargs):
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    manager = AtBotServiceManager(tmp_path)
    monkeypatch.setattr(manager, "_pid_alive", lambda pid: True)
    monkeypatch.setattr(subprocess, "run", timeout)
    executable = tmp_path / "atbot"
    monkeypatch.setenv("ATMEM_HOME", str(tmp_path))
    monkeypatch.setattr(manager, "_executable", lambda: executable)
    monkeypatch.setattr(manager, "_state", lambda: {"pid": 123, "executable": str(executable)})
    monkeypatch.setattr(manager, "fallback_selected", lambda: False)
    monkeypatch.setattr("atmem.control.atbot_companion.AtBotCompanionClient.health", lambda self: {})
    status = manager.status()
    assert not status["compatible"]
    assert not status["managed_process"]
    assert "timed out" in status["setup_actions"][0]
    assert "--force" not in str(status["setup_actions"])
