from __future__ import annotations

from argparse import Namespace
import json
import socket
import subprocess
from types import SimpleNamespace

import pytest

from atmem import cli
from atmem import atflows_service


def test_companion_navigation_url_only_accepts_numeric_loopback() -> None:
    valid = atflows_service.validated_dashboard_url
    assert valid("http://127.0.0.1:1337/") == "http://127.0.0.1:1337/"
    assert valid("http://127.0.0.1:55123") == "http://127.0.0.1:55123/"
    for unsafe in (None, "https://127.0.0.1:1337/", "http://localhost:1337/", "http://example.com:1337/", "http://127.0.0.1:99999/", "http://user@127.0.0.1:1337/", "http://127.0.0.1:1337/other", "http://127.0.0.1:1337/?redirect=https://example.com"):
        assert valid(unsafe) is None


def test_init_repairs_old_dashboard_and_starts_shared_flows(monkeypatch, capsys) -> None:
    from atmem import dashboard_daemon
    from atmem.control import atbot_service

    monkeypatch.setattr(atbot_service, "AtBotServiceManager", lambda: SimpleNamespace(ensure_running=lambda: {"running": False, "fallback_selected": True}))
    monkeypatch.setattr(cli, "_init_encryption", lambda _args: {"action": "already_encrypted"})

    bootstrap = {"created": False, "username": "administrator", "password": None}
    monkeypatch.setattr(
        cli, "_identity_manager",
        lambda _state: SimpleNamespace(identity_service=lambda: SimpleNamespace(bootstrap=lambda: bootstrap)),
    )
    actions: list[str] = []

    def daemon(action: str, **_kwargs):
        actions.append(action)
        if action == "status":
            return {"running": True, "restart_required": True, "port": 8768, "url": "http://127.0.0.1:8768/"}
        return {"running": True, "restart_required": False, "port": 8768, "url": "http://127.0.0.1:8768/", "atmem_version": "2.3.5"}

    monkeypatch.setattr(dashboard_daemon, "manage_dashboard_daemon", daemon)
    passed_urls: list[str] = []
    monkeypatch.setattr(atflows_service, "ensure_started", lambda url: (
        passed_urls.append(url) or {"running": True, "dashboard_url": "http://127.0.0.1:1337/", "proxy_url": "http://127.0.0.1:8080/"}
    ))
    cli._run_identity_init(Namespace(state=None, json=True, no_open=True, port=8766, flavour="code", with_atflows=True))
    report = json.loads(capsys.readouterr().out)
    assert actions == ["status", "restart"]
    assert passed_urls == ["http://127.0.0.1:8768/"]
    assert report["dashboard"]["atmem_version"] == "2.3.5"
    assert report["atflows"]["dashboard_url"] == "http://127.0.0.1:1337/"
    assert report["code"]["enabled"] is False
    assert report["code"]["next_action"].startswith("atmem code setup")


def test_init_refuses_port_drift_and_does_not_start_companion(monkeypatch, capsys) -> None:
    from atmem import dashboard_daemon
    from atmem.control import atbot_service

    monkeypatch.setattr(atbot_service, "AtBotServiceManager", lambda: SimpleNamespace(ensure_running=lambda: {"running": False, "fallback_selected": True}))
    monkeypatch.setattr(cli, "_init_encryption", lambda _args: {"action": "already_encrypted"})

    monkeypatch.setattr(
        cli, "_identity_manager",
        lambda _state: SimpleNamespace(identity_service=lambda: SimpleNamespace(bootstrap=lambda: {"created": False})),
    )
    monkeypatch.setattr(
        cli,
        "_available_loopback_port",
        lambda _port: (_ for _ in ()).throw(
            ValueError("AtMem dashboard port 8768 is occupied; AtMem will not choose a random replacement port.")
        ),
    )
    monkeypatch.setattr(dashboard_daemon, "manage_dashboard_daemon", lambda action, **kwargs: (
        {"running": False} if action == "status" else
        {"running": True, "port": kwargs["port"], "url": "http://127.0.0.1:49152/"}
    ))
    started: list[str] = []
    monkeypatch.setattr(atflows_service, "ensure_started", lambda url: started.append(url))
    cli._run_identity_init(Namespace(state=None, json=False, no_open=True, port=8768, with_atflows=True))
    output = capsys.readouterr().out
    assert "AtMem dashboard port 8768 is occupied" in output
    assert "AtFlows was not started because AtMem sign-in is unavailable" in output
    assert started == []


def test_dashboard_port_selection_fails_closed_when_occupied() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        occupied_port = listener.getsockname()[1]
        with pytest.raises(ValueError, match="will not choose a random replacement port"):
            cli._available_loopback_port(occupied_port)


def test_fresh_init_excludes_atflows_unless_explicitly_requested(monkeypatch, capsys) -> None:
    from atmem import dashboard_daemon
    from atmem.control import atbot_service

    monkeypatch.setattr(atbot_service, "AtBotServiceManager", lambda: SimpleNamespace(ensure_running=lambda: {"running": False, "fallback_selected": True}))
    monkeypatch.setattr(cli, "_init_encryption", lambda _args: {"action": "already_encrypted"})
    bootstrap = {"created": True, "username": "administrator", "password": "temporary-test-secret"}
    monkeypatch.setattr(cli, "_identity_manager", lambda _state: SimpleNamespace(identity_service=lambda: SimpleNamespace(bootstrap=lambda: bootstrap)))
    monkeypatch.setattr(cli, "_available_loopback_port", lambda preferred: preferred)
    actions: list[str] = []
    def daemon(action: str, **kwargs):
        actions.append(action)
        return {"running": False} if action == "status" else {"running": True, "port": kwargs["port"], "url": "http://127.0.0.1:8766/"}
    monkeypatch.setattr(dashboard_daemon, "manage_dashboard_daemon", daemon)
    monkeypatch.setattr(atflows_service, "ensure_started", lambda url: pytest.fail("Default onboarding must not start AtFlows"))
    cli._run_identity_init(Namespace(state=None, json=True, no_open=True, port=8766))
    report = json.loads(capsys.readouterr().out)
    assert actions == ["status", "start"]
    assert report["atflows"] == {"running": False, "requested": False}
    assert report["errors"] == []


def test_atflows_status_does_not_assume_external_auth_mode(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("ATMEM_HOME", str(tmp_path))
    monkeypatch.setattr(atflows_service, "_running", lambda: [{
        "instance_id": "outside", "dashboard_port": 1337, "proxy_port": 8080,
        "dashboard_online": True, "proxy_online": True,
    }])
    monkeypatch.setattr(atflows_service, "version", lambda _name: "0.1.1")
    report = atflows_service.status()
    assert report["running"] is True
    assert report["auth_mode"] == "unknown"
    assert report["managed_by_atmem"] is False
    assert "independently started" in report["warning"]


def test_multiple_independent_atflows_servers_do_not_get_an_arbitrary_link(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("ATMEM_HOME", str(tmp_path))
    monkeypatch.setattr(atflows_service, "_running", lambda: [
        {"instance_id": "one", "dashboard_port": 1337, "proxy_port": 8080, "dashboard_online": True, "proxy_online": True},
        {"instance_id": "two", "dashboard_port": 1447, "proxy_port": 8180, "dashboard_online": True, "proxy_online": True},
    ])
    monkeypatch.setattr(atflows_service, "version", lambda _name: "0.1.1")
    report = atflows_service.status()
    assert report["dashboard_url"] is None
    assert report["running"] is True
    assert "cannot choose one safely" in report["warning"]


def test_status_flags_old_openclaw_bridge_without_claiming_live_verification(monkeypatch) -> None:
    monkeypatch.setattr(cli.shutil, "which", lambda name: "/usr/bin/openclaw" if name == "openclaw" else None)
    def run(command, **_kwargs):
        if command[-1] == "--version":
            return subprocess.CompletedProcess(command, 0, "OpenClaw 2026.9.1\n", "")
        return subprocess.CompletedProcess(command, 0, json.dumps({"plugins": [{
            "id": "memory-atmem", "version": "2.3.2", "enabled": True,
        }]}), "")
    monkeypatch.setattr(cli.subprocess, "run", run)
    report = cli._openclaw_install_status()
    assert report["bridge_version"] == "2.3.2"
    assert report["bridge_compatible"] is False
    assert report["verified"] is False
    assert "atmem openclaw upgrade" in report["next_action"]
