---
name: pi-subagent-routing
description: >
  Role-based subagent routing policy across deepseek and openai models.
  When running in Pi, always apply this skill for subagent delegations using
  native pi-subagents. When running in non-Pi host agents (such as Codex,
  Antigravity, or Claude Code), use only when explicitly asked to delegate
  subagents or implementation execution to Pi via the local pi CLI.
---

# Pi Subagent Routing

Single-source-of-truth subagent routing for both Pi (`pi-subagents`) and non-Pi host agents delegating execution work to `pi`.

Read [references/routing-policy.md](references/routing-policy.md) for the authoritative routing table, role selection criteria, escalation policy, and shared constraints. Never hardcode or guess provider, model, or thinking values outside that file.

## Mode 1: Running in Pi (`pi-subagents`)

Apply automatically for every subagent delegation in Pi:

1. Classify the task into one of the roles defined in [references/routing-policy.md](references/routing-policy.md) (`Explorer`, `Analyst`, `Implementer`, `Fixer`, `Complex Implementer`, `Debugger`, `Merger`, `Standards Reviewer`, `Spec Reviewer`).
2. Follow the **Pi Native Dispatch Policy** in [references/routing-policy.md](references/routing-policy.md) using `pi-subagents` directly for all listed roles.
3. For unknown roles not in the table, inherit the parent session's model and thinking level.
4. Do not invoke `scripts/dispatch-pi.py` from inside Pi.

## Mode 2: Running in Non-Pi Hosts (Codex, Antigravity, Claude Code)

Only activate this mode when the user explicitly requests delegating subagents or execution work to Pi. Otherwise keep using the host agent's native subagent mechanism.

### Execution split

| Target | Roles |
| --- | --- |
| Pi CLI via [scripts/dispatch-pi.py](scripts/dispatch-pi.py) | `Explorer`, `Implementer`, `Fixer` |
| Host native subagent | `Analyst`, `Complex Implementer`, `Debugger`, `Merger`, `Standards Reviewer`, `Spec Reviewer`, and any unknown role |

Use the **Role Selection** criteria in [references/routing-policy.md](references/routing-policy.md) to classify each task before dispatching.

### Dispatching a Pi worker

Set `skill_dir` to the directory containing this `SKILL.md`. [scripts/dispatch-pi.py](scripts/dispatch-pi.py) reads the bundled [references/routing-policy.md](references/routing-policy.md) directly—no external Pi rule installation is required.

1. Optional preflight (offline):

```bash
python3 "$skill_dir/scripts/dispatch-pi.py" --list-roles
```

1. Run a Pi execution worker using a quoted heredoc (`--prompt-file -`) and an explicit `--workdir` pointing to the repository or isolated worktree:

```bash
python3 "$skill_dir/scripts/dispatch-pi.py" \
  --role "Implementer" \
  --workdir "/abs/path/to/workspace" \
  --prompt-file - <<'TASK'
<Complete, self-contained task instructions, relevant files, constraints, and acceptance criteria>
TASK
```

The script invokes `pi -p --no-session --no-extensions --no-skills` with the routed `--provider`, `--model`, `--thinking`, role-appropriate `--tools` (`--tools read,grep,find,ls` for `Explorer`, default tools for write workers), and a non-delegation system prompt. Because `--no-extensions` is always set, Pi workers cannot recursively spawn subagents.

### Sandbox and network note

- `--list-roles` and `--dry-run` run locally without network access.
- Actual `pi -p` execution requires outbound API access and read access to Pi's local auth/model config (`~/.pi/agent/`). In sandboxed host harnesses, run only the dispatch command itself with network/unsandboxed permission when the default sandbox blocks API calls.

### Overriding host-native roles

By default, `dispatch-pi.py` rejects `Analyst`, `Complex Implementer`, `Debugger`, `Merger`, `Standards Reviewer`, and `Spec Reviewer` so they stay on the host agent's native subagent tool. Pass `--force` only when the user explicitly requests running one of those roles through Pi.

## Failure, Escalation, and Constraints

Apply the **Failure and Escalation** and **Constraints** sections of [references/routing-policy.md](references/routing-policy.md) in both modes:

- **No silent fallback**: On missing `pi`, auth errors, rate limits, or nonzero exits, stop and report the error instead of silently switching models or execution methods.
- **Explicit role escalation**: If an `Implementer` or `Fixer` task hits cross-module complexity or fails repeatedly, explicitly reclassify it as `Complex Implementer` or `Debugger` and re-dispatch according to the active mode (`pi-subagents` in Mode 1; host native subagent in Mode 2).
- Confine edits to the assigned workspace (`pi` has no built-in OS sandbox), never edit the same files concurrently from host and worker, verify diffs and tests independently, and never modify upstream skills.
