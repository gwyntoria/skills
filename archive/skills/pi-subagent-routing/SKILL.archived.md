---
name: pi-subagent-routing
description: >
  In Pi, route subagents by role only after the user, applicable instructions,
  or another active skill has authorized delegation. This skill never authorizes
  delegation. When running in non-Pi host agents (such as Codex,
  Antigravity, or Claude Code), use only when explicitly asked to delegate
  subagents or implementation execution to Pi via the local pi CLI.
disable-model-invocation: true
---

# Pi Subagent Routing

Use [references/routing-policy.md](references/routing-policy.md) as the sole source of provider, model, and thinking values once delegation is authorized.

## Mode 1: Running in Pi (`pi-subagents`)

Work directly by default. Before reading the routing table or enabling subagent tools, check authorization for the current step. If the user forbids delegation, skip routing even when another skill requires it.

Route only when one of these applies:

- The user explicitly requests delegation or applicable user/project instructions explicitly authorize it.
- Another active skill requires subagents for this step and any stated conditions are met. Apply the same rule to explicitly invoked and automatically matched skills. A suggestion or description of available capabilities is insufficient.

Otherwise continue directly. Loading this skill, matching a role, task complexity, and potential parallel speedups grant no authority to delegate.

For authorized steps, read [references/routing-policy.md](references/routing-policy.md), select the role, and follow **Pi Native Dispatch Policy** using `pi-subagents`. Stay within the authorized tasks and worker count, including on re-dispatch. Never invoke `scripts/dispatch-pi.py` inside Pi.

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
