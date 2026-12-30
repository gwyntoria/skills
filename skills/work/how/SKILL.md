---
name: how
description: "Use for \"how does X work\", code walkthroughs before changing something, and placement / ownership / layering questions (\"where should this live\", \"which package owns this\", \"is this the right layer\"). Explains subsystem architecture, runtime flow, and mental models visually. Use why for motivation."
disable-model-invocation: true
---

# How

Explore the codebase to answer "how does X work?" questions visually and concisely.

If the scope is ambiguous, state your interpretation and explore. The user can redirect.

## 1. Explain

Spawn one read-only analysis subagent capable of deep architectural reasoning to investigate and explain in a single pass. Give it the user's question, any relevant context from the current conversation, and this brief:

> You are writing an architectural explanation for a senior engineer. Explore the codebase and write an explanation that a senior engineer unfamiliar with this area could read and walk away with a solid mental model—clear enough to start working in it confidently. You have read-only access to the codebase.
>
> Start directly with the explanation, keep prose brief, and place each visual beside the short text it supports. Pick the smallest view that makes each point clear, keeping only the calls, files, props, states, and boundaries needed to answer the question:
>
> - Multi-step flows with intermediate decisions, branches, or fallback paths → fenced `mermaid` `flowchart` marking decision conditions and branch outcomes
> - Cross-module, service, thread, or async interaction order → fenced `mermaid` `sequenceDiagram`
> - State transitions or data-transformation stages → fenced `mermaid` (`stateDiagram-v2` or `flowchart`)
> - Algorithms or dense branching logic → `text` pseudocode
> - Straight-line runtime control flow → `text` call tree
> - UI structure, state, and module boundaries → `tsx` / component tree with file or package locations
> - File responsibility or directory ownership → `text` shallow file tree with inline role notes
> - Ownership-sensitive code or a complete shape where omission would obscure order → focused code block
>
> One or two focused visuals usually beat an exhaustive set.

## 2. Present

Present the subagent's output. Light edits for clarity or context from the conversation are fine. Preserve its substance and structure.
