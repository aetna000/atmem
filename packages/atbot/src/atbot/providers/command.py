"""Owner-configured CLI transport for bounded AtBot proposals."""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import tempfile
import time
from typing import Any

from atbot.domain import ProviderResult


class CommandProvider:
    """Run a trusted local wrapper using JSON stdin/stdout, never shell interpolation.

    The wrapper owns its model/CLI login and egress. This transport is not a sandbox
    for untrusted executables, and its output remains a proposal for AtMem validation.
    """

    def __init__(self, *, name: str, model: str, command: list[str],
                 egress_class: str, timeout_seconds: float = 60):
        if not isinstance(command, list) or not command or len(command) > 64:
            raise ValueError("command must be a nonempty argv array with at most 64 entries")
        if any(not isinstance(arg, str) or not arg or len(arg) > 4096 or "\0" in arg for arg in command):
            raise ValueError("command argv contains an invalid entry")
        if egress_class not in {"local", "remote"}:
            raise ValueError("command egress must be local or remote")
        if isinstance(timeout_seconds, bool) or not 0 < timeout_seconds <= 300:
            raise ValueError("command timeout must be within 300 seconds")
        self.name, self.model = name, model
        self.command = list(command)
        self.egress_class = egress_class
        self.timeout = timeout_seconds

    def available(self) -> bool:
        return shutil.which(self.command[0]) is not None

    def complete(self, *, system: str, prompt: str,
                 schema: dict[str, Any] | None = None) -> ProviderResult:
        payload = json.dumps({"format": "atbot-command-request-v1", "system": system,
                              "prompt": prompt, "schema": schema, "model": self.model}).encode("utf-8")
        if len(payload) > 262144:
            raise ValueError("command request exceeds 256 KiB")
        with tempfile.TemporaryDirectory(prefix="atbot-command-") as cwd:
            with tempfile.TemporaryFile() as source, tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
                source.write(payload)
                source.seek(0)
                process = subprocess.Popen(self.command, stdin=source, stdout=output, stderr=errors,
                                           cwd=cwd, start_new_session=os.name == "posix")
                deadline = time.monotonic() + self.timeout
                try:
                    while process.poll() is None:
                        if time.monotonic() >= deadline:
                            raise TimeoutError("AtBot command timed out")
                        if max(os.fstat(output.fileno()).st_size, os.fstat(errors.fileno()).st_size) > 1048576:
                            raise ValueError("AtBot command output exceeds 1 MiB")
                        time.sleep(0.02)
                    if max(os.fstat(output.fileno()).st_size, os.fstat(errors.fileno()).st_size) > 1048576:
                        raise ValueError("AtBot command output exceeds 1 MiB")
                    if process.returncode:
                        raise RuntimeError("AtBot command failed; inspect the configured CLI locally")
                    output.seek(0)
                    raw = output.read(1048577)
                    if len(raw) > 1048576:
                        raise ValueError("AtBot command output exceeds 1 MiB")
                    text = raw.decode("utf-8")
                    value = json.loads(text)
                    if not isinstance(value, dict):
                        raise ValueError("AtBot command must return one JSON object")
                finally:
                    if os.name == "posix":
                        # Wrappers must not leave descendants running after a bounded call.
                        try:
                            os.killpg(process.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                    elif process.poll() is None:
                        process.kill()
                    process.wait()
        return ProviderResult(text=text, structured=value, provider=self.name,
                              model=self.model, egress_class=self.egress_class)
