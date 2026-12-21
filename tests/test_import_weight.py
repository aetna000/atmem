"""The default path must not load networking or asyncio modules."""
from __future__ import annotations

import json
import subprocess
import sys

_PROBE = r"""
import json, sys, tempfile, pathlib
import atmem
after_import = sorted(m for m in ("asyncio", "ssl", "urllib.request", "http.client") if m in sys.modules)
from atmem import Memory
with tempfile.TemporaryDirectory() as d:
    m = Memory(pathlib.Path(d) / "x.db", auto_vectors=False)
    m.remember("u", "My preferred editor is Vim.", session_id="s")
    m.recall("u", "preferred editor", limit=5)
    m.add("I am allergic to peanuts.", user_id="alex")
    m.search("what food should I avoid?", user_id="alex")
    m.close()
after_use = sorted(m for m in ("ssl", "urllib.request", "http.client") if m in sys.modules)
print(json.dumps({"after_import": after_import, "after_use": after_use}))
"""


def test_default_memory_path_loads_no_network_or_asyncio_modules() -> None:
    result = subprocess.run([sys.executable, "-c", _PROBE], capture_output=True, text=True, check=True)
    loaded = json.loads(result.stdout.strip().splitlines()[-1])
    assert loaded == {"after_import": [], "after_use": []}


_HEAVY_PROBE = r"""
import json, sys
import atmem
from atmem import Memory  # noqa: F401
heavy = ("onnxruntime", "tokenizers", "numpy", "sqlcipher3", "pqcrypto", "psycopg",
         "pgvector", "qdrant_client", "grpc", "httpx")
print(json.dumps(sorted(m for m in heavy if m in sys.modules)))
"""


def test_import_atmem_loads_no_default_install_runtime() -> None:
    """Base dependencies (model runtime, storage clients) load only when used."""
    result = subprocess.run([sys.executable, "-c", _HEAVY_PROBE], capture_output=True, text=True, check=True)
    assert json.loads(result.stdout.strip().splitlines()[-1]) == []
