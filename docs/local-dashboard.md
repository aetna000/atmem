# Local dashboard

See and control your agents' memory on your own computer. You need no atmem.ai account, and nothing
is sent to atmem.ai.

```bash
python -m pip install --upgrade atmem
atmem setup --local --agent claude    # or codex, cursor, copilot, cowork, agy, grok
atmem dashboard
```

You can also skip the setup command and connect agents from the dashboard's **Agents** tab. Restart
the agent afterwards. In Codex, type `/hooks` once and trust the AtMem hook.

| Tab | What it is for |
|---|---|
| Activity | What each agent saved, searched for and received, with the text and the memory ID |
| Memories | Every memory on this computer. Open one to see who used it, and to correct, block or forget it |
| Agents | Connect an agent, and choose what each one may do |

## What each agent may do

| Setting | Effect |
|---|---|
| Can read and save | The default |
| Can only read | The agent can search memory. Saving, changing and forgetting are refused |
| Off | The agent gets no memory and cannot save any |

A change applies to the agent's next request; no restart is needed. It is a setting for agents that
use AtMem as intended. A program running under your own user account could still read your files.

Agents on other computers that joined with `atmem serve` are listed there too, and you can remove
their access.

## Separate memories

Agents connected with `--local` share one memory. For a separate one, give it a name:

```bash
atmem setup --local --agent codex --new-workspace "Client work"
```

`--project .` and `--add-workspace` work as they do with atmem.ai.

## Agents connected to atmem.ai

They appear in the local dashboard as well, with the same memory IDs. atmem.ai adds a view across
several computers and people. It shows IDs and activity, never the text.

## Who can open it

The page is served only to this computer, and only through the link the command prints. The link
stops working when you stop the command. If you use the
[Memory Console](control-plane.md), `atmem dashboard` opens that, with this page under **Your agents**.
