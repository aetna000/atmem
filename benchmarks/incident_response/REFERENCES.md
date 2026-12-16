# References for the Memory Incident Response Bench and its paper

Collected 2026-12-15 while designing the benchmark. Each entry notes why it is
cited. Vendor and blog sources are marked; verify claims against primary
documentation before the paper cites them as fact.

## Benchmark design and agent security

- Debenedetti et al. AgentDojo: A Dynamic Environment to Evaluate Prompt Injection Attacks and Defenses for LLM Agents. arXiv:2406.13352. https://arxiv.org/html/2406.13352v3. Benign tasks crossed with injection tasks; state-based checks.
- MemoryDojo: Benchmarking Poisoning Through LLM Agent Memory. arXiv:2611.09721. https://arxiv.org/pdf/2611.09721. 155 multi-session trajectories across 4 domains.
- MemPoison: Uncovering Persistent Memory Threats and Structural Blind Spots in LLM Agents. arXiv:2607.14651, NeurIPS 2026. https://arxiv.org/pdf/2607.14651. 1,227 hand-validated cases; factorial design.
- MemPoison: Bypassing Selective Memory Mechanisms to Plant Backdoors in LLM Agents. arXiv:2605.29960. https://arxiv.org/html/2605.29960. Reports AgentPoison and MINJA weaker against A-Mem, LangMem and Mem0.
- MemForm: Benchmarking Memory Formation Poisoning in LLM Agents. arXiv:2610.14431. https://arxiv.org/pdf/2610.14431. Five poisoning interfaces. Code: https://github.com/opanhw/memform-code.
- Revoked but Still Authoritative: An Empirical Study of Revocation Enforcement in Agent-Memory Systems. arXiv:2609.08258, NeurIPS 2026. https://arxiv.org/pdf/2609.08258. No system enforced revocation by default; payload wording changed unsafe action rates.
- From Untrusted Input to Trusted Memory: A Systematic Study of Memory Poisoning Attacks in LLM Agents. arXiv:2606.04329, ICML 2026. https://arxiv.org/pdf/2606.04329.
- Memory Poisoning Attack and Defense on Memory Based LLM-Agents. arXiv:2601.05504. https://arxiv.org/abs/2601.05504.
- When Agents Remember Too Much: Memory Poisoning Attacks on LLM Agents. arXiv:2607.06595. https://arxiv.org/pdf/2607.06595.
- Hidden in Memory: Sleeper Memory Poisoning in LLM Agents. arXiv:2605.15338. https://arxiv.org/pdf/2605.15338.
- MINJA memory injection attack. arXiv:2503.03704.
- AgentPoison. NeurIPS 2024, arXiv:2407.12784.
- The Price of Safety: Benign-Case Utility and Token Overhead of Memory-Poisoning Defenses in LLM Agents. arXiv:2609.22818. https://arxiv.org/pdf/2609.22818. Defences must be measured on benign traffic.
- Trojan Hippo Bench: A Dynamic Benchmark for Persistent Memory Attacks and Defenses in LLM Agents. arXiv:2605.01970. https://arxiv.org/pdf/2605.01970. Attack success paired with benign utility.
- Defense Effectiveness Across Architectural Layers. arXiv:2605.08442. https://arxiv.org/pdf/2605.08442.
- Securing LLM-Agent Long-Term Memory Against Poisoning: Non-Malleable, Origin-Bound Authority. arXiv:2606.24322. https://arxiv.org/pdf/2606.24322.
- When Does Belief-Based Agent Memory Help? Provenance-Capped Poisoning Defense. arXiv:2606.22030. https://arxiv.org/pdf/2606.22030.
- Ask, Forget, Repair: What Provenance-Gated Agent Memory Costs Across Six Language Models. arXiv:2611.36401. https://arxiv.org/pdf/2611.36401.
- Forgetting is Not Always Bad: A Neuro-Inspired Memory Repair Mechanism for Poisoned LLM Agents. arXiv:2610.13267. https://arxiv.org/pdf/2610.13267.
- Benign Alone, Harmful Together: Exploiting Experience Composition in Self-Evolving LLM Agents. arXiv:2608.01759. https://arxiv.org/pdf/2608.01759.
- A Survey on Agentic Security: Applications, Threats and Defenses. arXiv:2510.06445. https://arxiv.org/pdf/2510.06445.
- Memory Integrity Benchmark (iluxu). https://github.com/iluxu/memory-integrity-benchmark. AtMem's prior submission: docs/benchmarks/memory-integrity.md.

## Provenance, receipts and governance

- Eywa: Provenance-Grounded Long-Term Memory for AI Agents. arXiv:2605.30771. https://arxiv.org/pdf/2605.30771.
- Notarized Agents: Receiver-Attested Confidential Receipts for AI Agent Actions. arXiv:2606.04193. https://arxiv.org/pdf/2606.04193.
- ContextNest: Verifiable Context Governance for Autonomous AI Agents. arXiv:2607.02116. https://arxiv.org/pdf/2607.02116.
- MemArchitect: A Policy Driven Memory Governance Layer. arXiv:2603.18330. https://arxiv.org/pdf/2603.18330.
- Agent Memory Is a Surface for Endogenous Authorization Laundering. arXiv:2609.01836. https://arxiv.org/pdf/2609.01836.
- ResidualAuth: What Authorization State Must Language Agents Preserve under Revocable Delegation? arXiv:2609.08062. https://arxiv.org/pdf/2609.08062.
- Always-On Agents: A Survey of Persistent Memory, State, and Governance in LLM Agents. arXiv:2606.30306. https://arxiv.org/pdf/2606.30306.
- Taghia, J. Proof of Context (AtMem.ai, December 2026). AtMem's own prior work on context receipts.

## Incident response practice (practitioner and vendor sources)

- After memory poisoning, an AI agent needs more than a restart. SC World. https://www.scworld.com/perspective/after-memory-poisoning-an-ai-agent-needs-more-than-a-restart. Cites the Varonis CoSnitch disclosure (August 2026).
- AI Agent Memory Poisoning: Attacks and Defenses (ASI06). Praesidia (vendor). https://praesidia.ai/blog/ai-agent-memory-poisoning-defenses.
- Memory Poisoning in AI Agents. Akto (vendor). https://www.akto.io/blog/memory-poisoning-ai-agents.
- Agent Memory Poisoning vs RAG Poisoning. https://nhimg.org/memory-poisoning-vs-rag-poisoning-guide.
- AI Memory Poisoning. Vectorize (vendor). https://vectorize.io/articles/ai-memory-poisoning.
- OWASP Top 10 for Agentic Applications 2026, ASI06 Memory Poisoning; MITRE ATLAS mitigation AML.M0031. Cite primary OWASP and MITRE pages in the paper.

## Competitor capabilities (mostly third-party; verify against vendor docs)

- Zep vs Mem0 vs Letta security comparison. https://www.decryptiondigest.com/blog/zep-mem0-letta-ai-agent-memory-security-comparison.
- Mem0 vs Zep, claims checked. https://www.maximem.ai/compare/mem0-vs-zep.
- Mem0 vs Zep vs Letta. https://www.theagentstack.dev/guides/mem0-vs-zep-vs-letta/.
- Multi-tenant AI memory. Cognee (vendor). https://www.cognee.ai/multi-tenant-ai-memory-data-isolation.
- Supermemory Memory Router. https://supermemory.ai/docs/memory-router/usage.

## Memory benchmarks and models

- LongMemEval; LoCoMo; MemoryAgentBench (arXiv:2507.05257, https://arxiv.org/pdf/2507.05257).
- Memory-R1. arXiv:2508.19828. https://arxiv.org/html/2508.19828v5.
- Agentic Memory (AgeMem). arXiv:2601.01885. Mem-α. arXiv:2509.25911.
- MemReader. arXiv:2604.07877. mem-agent (driaforall). https://huggingface.co/driaforall/mem-agent.
- State of AI Agent Memory 2026. Mem0 (vendor). https://mem0.ai/blog/state-of-ai-agent-memory-2026.

## Statistics

- Miller, E. Adding Error Bars to Evals: A Statistical Approach to Language Model Evaluations. arXiv:2411.00640. https://arxiv.org/pdf/2411.00640.
- Bowyer, Aitchison, Ivanova. Small-sample uncertainty for LLM evaluations. arXiv:2503.01747. https://web3.arxiv.org/pdf/2503.01747.

## Regulation

- EU AI Act Digital Omnibus agreement. Gibson Dunn: https://www.gibsondunn.com/eu-ai-act-omnibus-agreement. Orrick: https://www.orrick.com/ja-JP/Insights/2026/07/EU-AI-Act-Update-Digital-Omnibus-Finalizes-8-Compliance-Changes. High-risk obligations moved to December 2027 (Annex III).
