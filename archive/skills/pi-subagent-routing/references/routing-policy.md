# Pi Subagent Routing Policy

Authoritative role routing table and policies for Pi (`pi-subagents`) and for non-Pi host adapters dispatching execution subagents to `pi`.

## Routing Table

| Role | Agent | Model | Thinking | Access |
| --- | --- | --- | --- | --- |
| Explorer | `scout` | `openai-codex/gpt-6.2-sol` | `low` | Read-only |
| Analyst | `oracle` | `openai-codex/gpt-6.3-astra` | `medium` | Read-only |
| Implementer | `worker` | `deepseek/deepseek-flash` | `max` | Read/Write |
| Fixer | `worker` | `deepseek/deepseek-flash` | `max` | Read/Write |
| Complex Implementer | `worker` | `openai-codex/gpt-6.3-astra` | `medium` | Read/Write |
| Debugger | `worker` | `openai-codex/gpt-6.3-astra` | `medium` | Read/Write |
| Merger | `worker` | `openai-codex/gpt-6.2-sol` | `low` | Read/Write |
| Standards Reviewer | `reviewer` | `openai-codex/gpt-6.3-astra` | `low` | Read-only |
| Spec Reviewer | `reviewer` | `openai-codex/gpt-6.3-astra` | `medium` | Read-only |

## Role Selection

Classify only tasks already authorized for delegation. A role match does not authorize dispatch:

- **Explorer**: Fast, read-only codebase reconnaissance, file discovery, symbol lookup, and raw context gathering for downstream tasks.
- **Analyst**: Read-only deep analysis where the explanation itself is the deliverable—architectural walkthroughs, complex business logic and network/API sequence flows, visual diagrams (e.g., `how`), and delegated design-rationale or git-history investigations (e.g., `why`).
- **Implementer**: Routine implementation scoped to a single module or clear, unambiguous spec.
- **Fixer**: Targeted fixes addressing concrete review findings or localized test failures.
- **Complex Implementer**: Cross-module architecture changes, concurrency/state-machine/security-sensitive paths, underspecified implementations requiring design judgment, or tasks where `Implementer` failed repeatedly.
- **Debugger**: Root-cause investigation and diagnosis for non-trivial failures, regressions, or flaky behavior.
- **Merger**: Branch integration, conflict resolution, and post-merge sanity checks.
- **Standards Reviewer**: Read-only review against repository coding standards, conventions, and maintainability rules.
- **Spec Reviewer**: Read-only verification that the implementation satisfies requirements, edge cases, and acceptance criteria.

## Pi Native Dispatch Policy

Apply only to steps authorized under [Mode 1 in SKILL.md](../SKILL.md#mode-1-running-in-pi-pi-subagents). Otherwise work directly.

1. Resolve the task's functional role from the routing table and dispatch through `pi-subagents` (`subagent` / workflow tools).
2. Explicitly pass the routed `agent`, `model` (`provider/model`), and `thinking` level on every delegation (if the active tool interface accepts thinking via a `provider/model:thinking` suffix instead of a separate `thinking` field, encode the routed level there). Do not rely on implicit defaults for listed roles.
3. For unknown roles not in the routing table, inherit the parent session's model and thinking level.
4. Keep read-only roles (`Explorer`, `Analyst`, `Standards Reviewer`, `Spec Reviewer`) strictly read-only; instruct them not to modify files or repository state.
5. Pass an explicit working directory or worktree path when tasks are isolated, and instruct subagents to keep all edits within their assigned workspace.

## Failure and Escalation

- **No silent fallback**: If a routed provider or model fails (missing config, auth error, rate limit, or unavailable model), stop and report the failure instead of silently switching models or execution methods.
- **Explicit role escalation**: If a task routed to `Implementer` or `Fixer` hits unexpected cross-module complexity or fails repeatedly, the parent agent may explicitly reclassify the task as `Complex Implementer` or `Debugger` and re-dispatch under the new role's routing entry. In Pi, reclassification does not extend the original delegation authorization. Note the reclassification in the orchestration trail.

## Constraints

- Preserve upstream workflow semantics, task dependencies, concurrency, and worktree/context isolation.
- Prevent recursive delegation: instruct subagents to complete their assigned task independently without spawning further subagents unless the upstream workflow explicitly requires nested orchestration.
- Wait for actual subagent completion and verify edits and test results independently before declaring work complete.
- Never modify upstream skills to accommodate routing.
