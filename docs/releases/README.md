# AtMem releases

Every AtMem release, newest first, and what each one does for you.

## At a glance

- **Dec 2026.** Your agents search past chats by meaning or with their own queries, and see only the projects you allow.
- **Dec 2026.** Your agent uses its memory without being told, and the dashboard shows it running.
- **Dec 2026.** Your agents can search their past sessions, recall is strongest out of the box, and memory is encrypted by default.
- **Dec 2026.** A bad memory can be pulled out of every agent in one go, and kept out.
- **Dec 2026.** You can see which agents were shown a memory.
- **Dec 2026.** Each agent gets its own key, and you decide what it can read and write.
- **Nov 2026.** AtMem scored 479/600 (79.8%) on [DolphinBench](https://atmem.ai/bench). Mem0 scored 424/600 (70.7%).
- **Oct 2026.** Coding agents can share what they learn about a project.
- **Sep 2026.** A private, encrypted record of what your agents did.
- **Aug 2026.** Works with any agent, not only OpenClaw.
- **Aug 2026.** First stable release under the AtMem name.

## Releases

### [2.9.6b2](v2.9.6b2.md) · Beta candidate

Opt in to local memory subscriptions or a distributed PostgreSQL broker. Existing installations start in Classic mode.

### [2.9.6b1](v2.9.6b1.md) · Beta

Share exact records with named agents and groups. Track confirmation and retry deliveries.

### [2.9.5](v2.9.5.md) · 2026-12-27

When you hold a wrong memory, its correction is saved and found. A held save says so, and one command shows it again.

### [2.9.4](v2.9.4.md) · 2026-12-27

Your agents follow a change you made in another chat, on Windows too. Shared memory can be read-only for an agent, and
one command finds a poisoned memory everywhere.

### [2.9.3](v2.9.3.md) · 2026-12-24

- Agents write their own read-only searches over past sessions and memories.
- Past chats are searched by meaning, and limited per workspace.
- The write freeze holds shortened repeats of a blocked memory.
- Recipes for eight common situations.

### [2.9.2](v2.9.2.md) · 2026-12-24

- The `code`, `encrypted` and `chatgpt` extras install on Python 3.15.
- Clearer documentation, checked against the code.

### [2.9.1](v2.9.1.md) · 2026-12-23

- Your agents get your current memory with each message, also in chats that are already open: Claude Code, Codex, GitHub Copilot and Antigravity.
- Connect GitHub Copilot, Claude Cowork, Antigravity and Grok with one command, as you already could Claude Code, Codex and Cursor.
- A Windows installer that needs no administrator, Python or PowerShell, and one line for Mac and Linux.
- See, correct or forget any memory by its ID. Use AtMem with or without atmem.ai.
- Workspace memory is encrypted.

### [2.9.0](v2.9.0.md) · 2026-12-21

- Your coding agents can search their past sessions: Claude Code, Codex, Gemini CLI, Antigravity, GitHub Copilot and Cursor.
- Better recall out of the box. A built-in model, no API key, nothing leaves your computer. It finds the right past session first 90.5% of the time; Mem0 86.7% with the same model.
- Search is about 20 times faster.
- Your memory is encrypted on disk by default.
- `atmem discover` shows what your agents remember, where it is stored and who shares it.
- Every release now has to pass recall, speed and poisoning checks.

### [2.8.0](v2.8.0.md) · 2026-12-19

- Using Mem0? Change one import line and your code works.
- Things you tell it are always saved now, not quietly skipped.
- It finds a memory even when you ask in different words.
- Smaller install. AtBot, AtFlows, OpenClaw and Hermes are now optional.
- Works fully on Windows, Mac and Linux.

### [2.7.0](v2.7.0.md) · 2026-12-17

- Stops agents from writing a bad memory back after you've pulled it out.
- Corrections and unrelated notes are still saved as normal.

### [2.6.0](v2.6.0.md) · 2026-12-16

- Found a bad memory? One command shows which agents saw it and which notes repeat it.
- One more command hides all of those from every agent. Nothing is deleted, and you can undo it.
- Memories can now record where they came from.

### [2.5.0](v2.5.0.md) · 2026-12-06

- You can now see which agents were shown a memory. AtMem keeps a signed record each time, called a Context Receipt.
- You can follow a wrong memory to the notes written after it, and hide them while you check.
- [2.5.1](v2.5.1.md) (2026-12-08) fixed the LangChain and Pydantic AI quick starts and added a Claude Code plugin.

### [2.4.0](v2.4.0.md) · 2026-12-02

- Give each agent its own access to your shared knowledge, through one gateway.
- You choose what each agent can read and what it can write.
- Works with your own databases and search, and with Mem0 and Supermemory.

### [2.3.19](v2.3.19.md) · 2026-12-02

- Setup now tells you what it is doing while it runs.
- If you hit your workspace limit, it lists the workspaces you can reuse.

### [2.3.18](v2.3.18.md) · 2026-11-30

- One key and one command set up an agent, ready to use.
- Accented letters and other non-English text are now saved correctly on Windows.
- AtMem is listed in the official MCP Registry.

### [2.3.17](v2.3.17.md) · 2026-11-30

- Connect an agent to shared memory with one command.
- Give each agent its own key and its own rules (opt-in).
- AtFlows is no longer installed by default.

### [2.3.16](v2.3.16.md) · 2026-11-28

- One agent can hand its findings to another.
- The second agent checks the source is still current before using it.

### [2.3.15](v2.3.15.md) · 2026-11-18

- Agents can search your documents and get back the exact passage, with its source.
- You can see what an agent tried to do and whether it worked.

### [2.3.13](v2.3.13.md) · 2026-11-06

- A fresh look for the dashboard, which now opens in light mode.
- [2.3.14](v2.3.14.md) (2026-11-08) added the pink AtMem.ai colours.

### [2.3.12](v2.3.12.md) · 2026-11-05

- Safer handling of private files on Windows in AtFlows.
- Replaces [2.3.11](v2.3.11.md), which was never published.

### [2.3.10](v2.3.10.md) · 2026-10-23

- Agents can look up a memory and get the original quote and its source (opt-in).
- You can limit how much an agent may look up, and take that access away.

### [2.3.9](v2.3.9.md) · 2026-10-20

- Coding agents can share what they learn about a project (optional add-on).
- They can look up earlier decisions and what happened when commands were run.
- You can move a project's memory to another copy of the code.

### [2.3.8](v2.3.8.md) · 2026-10-09

- One command connects Hermes, and one command undoes it.
- AtMem now tells the agent when it does not have enough to answer.

### [2.3.7](v2.3.7.md) · 2026-09-25

- LangGraph apps can pick up where they left off after a restart.
- If AtMem can't tell whether an action already ran, it asks you first.
- Easier local setup, and steadier on Windows.

### [2.3.6](v2.3.6.md) · 2026-09-23

- Memories that contain passwords or keys are refused.
- A note built from a suspect memory is marked suspect too.
- Saved how-to steps need a reviewer's approval first.

### [2.3.5](v2.3.5.md) · 2026-09-20

- One command starts everything and shows you where each dashboard is.
- [2.3.4](v2.3.4.md) (2026-09-20) let one login work for both dashboards.

### [2.3.3](v2.3.3.md) · 2026-09-17

- Finding a memory takes less work.
- Fixed a mix-up where a relative's age could be used as your own.
- The session list fits narrow screens.

### [2.3.2](v2.3.2.md) · 2026-09-13

- AtMem keeps a private, encrypted record of what your agents saw, said and did.
- Four user roles decide who can view it and who can export it.
- Everything lives in one folder that you can back up, move and restore.
- [2.3.0](v2.3.0.md) and [2.3.1](v2.3.1.md) were never published. Use 2.3.2.

### [2.2.6](v2.2.6.md) · 2026-09-09

- A tidy-up release that makes the 2.2.6 test versions the stable one.
- Tool results now show up in the record of each agent run.

### [2.2.0](v2.2.0.md) · 2026-08-31

- AtMem can pick out facts from conversations on its own, using a model you choose.
- Search now finds memories by meaning, not only by matching words.
- Works with Pydantic AI and LangChain/LangGraph.
- [2.2.1](v2.2.1.md), [2.2.3](v2.2.3.md), [2.2.4](v2.2.4.md) and [2.2.5](v2.2.5.md) fixed upgrade problems and stopped AtMem from changing your other packages. [2.2.2](v2.2.2.md) was never published.

### [2.1.0](v2.1.0.md) · 2026-08-16

- Works with any agent, not only OpenClaw.
- Agents can share one memory space or each keep their own.
- You can watch first and switch AtMem on only when you are ready.

### [2.0.0](v2.0.0.md) · 2026-08-15

- A clearer record of each agent run, and whether it finished properly.
- The dashboard shows what needs your attention first.
- [2.0.1](v2.0.1.md) (2026-08-15) explains each run in plain language and lets you search past runs.

### [1.0.0](v1.0.0.md) · 2026-08-12

- First stable release under the AtMem name.
- Memory for your agents, stored on your own machine.
- A dashboard to search, review and check what your agents remember.
