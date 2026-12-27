# Install AtMem

You need no administrator, Python, `uv` or PowerShell. After installing, run
`atmem setup --local --agent claude` to use AtMem without an account, or copy the setup command
from your [atmem.ai account](https://atmem.ai/account/).

## Windows

Open Command Prompt. PowerShell works too: these commands run no scripts, so its "running
scripts is disabled on this system" setting does not matter.

```bat
curl.exe -fLO https://github.com/aetna000/atmem/releases/download/v2.9.5/atmem-setup-windows-x64.exe
```

Then run one of these:

| For | Command | Installed in |
| --- | --- | --- |
| You | `.\atmem-setup-windows-x64.exe /SILENT /CURRENTUSER` | `%LOCALAPPDATA%\Programs\AtMem` |
| This folder only | `.\atmem-setup-windows-x64.exe /SILENT /CURRENTUSER /HERE` | `.atmem-app` in the current folder |
| Everyone (administrator) | `.\atmem-setup-windows-x64.exe /SILENT /ALLUSERS` | `C:\Program Files\AtMem` |

Open a new terminal afterwards and type `atmem`. In a folder install, type
`.\.atmem-app\atmem.exe`; its memory stays in `.atmem-app\data`. You can also open the installer
and choose there. Remove AtMem in Windows Settings under Apps. That keeps your memory.

### If the installer is blocked

The installer has no publisher signature. If Windows shows "Windows protected your PC", choose **More
info**, then **Run anyway**, if your company allows it. If `.exe` files are blocked, use the
plain folder. It runs the Python Software Foundation's signed `python.exe`:

```bat
curl.exe -fLO https://github.com/aetna000/atmem/releases/download/v2.9.5/atmem-windows-x64.zip
mkdir .atmem-app
tar.exe -xf atmem-windows-x64.zip -C .atmem-app
.\.atmem-app\atmem.cmd --version
```

With Python 3.10 or newer you can use pip instead:

```bat
py -m venv .atmem-app
.\.atmem-app\Scripts\python.exe -m pip install atmem==2.9.5
.\.atmem-app\Scripts\python.exe -m atmem.cli --version
```

Every file has a `.sha256` file beside it on the release page. IT teams can install for everyone
with `/VERYSILENT /ALLUSERS`.

The first use downloads the search model (about 520 MB) from Hugging Face. If your network blocks
that, AtMem still works and searches by words until it can download it.

## Mac and Linux

```bash
curl -fsSL https://atmem.ai/install.sh | sh                          # for you
curl -fsSL https://atmem.ai/install.sh | sh -s -- --here             # this folder only
curl -fsSL https://atmem.ai/install.sh | sudo sh -s -- --everyone    # everyone
```

It uses your Python if it is 3.10 or newer. Otherwise it downloads one into AtMem's own folder.
To remove AtMem, delete `~/.atmem/app` and `~/.local/bin/atmem`, or `.atmem-app`. A folder
install keeps its memory in `.atmem-app/data`, so copy that first if you want it.

## Connect your agent

`atmem setup --agent NAME` adds AtMem to the agent's settings and keeps your other servers.

| Agent | NAME | One project or folder |
| --- | --- | --- |
| Claude Code | `claude` | yes |
| Claude Cowork | `cowork` | no; works in sessions that run on this computer |
| Codex | `codex` | yes |
| GitHub Copilot (CLI and VS Code) | `copilot` | yes |
| Antigravity | `agy` | yes |

The easiest way is **Connect an agent** at [atmem.ai](https://atmem.ai/account/). It shows the exact command, and that
computer makes its own key. There is no key to copy. The command works once, within an hour.

For another agent, `atmem setup` prints what to add. ChatGPT cannot reach your computer; it has [its own memory](https://atmem.ai/account/).

## Several workspaces on one computer

A workspace is one shared memory. You choose where an agent uses it:

| Use it in | Add to the setup command |
| --- | --- |
| All your projects | nothing |
| One project: a Git repository and every folder in it | `--project .` |
| One folder and the folders inside it, also part of a project | `--folder .` |
| Everyone on this computer | install with `--everyone`; each person then connects with a command of their own |

Go to that project or folder in the terminal first. You can do this for as many workspaces as you like: the closest one
is used, and only that one. A folder with its own workspace does not see the memory you use everywhere else.

Outside a Git repository, setup also adds an entry named `atmem-FOLDER-…` to the agent's own settings, which is how the
folders inside are covered. In Antigravity, open the folder itself.

## If an older AtMem still runs

Run `atmem status`. If another copy comes first in your terminal, it shows that copy's version and the command that
makes `atmem` start this one. The other copy stays on your computer.

An agent keeps the AtMem it was connected with. After changing copies, run `atmem setup` again for each agent and
restart it.

## Several computers

Agents on different computers can use the same workspace, also several of the same kind. On each computer, choose **Connect
an agent** at [atmem.ai](https://atmem.ai/account/) and run the two lines shown there. The first installs AtMem or updates
an old version. The second connects the agent under a name of its own, such as `claude-2`, which you can change.

Each computer keeps its own memory. To share the same memories, open **Shared memory** in your account and
choose one: keep it on atmem.ai, or [on a computer of your own](network-memory.md).

## Replace or revoke a key

Your memories belong to the workspace, not to the key. A new key keeps them.

1. At [atmem.ai](https://atmem.ai/account/), open **Agents and keys** and choose **Replace key** next to the agent.
2. On that agent's computer, run the two lines shown. It works for an old version and for a key you already revoked.
3. Restart the agent, then choose **Revoke the old key** on the same page.

If a key was exposed, you can revoke it first. The agent has no memory until step 2 is done; nothing is lost.

Revoking cannot be undone. Revoking a setup key also revokes every agent key made with it, so use one setup key for each
computer. A running agent can keep working for up to 5 minutes. After that it tells you that its key has ended, and
`atmem status` lists it.
