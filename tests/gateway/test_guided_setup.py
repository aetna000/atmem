"""`atmem gateway setup`: one command from a database to an agent that can search it."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sqlite3
import ssl
import subprocess
import sys
import threading

import pytest

from atmem.gateway.tables import inspect, postgres_address, search

WORKSPACE = "c" * 32
TOKEN = "atm_" + "a" * 32 + "." + "b" * 43
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="session")
def certificate(tmp_path_factory):
    """AtMem talks to its control service over HTTPS only, so the stand-in has a certificate too."""
    from datetime import datetime, timedelta, timezone
    import ipaddress

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key, name = ec.generate_private_key(ec.SECP256R1()), x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "test")])
    now = datetime.now(timezone.utc)
    made = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(1)
            .not_valid_before(now - timedelta(hours=1)).not_valid_after(now + timedelta(days=1))
            .add_extension(x509.BasicConstraints(True, None), True)
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), False)
            .sign(key, hashes.SHA256()))
    path = tmp_path_factory.mktemp("certificate") / "cert.pem"
    path.write_bytes(made.public_bytes(serialization.Encoding.PEM) + key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return path


@pytest.fixture
def cloud(certificate, monkeypatch):
    """atmem.ai's side: who the agent is, and which sources it may read."""
    state = {"allowed": ["database"], "operations": ["read"], "reported": []}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            size = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(size)) if size else None
            path, status = self.path.split("/api/governance")[-1], 200
            source = path.split("/")[-2]
            if path == "/v1/identity":
                result = {"agentId": "claude", "workspaceId": WORKSPACE, "permissions": [], "kind": "agent"}
            elif path.endswith("/sources"):
                result = [{"id": name} for name in state["allowed"]]
            elif path.endswith("/authorize"):
                status = 200 if source in state["allowed"] and body["operation"] in state["operations"] else 403
                result = {"scope": "project:shared", "maxContextBytes": 4096, "authorizationId": "a" * 8 + "-aaaa-aaaa-aaaa-" + "a" * 12}
            else:
                state["reported"].append(body)
                result = {}
            raw = json.dumps({"format": "atmem-governance-v1", "result": result} if status == 200 else {"error": "source_access_denied"}).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        do_POST = do_GET

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certificate)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    monkeypatch.setenv("SSL_CERT_FILE", str(certificate))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state["base"] = f"https://127.0.0.1:{server.server_port}/api/governance"
    yield state
    server.shutdown()
    server.server_close()


@pytest.fixture
def home(tmp_path, monkeypatch, cloud):
    from atmem.local_api import write_private

    for name in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "ATMEM_AGENT_ID"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("ATMEM_HOME", str(tmp_path / ".atmem"))
    monkeypatch.setenv("PYTHONPATH", str(ROOT))
    (tmp_path / ".claude.json").write_text('{"mcpServers": {"other": {"command": "x"}}}')
    write_private(tmp_path / ".atmem" / "agents" / WORKSPACE / "agent-one" / "config" / "governance" / "connection.json", json.dumps({
        "format": "atmem-governance-connection-v1", "api_base": cloud["base"], "api_key": TOKEN, "agent_id": "claude",
        "workspace_id": WORKSPACE}).encode())
    return tmp_path


@pytest.fixture
def shop(tmp_path):
    path = tmp_path / "shop.db"
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE orders (id INTEGER, customer TEXT, status TEXT);
            INSERT INTO orders VALUES (1,'Alice Smith','shipped'),(2,'Bob Jones','waiting'),(3,'Alice Smith','waiting');
            CREATE TABLE users (id INTEGER, name TEXT, password_hash TEXT, photo BLOB);
            INSERT INTO users VALUES (1,'Alice Smith','hunter2',x'00');
            CREATE TABLE salaries (name TEXT, amount INTEGER);
            INSERT INTO salaries VALUES ('Alice Smith', 90000);""")
    db.close()
    return path


def atmem(*args, given=""):
    return subprocess.run([sys.executable, "-m", "atmem.cli", "gateway", *map(str, args)], input=given, capture_output=True, text=True,
                          timeout=120, env=dict(os.environ))


def ask(entry, tool, **arguments):
    lines = "".join(json.dumps({"jsonrpc": "2.0", "id": i, "method": m, "params": p}) + "\n" for i, (m, p) in enumerate((
        ("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "host", "version": "1"}}),
        ("tools/call", {"name": tool, "arguments": arguments}))))
    done = subprocess.run([entry["command"], *entry["args"]], input=lines, capture_output=True, text=True, timeout=120,
                          env={**os.environ, **entry["env"]})
    result = json.loads(done.stdout.splitlines()[-1])["result"]
    text = result["content"][0]["text"]
    return text if result["isError"] else json.loads(text)


def test_one_command_connects_a_database_file_to_claude(home, shop, cloud):
    done = atmem("setup", "--source", "database", "--type", "sqlite", "--database", shop, "--tables", "orders,users")
    assert done.returncode == 0, done.stderr
    assert "claude can now use database" in done.stdout and "no server to start" in done.stdout
    assert "users.password_hash" in done.stdout
    servers = json.loads((home / ".claude.json").read_text())["mcpServers"]
    assert servers["other"] == {"command": "x"} and TOKEN not in json.dumps(servers)
    entry = servers["atmem-context"]
    assert ask(entry, "context_sources") == [{"id": "database"}]
    rows = ask(entry, "context_read", source_id="database", query="Which orders for Alice are waiting?")["result"]["rows"]
    assert rows[0] == {"table": "orders", "id": 3, "customer": "Alice Smith", "status": "waiting"}
    everything = json.dumps(ask(entry, "context_read", source_id="database", query="Alice Smith 90000 hunter2"))
    assert "hunter2" not in everything and "90000" not in everything  # A held-back column, and a table that was not chosen.
    assert [r["status"] for r in cloud["reported"] if "status" in r][-1] == "gateway_reported_success"  # activity may follow it
    cloud["allowed"].clear()  # The owner removes the access on atmem.ai.
    assert isinstance(ask(entry, "context_read", source_id="database", query="Alice"), str)
    cloud["allowed"].append("database")
    assert atmem("setup", "--source", "database", "--type", "sqlite", "--database", shop, "--tables", "all").returncode == 0
    assert sorted(json.loads((home / ".claude.json").read_text())["mcpServers"]) == ["atmem-context", "other"]


def test_a_source_follows_its_workspace_into_a_folder(home, shop, cloud, monkeypatch):
    """The agent uses this workspace in one folder, so the source is there too, and nowhere else."""
    import atmem.governance.setup as setup
    from atmem.governance.host_files import Folder, folder_entries, host_targets, out_of_reach, remember_folder, remember_host

    work = home / "work"
    (work / "src").mkdir(parents=True)
    own = home / ".atmem" / "agents" / WORKSPACE / ("agent-" + "1" * 24)
    (home / ".atmem" / "agents" / WORKSPACE / "agent-one").rename(own)
    remember_host(own, "claude")
    place = Folder(work)
    entries = folder_entries("claude", place, None, {"atmem": {"command": "x", "args": ["-I", "-m", "atmem.cli", "mcp"], "env": {"ATMEM_HOME": str(own)}}})
    published = setup._publish_all(host_targets("claude", None, place), entries, home / "locks", label=None, add=False)
    remember_folder(home / ".atmem", "claude", place, own, published["path"], alone=True)
    for _ in range(2):
        done = atmem("setup", "--source", "database", "--type", "sqlite", "--database", shop, "--tables", "orders")
        assert done.returncode == 0, done.stderr
    document = json.loads((home / ".claude.json").read_text())
    here = document["projects"][work.resolve().as_posix()]["mcpServers"]
    assert sorted(here) == ["atmem", "atmem-context"] and "atmem-context" not in document["mcpServers"]
    inside = next(entry for name, entry in document["mcpServers"].items() if name.startswith("atmem-context-work-"))
    assert not out_of_reach(here["atmem-context"]["env"], str(work)) and out_of_reach(inside["env"], str(work))
    assert not out_of_reach(inside["env"], str(work / "src")) and out_of_reach(inside["env"], str(home))
    monkeypatch.chdir(work / "src")
    assert ask(inside, "context_sources") == [{"id": "database"}]


def test_codex_settings(home, shop, cloud):
    (home / ".atmem" / "agents" / WORKSPACE / "agent-one" / "config" / "governance" / "connection.json").chmod(0o600)
    path = home / ".atmem" / "agents" / WORKSPACE / "agent-one" / "config" / "governance" / "connection.json"
    path.write_text(path.read_text().replace('"claude"', '"codex"'))
    for _ in range(2):
        done = atmem("setup", "--source", "database", "--agent", "codex", "--type", "sqlite", "--database", shop, "--tables", "orders")
        assert done.returncode == 0, done.stderr
    from atmem.governance.host_files import _loads

    servers = _loads((home / ".codex" / "config.toml").read_text())["mcp_servers"]
    assert list(servers) == ["atmem-context"]


def test_a_gateway_on_another_server(home, shop, cloud):
    done = atmem("setup", "--server", "--workspace", WORKSPACE, "--source", "database", "--type", "sqlite", "--database", shop, "--tables", "orders")
    assert done.returncode == 0 and "atmem gateway serve --config" in done.stdout, done.stderr
    from atmem.gateway.http import server
    from atmem.gateway.registry import SourceRegistry
    from atmem.gateway.service import SourceGateway

    running = server(SourceGateway(SourceRegistry(home / ".atmem" / "gateway" / (WORKSPACE + ".json")), api_base=cloud["base"]), port=0)
    threading.Thread(target=running.serve_forever, daemon=True).start()
    try:
        done = atmem("setup", "--source", "database", "--endpoint", f"http://127.0.0.1:{running.server_port}")
        assert done.returncode == 0, done.stderr
        entry = json.loads((home / ".claude.json").read_text())["mcpServers"]["atmem-context"]
        assert ask(entry, "context_read", source_id="database", query="Bob")["result"]["rows"][0]["customer"] == "Bob Jones"
    finally:
        running.shutdown()
        running.server_close()


@pytest.mark.parametrize("change, said", [
    (("--source", "other"), "set claude to Can read"), (("--agent", "cursor"), "Connect an agent"),
    (("--tables", "nothing"), "no such table: nothing"), (("--database", "missing.db"), "does not exist")])
def test_mistakes_say_what_to_do_and_change_nothing(home, shop, change, said):
    given = {"--source": "database", "--type": "sqlite", "--database": str(shop), "--tables": "orders", **dict([change])}
    done = atmem("setup", *[part for pair in given.items() for part in pair])
    assert done.returncode == 2 and said in done.stderr and "Traceback" not in done.stderr
    assert "atmem-context" not in (home / ".claude.json").read_text()


def test_search_treats_words_as_words(shop):
    config = {"connector": "sqlite", "database": str(shop), "tables": {"orders": ["customer", "status"]}}
    assert len(search(config, "show me the orders", budget=4096)["rows"]) == 3
    for text in ("100%", "_", "' OR 1=1 --", "\"; DROP TABLE orders"):
        assert search({**config, "tables": {"orders": ["customer"]}}, text, budget=4096)["rows"] in ([],) or "orders" in text.lower()
    assert search(config, "Alice", budget=300)["more"] is False
    assert search(config, "Alice", budget=100) == {"rows": [{"table": "orders", "customer": "Alice Smith", "status": "shipped"}], "more": True}


def test_postgres_address():
    assert postgres_address("postgresql://u:p@db.example.com/shop").endswith("?sslmode=require")
    assert postgres_address("postgresql://u:p@192.168.0.4/shop") == "postgresql://u:p@192.168.0.4/shop"
    assert postgres_address("postgresql://u:p@db.example.com/shop?sslmode=verify-full").count("sslmode") == 1
    with pytest.raises(ValueError):
        postgres_address("mysql://u:p@localhost/shop")


@pytest.mark.skipif(not os.environ.get("ATMEM_TEST_GATEWAY_POSTGRES"), reason="needs a PostgreSQL server")
def test_one_command_connects_postgres(home, cloud):
    import psycopg

    address = os.environ["ATMEM_TEST_GATEWAY_POSTGRES"]
    with psycopg.connect(address, autocommit=True) as db:
        db.execute('DROP TABLE IF EXISTS "Orders"')
        db.execute('CREATE TABLE "Orders" (id int, customer text, placed date, api_token text)')
        db.execute("""INSERT INTO "Orders" VALUES (1,'Alice Smith','2026-12-01','tok-1'),(2,'Bob 100%','2026-12-02','tok-2')""")
    done = atmem("setup", "--source", "database", "--type", "postgres", "--tables", "Orders", "--secret-stdin", given=address + "\n")
    assert done.returncode == 0 and "Orders.api_token" in done.stdout, done.stderr
    assert address not in done.stdout + done.stderr + (home / ".claude.json").read_text()
    entry = json.loads((home / ".claude.json").read_text())["mcpServers"]["atmem-context"]
    rows = ask(entry, "context_read", source_id="database", query="order from Alice")["result"]["rows"]
    assert rows == [{"table": "public.Orders", "id": 1, "customer": "Alice Smith", "placed": "2026-12-01"}]
    wrong = atmem("setup", "--source", "database", "--type", "postgres", "--tables", "all", "--secret-stdin",
                  given=address.replace("testpw", "wrong") + "\n")
    assert wrong.returncode == 2 and "refused the user name or password" in wrong.stderr and "wrong@" not in wrong.stderr
    assert inspect({"connector": "postgres"}, address)["public.Orders"]["held_back"] == ["api_token"]


def test_a_second_agent_uses_the_connection_this_computer_already_has(home, shop, cloud):
    from atmem.local_api import write_private

    first = ("setup", "--source", "database", "--type", "sqlite", "--database", shop, "--tables", "orders")
    assert atmem(*first).returncode == 0
    connection = home / ".atmem" / "agents" / WORKSPACE / "agent-one" / "config" / "governance" / "connection.json"
    write_private(home / ".atmem" / "agents" / WORKSPACE / "agent-two" / "config" / "governance" / "connection.json",
                  connection.read_bytes().replace(b'"claude"', b'"codex"'))
    done = atmem("setup", "--source", "database", "--agent", "codex", "--type", "sqlite")
    assert done.returncode == 0 and "already had this connection" in done.stdout and "codex can now use database" in done.stdout, done.stderr
    from atmem.governance.host_files import _loads

    entry = _loads((home / ".codex" / "config.toml").read_text())["mcp_servers"]["atmem-context"]
    assert ask(entry, "context_read", source_id="database", query="Bob")["result"]["rows"][0]["customer"] == "Bob Jones"
    anew = atmem("setup", "--source", "database", "--agent", "codex", "--type", "sqlite", "--reconnect")
    assert anew.returncode == 2 and "--database" in anew.stderr  # It asks again, and here there is nobody to answer.


def test_an_agent_atmem_does_not_know_is_shown_the_server_to_add(home, shop, cloud):
    from atmem.local_api import write_private

    folder = home / ".atmem" / "agents" / WORKSPACE
    first = folder / "agent-one" / "config" / "governance" / "connection.json"
    write_private(folder / "agent-two" / "config" / "governance" / "connection.json", first.read_bytes().replace(b'"claude"', b'"my-bot"'))
    done = atmem("setup", "--source", "database", "--agent", "my-bot", "--type", "sqlite", "--database", shop, "--tables", "orders")
    assert done.returncode == 0, done.stderr
    assert "It cannot use this source until you do." in done.stdout and TOKEN not in done.stdout
    entry = json.JSONDecoder().raw_decode(done.stdout[done.stdout.index("{"):])[0]["mcpServers"]["atmem-context"]
    assert ask(entry, "context_read", source_id="database", query="Bob")["result"]["rows"][0]["customer"] == "Bob Jones"


@pytest.mark.skipif(not os.environ.get("ATMEM_TEST_MEM0_URL"), reason="needs a Mem0 server")
def test_one_command_connects_mem0_on_this_computer(home, cloud):
    """A real Mem0 server: ATMEM_TEST_MEM0_URL is its address and ATMEM_TEST_MEM0_KEY its key."""
    import time

    address, key = os.environ["ATMEM_TEST_MEM0_URL"], os.environ["ATMEM_TEST_MEM0_KEY"]
    person = "qa-" + str(time.time_ns())
    cloud.update(allowed=["my-mem0"], operations=["read", "write"])

    def connect(url=address, secret=key):
        return atmem("setup", "--source", "my-mem0", "--type", "mem0-local", "--url", url, "--namespace", person, "--secret-stdin", given=secret + "\n")

    before = (home / ".claude.json").read_text()
    for done, said in ((connect(secret="not-the-key"), ("refused the key",)), (connect(url="http://127.0.0.1:9"), ("could not be reached", "did not answer in time"))):  # Windows is slow to refuse
        assert done.returncode == 2 and any(text in done.stderr for text in said) and "Traceback" not in done.stderr, done.stderr
        assert (home / ".claude.json").read_text() == before and not list((home / ".atmem" / "gateway").glob("*check-key*"))
    done = connect(url=address.replace("http://127.0.0.1", "localhost"))
    assert done.returncode == 0 and "Mem0 at http://127.0.0.1" in done.stdout and "found nothing for " + person in done.stdout, done.stderr
    assert key not in done.stdout + done.stderr + (home / ".claude.json").read_text()
    entry = json.loads((home / ".claude.json").read_text())["mcpServers"]["atmem-context"]
    saved = ask(entry, "context_write", source_id="my-mem0", text="The office kettle is purple.")
    assert "purple" in json.dumps(saved), saved
    found = ask(entry, "context_read", source_id="my-mem0", query="what colour is the office kettle")
    assert found["result"]["results"][0]["memory"] == "The office kettle is purple."
    again = connect()
    assert again.returncode == 0 and "found nothing" not in again.stdout and "a request as claude went through" in again.stdout, again.stderr
    cloud["operations"].remove("write")  # The owner lets the agent read only.
    assert isinstance(ask(entry, "context_write", source_id="my-mem0", text="The office kettle is green."), str)
    assert "green" not in json.dumps(ask(entry, "context_read", source_id="my-mem0", query="office kettle"))
