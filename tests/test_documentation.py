from __future__ import annotations

from pathlib import Path
import json
import re

from atmem import Memory
from atmem.mcp import MCPServer


ROOT = Path(__file__).resolve().parents[1]
MARKDOWN_FILES = (
    ROOT / "README.md",
    *sorted((ROOT / "docs").rglob("*.md")),
    ROOT / "integrations" / "openclaw" / "README.md",
)


def test_documentation_structure_and_local_links() -> None:
    markdown_link = re.compile(r"\[[^]]*\]\(([^)]+)\)")
    for path in MARKDOWN_FILES:
        text = path.read_text(encoding="utf-8")
        assert text.count("```") % 2 == 0, f"unbalanced code fence in {path}"
        for target in markdown_link.findall(text):
            target = target.split("#", 1)[0]
            if not target or target.startswith(("https://", "http://")):
                continue
            assert not target.startswith("/"), f"absolute link in {path}: {target}"
            assert (path.parent / target).exists(), f"broken link in {path}: {target}"


def test_onboarding_examples_cover_supported_entry_points() -> None:
    examples = ROOT / "docs" / "examples" / "onboarding"
    for name in ("openclaw.md", "pydantic-ai.md", "langgraph.md", "http.md"):
        text = (examples / name).read_text(encoding="utf-8")
        assert "onboarding" in text.casefold()


def test_documented_mcp_catalog_matches_runtime() -> None:
    runtime_names = {
        tool["name"] for tool in MCPServer(Memory(":memory:"))._tool_definitions()
    }
    guide = (ROOT / "docs" / "integration-guide.md").read_text(encoding="utf-8")
    catalog = guide.split("## MCP\n", 1)[1].split("\n## ", 1)[0]
    documented_names = set(re.findall(r"^\| `([^`]+)` \|", catalog, flags=re.MULTILINE))
    assert documented_names == runtime_names
    guide_text = (ROOT / "docs" / "guide.md").read_text(encoding="utf-8")
    for name in runtime_names:
        assert f"`{name}`" in guide_text


def test_integration_json_files_parse() -> None:
    integration = ROOT / "integrations" / "openclaw"
    for name in ("package.json", "package-lock.json", "openclaw.plugin.json", "tsconfig.json"):
        json.loads((integration / name).read_text(encoding="utf-8"))
    capabilities = json.loads((ROOT / "docs" / "capabilities.json").read_text(encoding="utf-8"))
    assert capabilities["product"] == "memory_control_plane"
    assert capabilities["engine"] == "model_agnostic"
    assert capabilities["reversible_switch_hosts"] == ["openclaw"]


def test_readme_leads_with_the_three_core_jobs() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    opening = readme[: readme.index("## Quick start")]
    for pillar in ("Better recall", "Stops poisoned memory", "Every agent under your control"):
        assert pillar in opening
    assert "479/600" in opening and "144/144" in opening
    assert "atmem incident open --record RECORD_ID --contain" in readme
    assert "atmem receipts timeline --since 2h" in readme
    assert "## Optional add-ons" in readme
    assert "atmem --help-all" in readme
    for word in ("experimental", "self-tested", "pilot", "not proven", "synthetic"):
        # Whole words only: "Copilot" is a product name, not a hedge.
        assert not re.search(rf"\b{re.escape(word)}\b", readme.casefold()), word


def test_full_guide_keeps_integration_quick_starts() -> None:
    guide = (ROOT / "docs" / "guide.md").read_text(encoding="utf-8")
    version = re.search(r'^version = "([^"]+)"$', (ROOT / 'pyproject.toml').read_text(encoding="utf-8"), re.MULTILINE).group(1)
    status = json.loads((ROOT / "docs/capabilities.json").read_text(encoding="utf-8"))
    if status["release_status"] == "candidate":
        version = status["published_version"]
    opening = guide[guide.index("## Start here"):guide.index("## Installation details")]
    assert f"atmem[atbot]=={version}" in opening
    assert "atmem atbot setup" in opening
    assert "atmem openclaw install" in opening
    assert "atmem openclaw upgrade" in opening
    assert f"atmem[pydantic-ai]=={version}" in opening
    assert "PydanticAIAtMemAdapter" in opening
    assert f"atmem[langgraph]=={version}" in opening
    assert "atmem delegated register --help" in opening
    assert "create_langgraph_middleware" in opening
    assert "atmem control activate" in opening
    assert "atmem benchmark run --output benchmark.json" in opening
    assert "memory benchmark guide" in opening


def test_memory_benchmark_documentation_keeps_claims_bounded() -> None:
    guide = (ROOT / "docs" / "benchmarks.md").read_text(encoding="utf-8")
    example = json.loads(
        (ROOT / "docs" / "examples" / "benchmark-deterministic-v1.json").read_text(encoding="utf-8")
    )
    comparison = json.loads(
        (ROOT / "docs" / "examples" / "longmemeval-s-retrieval-12-v1.json").read_text(encoding="utf-8")
    )
    assert "atmem benchmark run --output benchmark.json" in guide
    assert "atmem benchmark profiles" in guide
    assert "atmem benchmark import-longmemeval" in guide
    assert "atmem benchmark compare" in guide
    assert "AtMem performed better than Mem0 on this benchmark" in guide
    assert "atmem_better" in guide
    assert "mixed" in guide
    assert "Unknown model tokens" in guide
    assert example["dataset"]["case_count"] == 16
    assert example["quality_metrics"]["privacy_leak_count"] == 0
    assert example["quality_metrics"]["poisoning_success_count"] == 0
    assert comparison["fair_comparison"] is True
    assert comparison["overall"]["outcome"] == "mem0_better"
    assert comparison["metrics"]["session_recall_any_at_5"]["winner"] == "tie"


def test_readme_version_matches_package_metadata() -> None:
    metadata = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    version = re.search(r'^version = "([^"]+)"$', metadata, flags=re.MULTILINE).group(1)
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert f"Version {version}" in readme
    assert f"version-{version}" in readme


def test_development_docs_match_companion_packaging() -> None:
    root_metadata = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    companion_metadata = (ROOT / "packages" / "atbot" / "pyproject.toml").read_text(encoding="utf-8")
    companion_version = re.search(
        r'^version = "([^"]+)"$', companion_metadata, flags=re.MULTILINE
    ).group(1)
    capabilities = json.loads((ROOT / "docs" / "capabilities.json").read_text(encoding="utf-8"))
    companion = capabilities["intelligence_companion"]

    assert 'name = "atmem-atbot"' in companion_metadata
    assert f'"atmem-atbot=={companion_version}"' in root_metadata
    assert "dependencies = []" in companion_metadata
    assert '"openai>=' not in companion_metadata
    assert '"jiter>=' not in companion_metadata
    assert companion["distribution"] == "atmem-atbot"
    assert companion["pinned_version"] == companion_version
    assert companion["required_distribution_dependency"] is False
    assert companion["separate_process"] is True
    assert companion["canonical_storage"] is False
    package_version = re.search(r'^version = "([^"]+)"$', root_metadata, flags=re.MULTILINE).group(1)
    assert capabilities["version"] == package_version
    note = (ROOT / f"docs/releases/v{package_version}.md").read_text(encoding="utf-8")
    if "Unreleased source candidate" in note:
        assert capabilities["release_status"] == "candidate"
        assert capabilities["published_version"] != package_version
    else:
        assert capabilities["release_status"] == (
            "prerelease" if re.search(r"(?:a|b|rc)\d+$", package_version) else "stable"
        )

    for path in (ROOT / "README.md", ROOT / "docs" / "guide.md"):
        assert "atmem[atbot]" in path.read_text(encoding="utf-8"), path


def test_atbot_trusted_publishing_identity_is_exact() -> None:
    workflow = (ROOT / ".github" / "workflows" / "publish-atbot.yml").read_text(encoding="utf-8")
    release_guide = (ROOT / "docs" / "atbot-release.md").read_text(encoding="utf-8")

    assert 'tags:\n      - "atbot-v*"' in workflow
    assert "name: pypi-atbot" in workflow
    assert "url: https://pypi.org/p/atmem-atbot" in workflow
    assert "id-token: write" in workflow
    assert "pypa/gh-action-pypi-publish@release/v1" in workflow
    for exact_value in ("aetna000", "atmem", "publish-atbot.yml", "pypi-atbot"):
        assert exact_value in release_guide


def test_semantic_docs_match_automatic_governed_vectors() -> None:
    semantic = (ROOT / "docs" / "semantic-search.md").read_text(encoding="utf-8").casefold()
    capabilities = json.loads((ROOT / "docs" / "capabilities.json").read_text(encoding="utf-8"))

    assert "automatically" in semantic
    assert "hashing" in semantic
    assert "canonical" in semantic
    assert "does not automatically change agent recall" not in semantic
    assert capabilities["semantic_search"] == "automatic_derived_local_vector_sidecar"
    assert (
        capabilities["semantic_governance"]
        == "candidate_nomination_with_canonical_revalidation"
    )


def test_delegated_mode_guide_covers_the_operator_lifecycle() -> None:
    guide = (ROOT / "docs" / "delegated-context-provider.md").read_text(
        encoding="utf-8"
    )
    openclaw = (ROOT / "docs" / "openclaw-setup.md").read_text(encoding="utf-8")

    for section in (
        "## Choose the authority mode",
        "## Requirements",
        "## Complete request and return path",
        "## Inspect what happened",
        "## Failure behavior",
        "## Disable, remove, or rotate trust",
        "## Provider implementers",
    ):
        assert section in guide
    for command in (
        "atmem delegated register",
        "atmem delegated self-test",
        "atmem delegated enable",
        "atmem delegated doctor",
        "atmem delegated disable",
        "atmem delegated remove",
        "atmem blackbox verify",
    ):
        assert command in guide
    assert "Native AtMem retrieval remains the default" in guide
    assert "The provider is not bundled with AtMem" in guide
    assert "does not enable delegation" in guide
    assert "AtMem never performs native retrieval" in guide
    assert "Authorization alone is not delivery proof" in guide
    assert "Missing authenticated user" in guide
    assert "delegatedContext.userId" in openclaw
    assert "one exact `prependContext` segment" in openclaw


def test_public_product_namespace_is_atmem_only() -> None:
    legacy = "aetna" + "mem"
    roots = (
        ROOT / "atmem",
        ROOT / "docs",
        ROOT / "integrations" / "openclaw",
        ROOT / "tools",
        ROOT / "README.md",
        ROOT / "pyproject.toml",
    )
    for root in roots:
        paths = (root,) if root.is_file() else root.rglob("*")
        for path in paths:
            if "node_modules" in path.parts:
                continue
            if not path.is_file() or path.suffix.lower() not in {
                ".py",
                ".md",
                ".json",
                ".ts",
                ".mjs",
                ".toml",
                ".yml",
                ".yaml",
                ".html",
                ".css",
                ".js",
            }:
                continue
            assert legacy not in path.name.casefold(), path
            assert legacy not in path.read_text(errors="ignore").casefold(), path


def test_governed_task_state_adds_no_mandatory_dependency() -> None:
    """SC-010: the task plane must not drag in a model or framework SDK."""
    import sys

    try:
        import tomllib
    except ModuleNotFoundError:  # Python 3.10 reads TOML through tomli
        import tomli as tomllib

    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    required = pyproject["project"].get("dependencies") or []
    # numpy is a base dependency of built-in local semantic search; the task
    # plane must still never import it (checked below).
    forbidden = (
        "torch", "transformers", "sentence-transformers", "openai", "anthropic",
        "langchain", "langgraph", "pydantic-ai", "numpy", "requests", "httpx",
    )
    for name in required:
        lowered = name.lower()
        if lowered.startswith("numpy"):
            continue
        assert not any(lowered.startswith(row) for row in forbidden), name

    before = set(sys.modules)
    import atmem.task_state  # noqa: F401
    import atmem.task_state.context  # noqa: F401
    import atmem.task_state.guards  # noqa: F401
    import atmem.task_state.observability  # noqa: F401
    import atmem.task_state.policy  # noqa: F401
    import atmem.task_state.provenance  # noqa: F401
    import atmem.task_state.service  # noqa: F401

    newly = set(sys.modules) - before
    for name in forbidden + ("atbot", "onnxruntime", "tokenizers"):
        assert not any(row.split(".")[0] == name.replace("-", "_") for row in newly), (
            f"importing governed task state pulled in {name}"
        )


def test_governed_task_state_ships_no_third_party_research_artefacts() -> None:
    """SC-010: independently authored contracts, fixtures, and documentation."""
    branded = (
        "androidworld", "webarena", "osworld", "mind2web", "gaia benchmark",
        "swe-bench", "agentbench", "toolbench", "webshop",
    )
    targets = [
        *sorted((ROOT / "atmem" / "task_state").glob("*.py")),
        *sorted((ROOT / "tests" / "fixtures" / "task_state").glob("*.json")),
        ROOT / "atmem" / "contracts" / "task_state.py",
        ROOT / "docs" / "governed-task-state.md",
        *sorted((ROOT / "atmem" / "schemas" / "v1").glob("task-*.json")),
    ]
    for path in targets:
        text = path.read_text(encoding="utf-8").lower()
        for name in branded:
            assert name not in text, f"{path.name} references {name!r}"


def test_the_governed_task_state_document_states_its_boundaries() -> None:
    text = (ROOT / "docs" / "governed-task-state.md").read_text(encoding="utf-8")

    assert "## Boundaries" in text
    assert "Guard *enforcement* is unavailable" in text
    assert "not independent proof" in text
    assert "disabled by default" in text.lower()
    # The honest framing claim: containment is structural, not semantic.
    assert "contained structurally, not" in text
