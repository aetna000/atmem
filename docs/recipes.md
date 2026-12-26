# Recipes

Each recipe is a situation, with the setup on your own computer and the setup
through [atmem.ai](https://atmem.ai). Both keep the text of your memories on your
computer unless a recipe says otherwise. Every recipe starts with AtMem installed:

```bash
python -m pip install --upgrade atmem
```

| Situation | Recipe |
|---|---|
| Claude and Codex should know the same things | [One memory for all your agents](#one-memory-for-all-your-agents) |
| Work for one client must not reach another | [Keep clients apart](#keep-clients-apart) |
| "We fixed this last month. How?" | [Find what an earlier session did](#find-what-an-earlier-session-did) |
| The question needs counting or comparing | [Let an agent write its own searches](#let-an-agent-write-its-own-searches) |
| A laptop and a desktop | [The same memory on two computers](#the-same-memory-on-two-computers) |
| An agent should read but not change memory | [Limit what one agent may do](#limit-what-one-agent-may-do) |
| Agents repeat something false | [Find and stop a wrong memory](#find-and-stop-a-wrong-memory) |
| You are building an agent yourself | [Add memory to your own app](#add-memory-to-your-own-app) |

## One memory for all your agents

*You tell Claude Code you use pnpm. Tomorrow Codex should know it too.*

**On your computer**

```bash
atmem setup --local --agent claude
atmem setup --local --agent codex
```

Use `cursor`, `copilot`, `cowork`, `agy` or `grok` for other agents. Restart each
one. In Codex, type `/hooks` once and trust the AtMem hook.

**With atmem.ai**

1. Sign in and open **Home**.
2. Choose **Connect an agent**, pick the agent and run the command it shows.
3. Do the same for the second agent, in the same workspace.

**Check it.** Tell one agent "Remember that I use pnpm." In a new chat with the
other, ask "Which package manager do I use?" `atmem dashboard`, or **Activity** on
atmem.ai, shows both the save and the search.

## Keep clients apart

*You work for two clients. Nothing about one may turn up in the other's project.*

**On your computer**, give each client a workspace and use it only in that folder:

```bash
atmem setup --local --agent codex --new-workspace "Client A" --project ~/work/client-a
atmem setup --local --agent codex --new-workspace "Client B" --project ~/work/client-b
```

If you use [session history](session-history.md), also choose whose past chats each
workspace may search. Until you do, it sees none:

```bash
atmem history workspace add "Client A" --project ~/work/client-a
atmem history workspace add "Client B" --project ~/work/client-b
```

**With atmem.ai**, make a workspace for each client. In each one choose **Connect an
agent**, and add `--project ~/work/client-a` to the end of the command. The two
`atmem history workspace` commands are the same.

**Check it.** Save something in Client A's folder, then ask for it in Client B's. The
agent should not find it.

## Find what an earlier session did

*The deploy fails with an error you know you have seen before.*

```bash
atmem history enable claude codex
atmem history sync
atmem history workspace add "Shared memory" --all-projects
```

The last command is for agents connected with `atmem setup`; use your workspace's
name. For an agent without a workspace, run
`atmem history connect claude --apply` instead.

**With atmem.ai** the commands are the same: past chats stay on the computer where
they happened. **Activity** shows that an agent searched them and which entries it
opened, by ID and without the text.

**Check it.** Ask "How did we fix the deploy error last month?" The answer should
name the session and its date.

## Let an agent write its own searches

*"Which tests failed most often this month?" needs counting, not a list of hits.*

Set up the recipe above. The agent then has `query_history`, which runs its own
read-only SQL over past sessions and memories:

```sql
SELECT date(ts) AS day, count(*) AS failures
FROM turns
WHERE kind = 'tool_result' AND content LIKE '%FAILED tests/%'
GROUP BY day ORDER BY day
```

It can keep a query that works with `save_as` and run it again later. For a longer
job, the same query works in a script:

```bash
atmem history query "SELECT id, content FROM turns WHERE kind = 'prompt'" --jsonl
```

**With atmem.ai** the setup is the same, and **Activity** shows "Queried past chats".

**Check it.** Ask "Count my prompts per day this week with your own query." See
[Write your own searches](session-history.md#write-your-own-searches) for the tables.

## The same memory on two computers

*You start on the desktop and finish on the laptop.*

**On your own network**, the text never leaves it. On the computer that keeps the
memory:

```bash
atmem serve
```

In a second terminal there:

```bash
atmem serve invite claude-laptop
```

Run the command it prints on the laptop and restart the agent. The memory is
available while the first computer is on. See
[Memory on your network](network-memory.md).

**With atmem.ai**, open **Memory**, choose the workspace and select **Keep memory on
atmem.ai**. Then connect an agent on the laptop to the same workspace. This stores
an encrypted copy of the text on atmem.ai, and AtMem holds the key. Each computer
also keeps its own copy, so it works offline. See
[Memory on atmem.ai](hosted-memory.md).

**Check it.** Save on one computer and ask on the other.

## Limit what one agent may do

*A review bot should use your decisions but never change them.*

**On your computer**, run `atmem dashboard`, open **Agents** and set the agent to
**Can only read**, or **Off**. It applies to the agent's next request.

**With atmem.ai**, open **Access**, set **Shared memory** to **Can only read** for that
agent and select **Save access**. It applies within five minutes, or as soon as you
restart the agent. The same table sets what it may do with each connected source.

**Check it.** Ask that agent to remember something. AtMem refuses, and **Activity**
shows the refusal.

## Find and stop a wrong memory

*Two agents now say that payments go to an account you have never heard of.*

The commands run on the computer that keeps the memory, with or without atmem.ai:

```bash
atmem incident open --text "escrow account ending 4417" --contain
```

AtMem lists every memory and past chat with those words, every agent that received
them and what those agents wrote next. `--contain` holds all of it back from every
agent, and holds new entries that repeat it. If you already know the memory, use its
ID from **Activity**:

```bash
atmem show rec_…
atmem incident open --record rec_… --contain
```

If it was a false alarm, `atmem incident release INCIDENT_ID` puts everything back.

**Check it.** Ask an agent the same question again. The wrong answer should be gone.
See the [worked example](https://atmem.ai/use-cases/#field-service).

## Add memory to your own app

*Your support bot should remember what a customer said last week.*

```python
from atmem import Memory

memory = Memory()
memory.add("Prefers email over phone.", user_id="customer-118")

for hit in memory.search("How should we contact them?", user_id="customer-118")["results"]:
    print(hit["memory"])
```

Each `user_id` has separate memory. To keep whole conversations searchable too:

```python
memory.history.append("chat-118", [
    {"role": "user", "content": "My order 5521 arrived damaged."},
], host="helpdesk")
memory.history.search("broken parcel")
```

**With atmem.ai**, connect the app from **Agents and keys** to see its activity and
control its access.

**Check it.** Search with another `user_id`. You should get nothing.
