from __future__ import annotations

import json
import sys

import pytest

from atbot.config import AtBotConfig, ProviderConfig
from atbot.providers.command import CommandProvider
from atbot.providers.local import DeterministicLocalProvider
from atbot.providers.router import ModelRouter


def provider(code, **kwargs):
    return CommandProvider(name="fixture", model="user-model", command=[sys.executable, "-c", code],
                           egress_class="local", **kwargs)


def test_real_process_receives_data_on_stdin_and_returns_proposal():
    result = provider("import json,sys; r=json.load(sys.stdin); print(json.dumps({'answer':r['prompt']}))").complete(
        system="Only propose", prompt="literal $(touch /tmp/must-not-execute)", schema={"type": "object"})
    assert result.structured == {"answer": "literal $(touch /tmp/must-not-execute)"}
    assert result.egress_class == "local"


def test_invalid_output_and_timeout_do_not_become_success():
    with pytest.raises(ValueError):
        provider("print('[]')").complete(system="", prompt="")
    with pytest.raises(TimeoutError):
        provider("import time;time.sleep(5)", timeout_seconds=.1).complete(system="", prompt="")
    with pytest.raises(RuntimeError, match="inspect the configured CLI locally"):
        provider("import sys;print('secret',file=sys.stderr);sys.exit(2)").complete(system="", prompt="")


def test_command_uses_existing_remote_policy_and_config_roundtrip():
    config = AtBotConfig(providers=[ProviderConfig(name="user-cli", kind="command", model="user-model",
        command=[sys.executable, "-c", "print('{}')"], egress_class="remote")])
    restored = AtBotConfig.from_dict(config.to_dict())
    assert restored.providers[0].command == config.providers[0].command
    assert isinstance(ModelRouter(restored).select(remote=True), DeterministicLocalProvider)
    restored.remote_egress_allowed = True
    assert isinstance(ModelRouter(restored).select(remote=True), CommandProvider)
    assert isinstance(ModelRouter(restored).select(remote=True, sensitivity="restricted"), DeterministicLocalProvider)


def test_shell_string_is_rejected():
    with pytest.raises(ValueError):
        CommandProvider(name="invalid", model="model", command="echo {}", egress_class="local")
