import importlib
import pathlib

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib
def test_storage_backends_are_in_the_default_install_and_old_extras_still_resolve():
    data=tomllib.loads(pathlib.Path("pyproject.toml").read_text()); base=" ".join(data["project"]["dependencies"])
    # psycopg must be the binary variant: plain psycopg fails at import without a system libpq.
    assert "psycopg[binary]" in base and "pgvector" in base and "qdrant-client" in base
    extras=data["project"]["optional-dependencies"]
    for name in ("encrypted","post-quantum","storage-backends","postgres","pgvector","qdrant","semantic"): assert name in extras
    assert all("[binary]" in row for name in ("postgres","pgvector","storage-backends") for row in extras[name] if row.startswith("psycopg"))
    for module in ("atmem.store.postgres","atmem.semantic.pgvector","atmem.semantic.qdrant"): importlib.import_module(module)
