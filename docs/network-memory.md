# Memory on your network

One computer keeps the memory. Agents on your other computers use it over your own
network. The text never goes to atmem.ai.

## Set it up

On the computer that keeps the memory, after `atmem setup`:

```bash
atmem serve
```

In another terminal on that computer, invite each agent by name:

```bash
atmem serve invite claude-laptop
```

It prints one command. Run it on the other computer, where AtMem is installed, then
restart the agent there. The code works once, within one hour.

For Codex, use `--agent codex` in that command. If the printed address is not the one
your other computers use, add `--address` to the invite.

## Manage it

| You want | Do this |
| --- | --- |
| See who can connect | `atmem serve agents` |
| Stop one agent, at once | `atmem serve revoke claude-laptop` |
| Read, correct or forget a memory | `atmem show`, `atmem edit`, `atmem forget` on the memory computer |
| Share one of several workspaces | `atmem serve --workspace ID` |

## See these agents in Activity on atmem.ai

First connect the agent on the other computer to the **same workspace** with **Connect
an agent** on atmem.ai, then run `atmem join`. Running the atmem.ai setup command again
later points the agent back at its own computer's memory.

## What protects it

- Traffic is encrypted. An agent checks that it reached the exact computer it joined
  before it sends its key or any text.
- Every agent has its own key. The memory computer keeps only hashes of them.
- Connections from outside private networks are refused. A private VPN such as
  Tailscale counts as private. Do not forward the port to the internet.
- Agents on the network can save, search, correct and forget memories. They cannot
  reach past chats, files, or atmem.ai administration on the memory computer.
- An atmem.ai access rule is checked by the agent's own computer. To shut an agent out
  for certain, revoke it on the memory computer.

The memory is unavailable while that computer is off or `atmem serve` is not running.
Do not put the memory file itself on a shared drive: several computers writing to it
can damage it.
