# DolphinBench: finishing real tasks from past chats

DolphinBench gives an agent months of a person's past messages, then a task such as "send Sarah the update". The agent
has to find what matters in those messages and act on it in the right app. A judge checks what it did.

AtMem 2.9.3 was compared with the log-search system published by hatchery.build, question by question, with the same
model for both: GPT-5.6 Luna at high effort.

| | AtMem 2.9.3 | hatchery.build |
|---|---:|---:|
| **120 held-out questions** | **108 (90.0%)** | 98 (81.7%) |
| 120 practice questions | **106 (88.3%)** | 96 (80.0%) |
| All 240 | **214 (89.2%)** | 194 (80.8%) |

On the held-out questions, 16 were solved only by AtMem and 6 only by hatchery.build (exact McNemar test, p = 0.052). Over
all 240 it was 31 and 11 (p = 0.003).

[Result of every question](past-chats-240.json) ·
[All runs, answers, tool calls and grades](https://huggingface.co/datasets/atmem/dolphinbench-past-chats-2.9.3)

## Method

- **Held-out questions.** 120 of the 480 questions set aside while 2.9.3 was built, 40 per persona, drawn at random. An
  earlier AtMem setup with different retrieval ran all 600 questions in 2026 (479 passed); those results were
  not used while building 2.9.3.
  The questions, the code and the judge were fixed before the run, which was made once. Four of the 120 had been
  answered the day before in a run that was stopped, never graded and not read. Without those four the result is 104 to
  94 of 116.
- **Practice questions.** 120 other questions, used while improving AtMem's history search and draft check. The practice
  score is from a slightly earlier build, whose draft check ignored fewer common words. A repeat run of that build also
  scored 106; earlier builds scored 98 and 93.
- **AtMem's setup.** Each persona's messages were loaded into session history. The agent was Codex CLI 0.172.0 with the
  benchmark's apps, AtMem's read-only MCP tools and the instructions `atmem history connect codex` writes, plus a short
  prompt to act as the user's assistant and complete the task in the apps.
- **hatchery.build's setup.** Its own agent and search, from its published run
  `dolphinbench_log_gpt-5.6-luna_high_20261124`, with the grades published there.
- **Judge.** The benchmark's graders with GPT-5.6 Sol at medium effort, through OpenRouter for the scores in the table.
- **Benchmark version.** `mem0ai/dolphinbench` at `81cb6f8405b40a9e76089cef650806a80af06ea2`. It has 600 questions; these
  results cover 240 of them.
