"""One computer keeps the memory, agents on other computers of the same network use it.

``atmem serve`` runs on the computer that holds the memory. ``atmem serve invite NAME`` prints a one-time
code, and ``atmem join CODE`` on another computer trades it for that agent's own key and adds AtMem to the
agent's settings. Traffic is TLS, and each agent only talks to the certificate its invite named, so no
certificate authority is needed. Memory text goes between these computers only, never to atmem.ai.
"""
from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import socket
import ssl
import sys
import threading
import time
from typing import Any

from atmem.installs import module_arguments
from atmem.local_api import workspace_of, write_private
from atmem.locking import ProcessFileLock
from atmem.mcp.server import MCPServer
from atmem.show import databases, main_home

PORT = 8770
MAX_REQUEST = 262_144
MAX_RESPONSE = 8_388_608
INVITE_SECONDS = 3600
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
# What an agent on another computer may call. Never the host's past chats, files or atmem.ai administration.
NETWORK_TOOLS = frozenset({
    "add_memory", "search_memory", "list_memories", "update_memory", "forget_memory", "delete_memory", "get_profile",
    "memory_remember", "memory_recall", "memory_list", "memory_get_record", "memory_forget", "memory_capabilities",
})


class Unreachable(RuntimeError):
    pass


def _digest(value: str) -> str:
    return sha256(value.encode()).hexdigest()


# ------------------------------------------------------------------------------------------------ the host

class Agents:
    """The agents allowed in. Only hashes of their keys are kept."""

    def __init__(self, folder: Path) -> None:
        self.path = folder / "agents.json"

    def read(self) -> dict[str, dict]:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))["agents"]
        except FileNotFoundError:
            return {}

    def _change(self, change) -> Any:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with ProcessFileLock(self.path.with_suffix(".lock"), blocking=True):
            agents = self.read()
            result = change(agents)
            write_private(self.path, json.dumps({"format": "atmem-network-agents-v1", "agents": agents}, indent=2).encode())
        return result

    def invite(self, name: str) -> str:
        if not NAME.fullmatch(name):
            raise ValueError("an agent name uses letters, digits, dot, dash and underscore, such as claude-laptop")
        code = secrets.token_urlsafe(24)

        def change(agents):
            if agents.get(name, {}).get("key"):
                raise ValueError(f"{name} already joined; choose another name, or first run: atmem serve revoke {name}")
            agents[name] = {"invite": _digest(code), "expires": time.time() + INVITE_SECONDS}

        self._change(change)
        return code

    def accept(self, code: str) -> tuple[str, str] | None:
        """Trade an unused invite for the agent's own key."""
        wanted, key = _digest(code), "atn_" + secrets.token_urlsafe(32)

        def change(agents):
            for name, entry in agents.items():
                if entry.get("invite") and secrets.compare_digest(entry["invite"], wanted) and entry["expires"] > time.time():
                    agents[name] = {"key": _digest(key), "joined": datetime.now(timezone.utc).isoformat(timespec="seconds")}
                    return name, key
            return None

        return self._change(change)

    def name_of(self, key: str) -> str | None:
        wanted = _digest(key)
        return next((name for name, entry in self.read().items()
                     if entry.get("key") and secrets.compare_digest(entry["key"], wanted)), None)

    def revoke(self, name: str) -> None:
        def change(agents):
            removed = agents.pop(name, None)
            if removed is None:
                raise ValueError(f"no agent named {name}")
            if re.fullmatch(r"[0-9a-f]{64}", removed.get("key", "")):
                folder = self.path.parent / "broker" / removed["key"]
                if folder.is_dir():
                    for binding in folder.iterdir():
                        binding.unlink(missing_ok=True)

        self._change(change)


def network_folder() -> Path:
    return main_home() / "config" / "network"


def certificate(folder: Path) -> tuple[Path, Path, str]:
    """This computer's own certificate, made once. Returns its files and fingerprint."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    cert_path, key_path = folder / "certificate.pem", folder / "certificate.key"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    with ProcessFileLock(folder / "certificate.lock", blocking=True):
        if not (cert_path.exists() and key_path.exists()):
            key = ec.generate_private_key(ec.SECP256R1())
            name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "AtMem")])
            now = datetime.now(timezone.utc)
            made = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                    .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1))
                    .not_valid_after(now + timedelta(days=3650)).sign(key, hashes.SHA256()))
            write_private(key_path, key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                       serialization.NoEncryption()))
            write_private(cert_path, made.public_bytes(serialization.Encoding.PEM))
    loaded = x509.load_pem_x509_certificate(cert_path.read_bytes())
    return cert_path, key_path, loaded.fingerprint(hashes.SHA256()).hex()


def choose_database(workspace: str | None) -> tuple[Path, str]:
    found = {workspace_of(path): path for path in reversed(databases())}
    if workspace is None and len(found) == 1:
        workspace = next(iter(found))
    if workspace is None:
        raise ValueError("choose what to share with --workspace: " + ", ".join(found) if found else
                         "there is no memory on this computer yet; run atmem setup first")
    if workspace not in found:
        raise ValueError(f"workspace {workspace} is not on this computer; it has: " + (", ".join(found) or "none"))
    return found[workspace], workspace


class _AgentServer(MCPServer):
    """The memory as one named agent on another computer sees it: one scope, memory tools only."""

    def __init__(self, memory: Any, *, scope: str, agent: str) -> None:
        super().__init__(memory, default_subject=scope, tool_set="core")
        self.governance_guard = None
        self.agent = self.recorder.agent = agent
        self._link_reported = True

    def _tool_enabled(self, name: str) -> bool:
        return name in NETWORK_TOOLS and name != "delete_memory"

    def _subject(self, arguments: dict[str, Any]) -> str:
        return self.default_subject

    def _actor(self, fallback: str) -> str:
        return "agent:" + self.agent

    def call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if name not in NETWORK_TOOLS:
            return {"content": [{"type": "text", "text": f"error: {name} is not available over the network"}], "isError": True}
        arguments = {key: value for key, value in arguments.items() if key not in {"subject_id", "user_id"}}
        reply = self._call_tool(1, name, arguments)
        return reply.get("result") or {"content": [{"type": "text", "text": "error: " + reply["error"]["message"]}], "isError": True}


def _local_peer(address: str) -> bool:
    peer = ipaddress.ip_address(address.split("%")[0])
    peer = getattr(peer, "ipv4_mapped", None) or peer
    return peer.is_private or peer.is_loopback or peer.is_link_local or (
        peer.version == 4 and peer in ipaddress.ip_network("100.64.0.0/10"))  # Tailscale and similar private networks.


class _Handler(BaseHTTPRequestHandler):
    server: "NetworkServer"
    server_version = "AtMem"
    sys_version = ""

    def log_message(self, *_args: object) -> None:
        """Requests hold memory text and are never logged."""

    def _reply(self, status: int, value: dict) -> None:
        data = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self) -> None:  # noqa: N802
        self.close_connection = True
        try:
            if self.headers.get("Origin"):
                return self._reply(403, {"error": "agents only"})
            scheme, _, key = (self.headers.get("Authorization") or "").partition(" ")
            if scheme != "Bearer" or not 16 <= len(key) <= 128:
                return self._reply(401, {"error": "a key is required"})
            if self.path == "/v1/join":
                joined = self.server.agents.accept(key)
                if joined is None:
                    return self._reply(401, {"error": "this invite was used, revoked or is older than one hour"})
                print(f"{joined[0]} joined from {self.client_address[0]}", flush=True)
                return self._reply(200, {"name": joined[0], "key": joined[1], "workspace": self.server.workspace,
                                         "scope": self.server.scope, "broker": bool(self.server.broker)})
            name = self.server.agents.name_of(key)
            if name is None:
                return self._reply(401, {"error": "this agent's key was revoked"})
            length = int(self.headers.get("Content-Length") or 0)
            if self.headers.get("Transfer-Encoding") or not 0 < length <= MAX_REQUEST:
                return self._reply(413, {"error": "request too large"})
            body = json.loads(self.rfile.read(length))
            if self.path != "/v1/call" or not isinstance(body, dict) or not isinstance(body.get("name"), str) \
                    or not isinstance(body.get("arguments"), dict):
                return self._reply(400, {"error": "invalid request"})
            if body["name"].startswith("broker_"):
                result = self.server.broker_call(name, key, body["name"], body["arguments"])
            else:
                result = self.server.call(name, body["name"], body["arguments"])
                # A queued search can outlive the agent's authorization.
                if self.server.agents.name_of(key) != name:
                    return self._reply(200, {"isError": True, "content": [
                        {"type": "text", "text": "this agent's key was revoked"}
                    ]})
            self._reply(200, result)
        except (ValueError, TypeError):
            self._reply(400, {"error": "invalid request"})
        except OSError:
            pass
        except Exception:
            self._reply(503, {"error": "memory is unavailable"})


class NetworkServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 32

    def __init__(self, database: Path, workspace: str, *, host: str = "0.0.0.0", port: int = PORT) -> None:
        folder = network_folder()
        self.agents, self.database, self.workspace = Agents(folder), database, workspace
        self.broker = None
        self.broker_workspace = None
        self.scope = "default" if workspace == "personal" else "project:shared"
        cert, key, self.fingerprint = certificate(folder)
        self._tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self._tls.minimum_version = ssl.TLSVersion.TLSv1_2
        self._tls.load_cert_chain(cert, key)
        self._slots = threading.BoundedSemaphore(32)
        # The memory file stays on one thread; connections are handled on their own.
        self._worker = ThreadPoolExecutor(1, thread_name_prefix="atmem-memory")
        self._memory: Any = None
        self._servers: dict[str, _AgentServer] = {}
        super().__init__((host, port), _Handler)

    def _open(self) -> None:
        from atmem.memory import Memory

        if self._memory is None:
            self._memory = Memory(str(self.database))

    def open(self) -> "NetworkServer":
        self._worker.submit(self._open).result()
        return self

    def call(self, agent: str, name: str, arguments: dict) -> dict:
        def work():
            self._open()
            if agent not in self._servers:
                self._servers[agent] = _AgentServer(self._memory, scope=self.scope, agent=agent)
            return self._servers[agent].call(name, arguments)

        return self._worker.submit(work).result(timeout=120)

    def enable_broker(self, database: Path | None, workspace: str):
        from atmem.broker.cli import open_broker
        from atmem.broker.core import NAME
        if not NAME.fullmatch(workspace):
            raise ValueError("supply a valid broker workspace name")
        if database is not None and database.resolve() == self.database.resolve():
            raise ValueError("use a separate broker database")
        self.broker = open_broker(database, False, "serve")
        self.broker_workspace = workspace

    def broker_call(self, agent, token, name, arguments):
        from atmem.broker.mcp import BrokerMCP
        refusal = {"isError": True, "content": [{"type": "text", "text": "broker access unavailable"}]}
        if self.broker is None or self.agents.name_of(token) != agent:
            return refusal
        path = self.agents.path.parent / "broker" / _digest(token) / self.broker_workspace
        try:
            session = self.broker.session(path.read_text().strip(), expected_identity=(self.broker_workspace, agent))
        except OSError:
            return refusal
        result = BrokerMCP(session)._call_tool(1, name, arguments).get("result", refusal)
        if self.agents.name_of(token) != agent:
            return refusal
        return result

    def verify_request(self, request: Any, client_address: Any) -> bool:
        return _local_peer(client_address[0])

    def process_request(self, request: Any, client_address: Any) -> None:
        if not self._slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._slots.release()
            raise

    def process_request_thread(self, request: Any, client_address: Any) -> None:
        try:
            request.settimeout(20)
            try:
                secured = self._tls.wrap_socket(request, server_side=True)
            except (OSError, ValueError):
                self.shutdown_request(request)
                return
            super().process_request_thread(secured, client_address)
        finally:
            self._slots.release()

    def handle_error(self, request: Any, client_address: Any) -> None:
        """A dropped connection is not worth a traceback, which could show memory text."""

    def server_close(self) -> None:
        super().server_close()

        def close():
            if self.broker is not None:
                self.broker.close()
            for server in self._servers.values():
                server.recorder.finish()
            if self._memory is not None:
                self._memory.close()

        self._worker.submit(close).result()
        self._worker.shutdown()


def own_address() -> str:
    """This computer's address on its network. Connecting a UDP socket sends nothing."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("10.255.255.255", 1))
            return probe.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def invite_code(name: str, *, address: str | None, port: int) -> str:
    folder = network_folder()
    _, _, fingerprint = certificate(folder)
    value = [address or own_address(), port, fingerprint, Agents(folder).invite(name)]
    return "atj_" + base64.urlsafe_b64encode(json.dumps(value, separators=(",", ":")).encode()).decode().rstrip("=")


# ------------------------------------------------------------------------------------------- the other computer

def request(link: dict, path: str, key: str, body: dict, *, timeout: float = 60) -> dict:
    """One request to the memory computer, only if it shows the certificate the invite named."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE  # The exact certificate is compared below, before anything is sent.
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    connection = http.client.HTTPSConnection(link["address"], link["port"], timeout=timeout, context=context)
    try:
        try:
            connection.connect()
            shown = sha256(connection.sock.getpeercert(binary_form=True) or b"").hexdigest()
            if not secrets.compare_digest(shown, link["fingerprint"]):
                raise PermissionError(f"the computer at {link['address']} is not the one this agent joined")
            connection.request("POST", path, json.dumps(body), {"Authorization": "Bearer " + key, "Content-Type": "application/json"})
            response = connection.getresponse()
            raw = response.read(MAX_RESPONSE + 1)
        except PermissionError:
            raise
        except (OSError, http.client.HTTPException):
            raise Unreachable(f"the memory computer at {link['address']}:{link['port']} does not answer. "
                              "Check that it is on, on this network, and running: atmem serve") from None
        if len(raw) > MAX_RESPONSE:
            raise RuntimeError("the answer is too large; narrow the request")
        try:
            value = json.loads(raw)
        except ValueError:
            raise RuntimeError("the memory computer sent an invalid answer") from None
        if response.status == 401:
            raise PermissionError(str(value.get("error")))
        if response.status != 200:
            raise RuntimeError(str(value.get("error")))
        return value
    finally:
        connection.close()


class RemoteMCPServer(MCPServer):
    """The MCP server an agent runs here: AtMem's memory tools, answered by the memory computer."""

    def __init__(self, link: dict) -> None:
        super().__init__(None, default_subject=link["scope"], tool_set="core")
        self.link = link

    def _tool_definitions(self):
        tools = super()._tool_definitions()
        if self.link.get("broker"):
            from atmem.broker.mcp import BrokerMCP
            tools = [*tools, *BrokerMCP(None)._tool_definitions()]
        return tools

    def _tool_enabled(self, name: str) -> bool:
        return (name in NETWORK_TOOLS and name != "delete_memory") or (
            bool(self.link.get("broker")) and name.startswith("broker_"))

    def link_problem(self) -> str | None:
        return super().link_problem() if self.link.get("atmem_ai") else None

    def _call_tool(self, request_id: Any, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        def answer(value):
            return {"jsonrpc": "2.0", "id": request_id, "result": value}

        try:
            if name not in NETWORK_TOOLS and not self._tool_enabled(name):
                raise ValueError(f"{name} is not available over the network")
            from atmem.local_connect import refusal

            stopped = refusal(name)
            if stopped:
                raise PermissionError(stopped)
            budget = None
            if self.governance_guard is not None and name != "memory_capabilities":
                budget = self.governance_guard.check(self.default_subject, tool=name)
            result = request(self.link, "/v1/call", self.link["key"], {"name": name, "arguments": arguments},
                             timeout=self.link.get("timeout", 60))
            text = result["content"][0]["text"]
            if budget is not None and not result.get("isError") and len(text.encode()) > budget:
                raise ValueError("result exceeds the authorized context byte budget; narrow the request")
        except Exception as error:
            return answer({"content": [{"type": "text", "text": f"error: {error}"}], "isError": True})
        activity = getattr(self, "activity", None)
        if activity is not None and not name.startswith("broker_") and not result.get("isError"):
            try:
                activity.tool_used(name, json.loads(text))
            except Exception:
                pass
        problem = None if self._link_reported else self.link_problem()
        if problem:
            self._link_reported = True
            result["content"].append({"type": "text", "text": "Tell the user: " + problem})
        return answer(result)


def load_link(path: str) -> dict:
    link = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
    if link.get("format") != "atmem-network-link-v1":
        raise ValueError(f"{path} was not made by atmem join")
    return link


def join(code: str, *, agent: str, host_config: str | None = None, project: str | None = None) -> dict:
    """Join the memory computer and point ``agent`` on this computer at it."""
    from atmem.governance.client import load_connection
    from atmem.governance.host_files import host_targets
    from atmem.governance.setup import _publish_all

    try:
        if not code.startswith("atj_"):
            raise ValueError
        packed = code[4:]
        address, port, fingerprint, invite = json.loads(base64.urlsafe_b64decode(packed + "=" * (-len(packed) % 4)))
        if not (isinstance(address, str) and isinstance(port, int) and re.fullmatch(r"[a-f0-9]{64}", fingerprint)):
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError("that is not a complete invite; copy the whole code from atmem serve invite") from None
    targets = host_targets(agent, host_config, project)
    if not targets:
        raise ValueError("add --host-config with your agent's MCP settings file, such as ~/.claude.json")
    link = {"format": "atmem-network-link-v1", "address": address, "port": port, "fingerprint": fingerprint}
    given = request(link, "/v1/join", invite, {})
    workspace = given["workspace"] if re.fullmatch(r"[a-f0-9]{32}", given["workspace"]) else fingerprint[:32]
    folder = main_home() / "agents" / workspace
    # An agent this computer already connected to atmem.ai keeps that link, so its Activity continues.
    # On atmem.ai it may have the invite's name, such as claude-laptop, instead of its app's.
    for name in (given["name"], agent):
        home, reporting = folder / ("agent-" + _digest(name)[:24]), False
        try:
            _, binding = load_connection(home / "config" / "governance" / "connection.json")
            reporting = binding.get("workspaceId") == workspace
        except (OSError, ValueError, KeyError):
            pass
        if reporting:
            break
    link.update(broker=given.get("broker", False), name=given["name"], key=given["key"], workspace=given["workspace"], scope=given["scope"], atmem_ai=reporting)
    saved = home / "config" / "network.json"
    write_private(saved, (json.dumps(link, indent=2) + "\n").encode())
    entry = {"command": sys.executable, "args": module_arguments("atmem.cli", "mcp", "--remote", str(saved)), "env": {"ATMEM_HOME": str(home)}}
    request(link, "/v1/call", link["key"], {"name": "memory_capabilities", "arguments": {}})
    published = _publish_all(targets, {"atmem": entry}, main_home() / "locks" / "mcp-configuration", label=None, add=False)
    from atmem.prompt_hook import install

    return {"lookup": install(targets[0][0], main_home()), "name": link["name"], "address": address, "port": port, "workspace": given["workspace"],
            "settings": published["path"], "activity": reporting, "replaced_workspaces": published["replaced_workspaces"]}


def run(args: Any) -> int:
    if args.command == "join":
        from atmem.prompt_hook import describe

        done = join(args.code, agent=args.agent, host_config=args.host_config, project=args.project)
        print(f"{done['name']} now uses the memory on {done['address']}.\n  Settings:  {done['settings']}\n  Activity:  "
              + ("shown on atmem.ai" if done["activity"] else
                 "not on atmem.ai. To show it there, connect this agent to the same workspace on atmem.ai first, then join with a new invite")
              + f"\n  Looks up memory on each message: {describe(done['lookup'])}\n\nNext: restart your agent.")
        return 0
    agents = Agents(network_folder())
    if args.action in {"invite", "revoke"} and not args.name:
        raise ValueError(f"add the agent's name: atmem serve {args.action} claude-laptop")
    if args.action == "invite":
        code = invite_code(args.name, address=args.address, port=args.port)
        print(f"On the other computer, run:\n\n  atmem join {code} --agent claude\n\n"
              "For another agent, change claude to codex, copilot, agy or cowork.\nThe code works once, within one hour. Keep atmem serve running here.")
    elif args.action == "revoke":
        agents.revoke(args.name)
        print(f"{args.name} can no longer use this memory. That takes effect at once.")
    elif args.action == "agents":
        for name, entry in sorted(agents.read().items()):
            print(f"  {name:<24}" + (f"joined {entry['joined']}" if entry.get("key") else "invited, not joined yet"))
        if not agents.read():
            print("No agents yet. Add one with: atmem serve invite NAME")
    else:
        database, workspace = choose_database(args.workspace)
        if args.broker_db and not args.broker_workspace:
            raise ValueError("use --broker-db and --broker-workspace together")
        server = NetworkServer(database, workspace, host=args.bind, port=args.port).open()
        if args.broker_workspace:
            try:
                server.enable_broker(args.broker_db, args.broker_workspace)
            except BaseException:
                server.server_close()
                raise
        print(f"AtMem is sharing memory {workspace} at {args.address or own_address()}:{server.server_port}\n"
              "Only agents you invite can connect, and only from a private network.\n"
              "Add one from another terminal: atmem serve invite claude-laptop\nKeep this running. Press Ctrl-C to stop.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
    return 0
