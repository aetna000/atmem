# Install AtMem

You need no administrator, Python, `uv` or PowerShell. After installing, run
`atmem setup --local --agent claude` to use AtMem without an account, or copy the setup command
from your [atmem.ai account](https://atmem.ai/account/).

## Windows

Open Command Prompt. PowerShell works too: these commands run no scripts, so its "running
scripts is disabled on this system" setting does not matter.

```bat
curl.exe -fLO https://github.com/aetna000/atmem/releases/download/v2.9.4b2/atmem-setup-windows-x64.exe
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
curl.exe -fLO https://github.com/aetna000/atmem/releases/download/v2.9.4b2/atmem-windows-x64.zip
mkdir .atmem-app
tar.exe -xf atmem-windows-x64.zip -C .atmem-app
.\.atmem-app\atmem.cmd --version
```

With Python 3.10 or newer you can use pip instead:

```bat
py -m venv .atmem-app
.\.atmem-app\Scripts\python.exe -m pip install atmem==2.9.4b2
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

| Agent | NAME | One project only |
| --- | --- | --- |
| Claude Code | `claude` | yes |
| Claude Cowork | `cowork` | no; works in sessions that run on this computer |
| Codex | `codex` | yes |
| GitHub Copilot (CLI and VS Code) | `copilot` | yes |
| Cursor | `cursor` | yes |
| Antigravity | `agy` | yes |
| Grok (Grok Build) | `grok` | yes |

For one project, open its folder and add `--project .`. Then open the agent in that folder
or in a folder inside it; it has this memory only there. (Cursor and Antigravity: open the folder
itself.) Outside a Git repository, setup also adds an entry named `atmem-FOLDER-…` to the agent's
own settings, which is how the folders inside are covered. Remove that entry if you delete the folder.
For another agent, `atmem setup` prints what to add. ChatGPT cannot reach your computer; it has [its own memory](https://atmem.ai/account/).

## If an older AtMem still runs

Run `atmem status`. If another copy comes first in your terminal, it shows that copy's version and the command that
makes `atmem` start this one. The other copy stays on your computer.

An agent keeps the AtMem it was connected with. After changing copies, run `atmem setup` again for each agent and
restart it.

## Several computers

Agents on different computers can use the same workspace. On each computer, create its own key at
[atmem.ai](https://atmem.ai/account/) with **Connect an agent**, then run the setup command shown there. Use
the same agent name, such as `claude`, on all of them: every computer still has its own key, which you can revoke
without stopping the others.

To see the computers as separate agents, give each its own name and say where the agent keeps its settings, for example
`--agent claude-laptop --host-config ~/.claude.json`.

Each computer keeps its own memory. To share the same memories, turn on **Keep memory on atmem.ai** in your account.

## Replace or revoke a key

1. At [atmem.ai](https://atmem.ai/account/), choose **Connect an agent** to create a new key.
2. On that computer, run the setup command with the same `--agent` name and paste the new key.
3. Restart the agent. Its settings and memories are kept.
4. Under **Agents and keys**, revoke the old key.

Revoking cannot be undone. Revoking a setup key also revokes every agent key made with it, so use one setup key for each
computer. A running agent can keep working for up to 5 minutes. After that it tells you that its key has ended, and
`atmem status` lists it.
