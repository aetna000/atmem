"""Read, edit, forget and export local memories: ``atmem edit``, ``forget``, ``export`` and ``api``.

The HTTP API is for programs on this computer. It listens on loopback only, needs a token kept in an
owner-only file, and works on every memory file in AtMem Home, including one per atmem.ai workspace.
"""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import tempfile
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from atmem.hosted import share_change
from atmem.show import databases, main_home

MAX_BODY = 262_144
_RECORD = re.compile(r"rec_[A-Za-z0-9]{1,92}")


def write_private(path: Path, data: bytes) -> None:
    from atmem.private_paths import protect_private_path

    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    descriptor, draft = tempfile.mkstemp(prefix=".atmem-", dir=path.parent)
    try:
        if os.name == "nt":
            protect_private_path(Path(draft))
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(draft, path)
    finally:
        Path(draft).unlink(missing_ok=True)


class NotFound(LookupError):
    pass


def workspace_of(path: Path) -> str:
    return path.parent.name if re.fullmatch(r"[a-f0-9]{32}", path.parent.name) else "personal"


class LocalMemories:
    """Every local memory file, opened when first needed. Use from one thread."""

    def __init__(self, *, actor: str = "user", auto_vectors: bool = True) -> None:
        self.actor, self.auto_vectors = actor, auto_vectors
        self._open: dict[Path, Any] = {}

    def close(self) -> None:
        for memory in self._open.values():
            memory.close()
        self._open.clear()

    def __enter__(self) -> "LocalMemories":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def _memory(self, path: Path) -> Any:
        from atmem.memory import Memory

        if path not in self._open:
            self._open[path] = Memory(str(path), auto_vectors=self.auto_vectors)
        return self._open[path]

    def workspaces(self) -> list[str]:
        return list(dict.fromkeys(workspace_of(path) for path in databases()))

    def _select(self, workspace: str | None) -> tuple[Any, str, str]:
        found = {workspace_of(path): path for path in reversed(databases())}
        if workspace is None:
            if len(found) != 1:
                raise ValueError("choose a workspace: " + (", ".join(found) or "there is no local memory yet"))
            workspace = next(iter(found))
        if workspace not in found:
            raise NotFound(f"workspace {workspace} is not on this computer")
        return self._memory(found[workspace]), workspace, "default" if workspace == "personal" else "project:shared"

    def _find(self, record: str) -> tuple[Any, str, dict]:
        if _RECORD.fullmatch(record):
            for path in databases():
                try:
                    memory = self._memory(path)
                except (OSError, RuntimeError, ValueError, sqlite3.Error):
                    continue
                row = memory.store.find_record(record)
                if row is not None and row.get("status") != "tombstoned":
                    return memory, workspace_of(path), row
        raise NotFound(f"memory {record} is not on this computer")

    @staticmethod
    def _view(memory: Any, workspace: str, row: dict) -> dict[str, Any]:
        raw = row.get("raw") or {}
        return {"id": row["id"], "memory": row.get("content"), "status": row.get("status"),
                "blocked": row["id"] in memory.store.excluded_record_ids(row["subject_id"]),
                "workspace": workspace, "scope": row["subject_id"], "created_at": row.get("created_at"),
                "metadata": raw.get("metadata") or {}}

    def get(self, record: str) -> dict[str, Any]:
        return self._view(*self._find(record))

    def list(self, workspace: str | None = None, *, query: str = "", limit: int = 100) -> dict[str, Any]:
        memory, workspace, scope = self._select(workspace)
        if not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        if query:
            return {"workspace": workspace, "results": memory.search(query, user_id=scope, top_k=limit)["results"]}
        return {"workspace": workspace,
                "results": [self._view(memory, workspace, row) for row in memory.list(scope)[:limit]]}

    def add(self, content: str, workspace: str | None = None) -> dict[str, Any]:
        if not isinstance(content, str) or not content.strip():
            raise ValueError("content must be text")
        memory, workspace, scope = self._select(workspace)
        done = memory.add(content, user_id=scope, actor=self.actor)
        share_change(memory, workspace)
        return {"workspace": workspace, **done}

    def edit(self, record: str, content: str) -> dict[str, Any]:
        if not isinstance(content, str) or not content.strip():
            raise ValueError("content must be text")
        memory, workspace, _ = self._find(record)
        done = memory.update(record, content, actor=self.actor)
        share_change(memory, workspace)
        return {"workspace": workspace, **done}

    def forget(self, record: str) -> dict[str, Any]:
        memory, workspace, _ = self._find(record)
        done = memory.delete(record, actor=self.actor)
        share_change(memory, workspace)
        return {"workspace": workspace, "forgotten_ids": done["deleted_ids"], "receipt": done["receipt"]}

    def rows(self, path: Path) -> list[dict[str, Any]]:
        """All current memories of one file."""
        memory = self._memory(path)
        return [self._view(memory, workspace_of(path), row)
                for scope in memory.store.subject_ids() for row in memory.list(scope)]

    def export(self, workspace: str | None = None) -> dict[str, Any]:
        """All current memories, of one workspace or of every one."""
        rows = []
        for path in databases():
            if workspace is not None and workspace_of(path) != workspace:
                continue
            rows += self.rows(path)
        if workspace is not None and workspace not in self.workspaces():
            raise NotFound(f"workspace {workspace} is not on this computer")
        return {"format": "atmem-export-v1", "memories": rows}


def token_path() -> Path:
    return main_home() / "config" / "local-api.token"


def local_token() -> str:
    path = token_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        if os.name != "nt" and path.stat().st_mode & 0o077:
            raise RuntimeError(f"{path} can be read by other users; delete it and try again") from None
        value = path.read_text(encoding="utf-8").strip()
        if len(value) < 32:
            raise RuntimeError(f"{path} is damaged; delete it and try again") from None
        return value
    value = "atl_" + secrets.token_urlsafe(32)
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        if os.name == "nt":
            from atmem.private_paths import protect_private_path

            protect_private_path(path)
        stream.write(value + "\n")
    return value


class _Handler(BaseHTTPRequestHandler):
    server: "LocalAPI"
    server_version = "AtMem"
    sys_version = ""
    timeout = 10

    def log_message(self, *_args: object) -> None:
        """Requests can hold memory text and are not logged."""

    def _reply(self, status: int, value: dict) -> None:
        data = json.dumps(value, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def _body(self, *names: str) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if self.headers.get("Transfer-Encoding") or not 0 < length <= MAX_BODY:
            raise ValueError(f"send a JSON body of at most {MAX_BODY} bytes")
        value = json.loads(self.rfile.read(length))
        if not isinstance(value, dict) or set(value) - set(names):
            raise ValueError("allowed fields: " + ", ".join(names))
        return value

    def _handle(self) -> None:
        self.close_connection = True
        try:
            # A web page must never reach local memory, even by pointing its own name at this computer.
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
            if self.headers.get("Origin") or host not in {"127.0.0.1", "localhost"}:
                return self._reply(403, {"error": "local programs only"})
            sent = (self.headers.get("Authorization") or "").encode("latin-1", "replace")
            if not secrets.compare_digest(sent, b"Bearer " + self.server.token.encode()):
                return self._reply(401, {"error": "send the token as: Authorization: Bearer TOKEN"})
            self._reply(200, self._route())
        except NotFound as error:
            self._reply(404, {"error": str(error)})
        except (ValueError, TypeError) as error:
            self._reply(400, {"error": str(error)})
        except (OSError, RuntimeError, sqlite3.Error):
            self._reply(503, {"error": "this memory could not be opened"})

    do_GET = do_POST = do_PATCH = _handle

    def _route(self) -> dict:
        url = urlsplit(self.path)
        query = {key: values[0] for key, values in parse_qs(url.query).items()}
        store, method, path = self.server.memories, self.command, url.path.rstrip("/")
        workspace = query.get("workspace")
        if path == "/v1/workspaces" and method == "GET":
            return {"workspaces": store.workspaces()}
        if path == "/v1/export" and method == "GET":
            return store.export(workspace)
        if path == "/v1/memories" and method == "GET":
            return store.list(workspace, query=query.get("query", ""), limit=int(query.get("limit", 100)))
        if path == "/v1/memories" and method == "POST":
            body = self._body("content", "workspace")
            return store.add(body.get("content"), body.get("workspace", workspace))
        if path.startswith("/v1/memories/"):
            record = unquote(path.removeprefix("/v1/memories/"))
            if method == "POST" and record.endswith("/forget"):
                return store.forget(record.removesuffix("/forget"))
            if method == "GET":
                return store.get(record)
            if method == "PATCH":
                return store.edit(record, self._body("content").get("content"))
        raise NotFound("no such address")


class LocalAPI(HTTPServer):
    """One request at a time: memory files are opened by, and stay on, the serving thread."""

    def __init__(self, port: int) -> None:
        self.token = local_token()
        self.memories = LocalMemories(actor="local-api")
        super().__init__(("127.0.0.1", port), _Handler)

    def server_close(self) -> None:
        super().server_close()
        self.memories.close()


def run(args: Any) -> int:
    if args.command == "api":
        server = LocalAPI(args.port)
        print(f"AtMem local API: http://127.0.0.1:{server.server_port}/v1/memories", flush=True)
        print(f"Token file: {token_path()}\nOnly programs on this computer can connect. Press Ctrl-C to stop.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
        return 0
    with LocalMemories() as memories:
        if args.command == "edit":
            value = memories.edit(args.record, args.text)
            text = f"Changed. The new version is {value['id']}: {value['memory']}"
        elif args.command == "forget":
            value = memories.forget(args.path)
            text = f"Forgot {args.path} and its earlier versions. The text is erased; a receipt that it was forgotten stays."
        else:
            value = memories.export(args.workspace)
            text = json.dumps(value, ensure_ascii=False, indent=2)
            if args.out:
                descriptor = os.open(args.out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                    stream.write(text + "\n")
                print(f"Exported {len(value['memories'])} memories to {args.out}. The file is not encrypted.")
                return 0
    print(json.dumps(value, ensure_ascii=False) if getattr(args, "json", False) else text)
    return 0
