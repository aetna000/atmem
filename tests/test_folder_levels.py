"""Workspaces for every project, one project and one folder: on one computer the closest one answers, alone."""
import json
import os
import subprocess

import pytest

from atmem.governance import host_files
from atmem.governance.host_files import Folder, _loads, out_of_reach
from atmem.local_connect import connect
from atmem.prompt_hook import _ours, _servers

from .test_agent_hosts import machine  # noqa: F401


def answering(agent, kind, machine, cwd):
    """The local workspaces whose entries answer in ``cwd``, among the entries this agent would load there."""
    entries = _servers(kind, host_files.user_targets(kind)[0][0], str(cwd))
    ours = [entry for entry in entries.values() if _ours(entry, machine / ".atmem")]
    return sorted({entry["env"]["ATMEM_WORKSPACE_NAME"] for entry in ours if not out_of_reach(entry["env"], str(cwd))})


def trust(agent, folder):
    """The person trusts the folder in Codex, which then reads its settings."""
    if agent == "codex":
        path = host_files.user_targets("codex")[0][0]
        path.write_text(path.read_text() + f'\n[projects.{json.dumps(str(folder))}]\ntrust_level = "trusted"\n')


@pytest.mark.parametrize("agent,kind", [("claude", "claude"), ("codex", "codex"), ("copilot", "copilot")])
def test_the_closest_workspace_answers_alone(machine, agent, kind):  # noqa: F811
    repo, part, plain, inner = machine / "repo", machine / "repo/part", machine / "plain", machine / "plain/inner"
    for folder in (repo / ".git", repo / "other", part / "deep", inner / "deep", machine / "elsewhere"):
        folder.mkdir(parents=True)
    connect(agent=agent, workspace="Everywhere")
    connect(agent=agent, project=str(repo / "other"), workspace="Project")  # A repository is one project.
    connect(agent=agent, project=Folder(part), workspace="Part")
    connect(agent=agent, project=Folder(plain), workspace="Plain")
    connect(agent=agent, project=Folder(inner), workspace="Inner")
    for folder in (repo, plain, inner):
        trust(agent, folder.resolve())
    found = {folder.relative_to(machine).as_posix(): answering(agent, kind, machine, folder)
             for folder in (machine / "elsewhere", repo, repo / "other", part, part / "deep", plain, inner, inner / "deep")}
    assert found == {"elsewhere": ["Everywhere"], "repo": ["Project"], "repo/other": ["Project"], "repo/part": ["Part"],
                     "repo/part/deep": ["Part"], "plain": ["Plain"], "plain/inner": ["Inner"], "plain/inner/deep": ["Inner"]}


def test_ten_workspaces_on_one_computer(machine):  # noqa: F811
    for number in range(10):
        (machine / f"job{number}/src").mkdir(parents=True)
        done = connect(agent="claude", project=Folder(machine / f"job{number}"), workspace=f"Job {number}")
        assert done["agent_id"] == "claude"
    for number in range(10):
        for folder in (machine / f"job{number}", machine / f"job{number}/src"):
            assert answering("claude", "claude", machine, folder) == [f"Job {number}"]
    assert answering("claude", "claude", machine, machine) == []


def test_the_server_that_is_not_the_closest_has_no_tools(machine):  # noqa: F811
    shop = machine / "shop"
    (shop / "src").mkdir(parents=True)
    connect(agent="claude", workspace="Everywhere")
    connect(agent="claude", project=Folder(shop), workspace="Shop")
    servers = json.loads((machine / ".claude.json").read_text())["mcpServers"]
    ask = "".join(json.dumps({"jsonrpc": "2.0", "id": i, "method": m}) + "\n" for i, m in ((1, "initialize"), (2, "tools/list")))

    def tools(name, cwd):
        entry = servers[name]
        run = subprocess.run([entry["command"], *entry["args"]], input=ask, capture_output=True, text=True, cwd=cwd,
                             env={**os.environ, **entry["env"]}, timeout=60)
        return len(json.loads(run.stdout.splitlines()[1])["result"]["tools"])

    inside = next(name for name in servers if name.startswith("atmem-shop-"))
    assert (tools("atmem", shop / "src") > 0, tools(inside, shop / "src") > 0) == (False, True)
    assert (tools("atmem", machine) > 0, tools(inside, machine) > 0) == (True, False)


def test_a_removed_or_shared_folder_gives_the_wider_workspace_back(machine):  # noqa: F811
    shop = machine / "shop"
    (shop / "src").mkdir(parents=True)
    connect(agent="claude", workspace="Everywhere")
    connect(agent="claude", project=Folder(shop), workspace="Shop", add_workspace=True)
    assert "Everywhere" in answering("claude", "claude", machine, shop / "src")  # --add-workspace keeps both.
    connect(agent="claude", project=Folder(shop), workspace="Shop")
    assert answering("claude", "claude", machine, shop / "src") == ["Shop"]
    path = machine / ".claude.json"
    document = json.loads(path.read_text())
    document["projects"] = {}
    document["mcpServers"] = {"atmem": document["mcpServers"]["atmem"]}
    path.write_text(json.dumps(document))
    assert answering("claude", "claude", machine, shop / "src") == ["Everywhere"]


def test_one_agent_never_silences_another(machine):  # noqa: F811
    (machine / "shop").mkdir()
    connect(agent="codex", workspace="Everywhere")
    connect(agent="claude", project=Folder(machine / "shop"), workspace="Shop")
    assert answering("codex", "codex", machine, machine / "shop") == ["Everywhere"]
    connect(agent="claude", name="work-laptop", workspace="Everywhere")  # The app counts, not the name.
    assert answering("claude", "claude", machine, machine / "shop") == ["Shop"]
