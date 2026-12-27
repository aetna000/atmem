"""Connecting without copying a key: one-time codes, agent names, and settings an older AtMem wrote."""
import json
from pathlib import Path

import pytest

from atmem.governance import setup_code
from atmem.governance.host_files import merge_servers, merge_toml, remember_host, remembered_host
from atmem.installs import module_arguments

CODE = "abcdefghijklmnopqrstuvwxyz"


class Service:
    """atmem.ai's answer to a claim: the first key wins."""

    def __init__(self):
        self.owner, self.calls, self.fail = None, [], None

    def client(self, api_base, token):
        service = self

        class Client:
            def request(self, path, *, method="GET", body=None):
                service.calls.append((path, method, body, token))
                if service.fail:
                    raise service.fail
                if service.owner not in (None, token):
                    raise problem("setup_code_used", 409)
                service.owner = token
                return {"keyId": token[4:36]}

        return Client()


def problem(code, status):
    error = RuntimeError("governance configuration conflict")
    error.code, error.status = code, status
    return error


@pytest.fixture
def service(monkeypatch):
    service = Service()
    monkeypatch.setattr(setup_code, "GovernanceClient", service.client)
    return service


def test_a_code_gives_this_computer_its_own_key_and_can_be_repeated(service, tmp_path):
    token = setup_code.redeem(CODE, api_base="https://x", base=tmp_path)
    assert setup_code.re.fullmatch(r"atm_[a-f0-9]{32}\.[A-Za-z0-9_-]{43}", token)
    assert service.calls[0][:3] == ("/v1/setup-codes/claim", "POST", {"code": CODE})
    assert setup_code.redeem(" " + CODE.upper() + "\n", api_base="https://x", base=tmp_path) == token
    setup_code.finish(CODE, tmp_path)
    assert not list((tmp_path / "config" / "setup-codes").iterdir())


def test_the_key_survives_a_lost_answer_but_not_a_used_code(service, tmp_path):
    service.fail = OSError("connection reset")
    with pytest.raises(OSError):
        setup_code.redeem(CODE, api_base="https://x", base=tmp_path)
    sent, service.fail = service.calls[0][3], None
    assert setup_code.redeem(CODE, api_base="https://x", base=tmp_path) == sent

    with pytest.raises(PermissionError, match="already used on another computer.*Connect an agent") as refused:
        setup_code.redeem(CODE, api_base="https://x", base=tmp_path / "other")
    assert refused.value.code == "setup_code_used"
    assert not list((tmp_path / "other" / "config" / "setup-codes").iterdir())


@pytest.mark.parametrize("code", ["", "short", CODE + "a", "abcdefghijklmnopqrstuvwxy1", "../../../etc/passwd-aaaaaa"])
def test_an_incomplete_code_never_leaves_the_computer(service, tmp_path, code):
    with pytest.raises(ValueError, match="complete setup code"):
        setup_code.redeem(code, api_base="https://x", base=tmp_path)
    assert not service.calls


def entry(home, *arguments):
    return {"command": "python", "args": list(arguments), "env": {"ATMEM_HOME": str(home)}}


def home(workspace, agent):
    return Path("/u/.atmem/agents") / (workspace * 32) / ("agent-" + agent * 24)


@pytest.mark.parametrize("workspace", ["a", "b"])
@pytest.mark.parametrize("kind", [("mcp", "--db", "x"), ("workspace", "mcp", "--credential-file", "x")])
def test_setup_replaces_what_an_older_version_wrote_even_under_a_new_name(workspace, kind):
    old = entry(home("a", "1"), "-m", "atmem.cli", *kind)
    new = entry(home(workspace, "2"), *module_arguments("atmem.cli", *kind))
    servers = {"mine": {"command": "keep"}, "atmem": old}
    names, replaced = merge_servers(servers, {"atmem": new}, label="Work", add=False, fallback=lambda name, value: name + "-second")
    assert servers == {"mine": {"command": "keep"}, "atmem": new} and names == ["atmem"]
    assert replaced == ([] if workspace == "a" else ["a" * 32])

    text, _, _ = merge_toml(None, {"atmem": old}, label=None, add=False)
    text, names, _ = merge_toml(text, {"atmem": new}, label=None, add=False)
    assert names == ["atmem"] and text.count(b"[mcp_servers.") == 1


def test_a_named_agent_remembers_its_app(tmp_path):
    remember_host(tmp_path, "claude")
    assert remembered_host(tmp_path, "work-laptop") == "claude"
    assert remembered_host(tmp_path / "older", "codex") == "codex" and remembered_host(None, "codex") == "codex"
    (tmp_path / "config" / "host.json").write_text(json.dumps(["damaged"]))
    assert remembered_host(tmp_path, "agy") == "agy"
