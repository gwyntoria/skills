---
name: delegate-pi
description: >
  Adapter for non-Pi host agents (such as Codex or Antigravity) to dispatch
  execution subagents to the local pi CLI using the Pi Subagent Routing Policy.
  Use only when running outside Pi and explicitly asked to delegate subagents
  or implementation execution to Pi. In Pi itself, use native pi-subagents
  directly instead of this skill.
---

# Delegate to Pi

Bridge non-Pi host agents (Codex, Antigravity, Claude Code) to the single-source-of-truth **Pi Subagent Routing Policy** by dispatching execution workers through [scripts/dispatch-pi.py](scripts/dispatch-pi.py).

## Execution Split

Before delegating any subagent task, classify its functional role:

| Target | Roles |
| --- | --- |
| Pi CLI via `dispatch-pi.py` | `Explorer`, `Implementer`, `Fixer`, `Complex Implementer`, `Debugger` |
| Host native subagent | `Analyst`, `Merger`, `Standards Reviewer`, `Spec Reviewer`, and any unknown role |

Role boundaries for Pi-dispatched workers:

- **Explorer**: Fast, read-only codebase reconnaissance, file discovery, symbol lookup, and raw context gathering (`--tools read,grep,find,ls`).
- **Implementer**: Routine implementation scoped to a single module or clear, unambiguous spec.
- **Fixer**: Targeted fixes addressing concrete review findings or localized test failures.
- **Complex Implementer**: Cross-module architecture changes, concurrency/state-machine/security-sensitive paths, underspecified design work, or tasks where `Implementer` failed repeatedly.
- **Debugger**: Root-cause investigation and diagnosis for non-trivial failures, regressions, or flaky behavior.

Do not hardcode or guess provider, model, or thinking values. [scripts/dispatch-pi.py](scripts/dispatch-pi.py) resolves them dynamically from the routing table in strict priority order:

1. `--routing-file <path>` (or `PI_ROUTING_FILE`)
2. Project-local `rules/pi-subagent-routing.md` or `docs/rules/pi-subagent-routing.md` (walking upward from `--workdir` to the git root)
3. Global Pi rules file `${PI_CODING_AGENT_DIR:-~/.pi/agent}/AGENTS.md`

If none of these contains a valid `Pi Subagent Routing Policy` table, the script exits nonzero—report the error and instruct the user to install `pi-subagent-routing` to Pi via `gwyn tool` or supply `--routing-file`.

## Dispatching a Task

Set `skill_dir` to the directory containing this `SKILL.md`.

### 1. Preflight (optional)

Inspect the resolved routing source and role table (runs offline without invoking `pi`):

```bash
python3 "$skill_dir/scripts/dispatch-pi.py" \
  --list-roles \
  --workdir "/abs/path/to/workspace"
```

### 2. Run a Pi worker

Pass the task prompt through stdin with a quoted heredoc (`--prompt-file -`) to avoid shell-quoting bugs. Always pass an explicit `--workdir` pointing to the task's repository or isolated worktree:

```bash
python3 "$skill_dir/scripts/dispatch-pi.py" \
  --role "Implementer" \
  --workdir "/abs/path/to/workspace" \
  --prompt-file - <<'TASK'
<Complete, self-contained task instructions, relevant files, constraints, and acceptance criteria>
TASK
```

The script invokes `pi -p --no-session --no-extensions --no-skills` with the routed `--provider`, `--model`, `--thinking`, role-appropriate `--tools`, and non-delegation system prompt. Because `--no-extensions` is always set, Pi workers cannot recursively spawn subagents.

### Sandbox and network note

- `--list-roles` and `--dry-run` run locally without network access.
- Actual `pi -p` execution requires outbound API access and read access to Pi's local auth/model config (`~/.pi/agent/`). In sandboxed host harnesses (Codex, Antigravity), run only the dispatch command itself with network/unsandboxed permission when the default sandbox blocks API calls.

### Overriding host-native roles

By default, `dispatch-pi.py` rejects `Analyst`, `Merger`, `Standards Reviewer`, and `Spec Reviewer` so they stay on the host agent's native subagent tool. Pass `--force` only when the user explicitly requests running one of those roles through Pi.

## Failure and Escalation

- **No silent fallback**: If `pi` is missing, the routing table is missing, or `pi` exits nonzero (auth error, rate limit, unavailable model), stop and report the stderr/exit status instead of silently switching models or falling back to native execution.
- **Explicit role escalation**: If an `Implementer` or `Fixer` task hits cross-module complexity or fails repeatedly, explicitly reclassify it as `Complex Implementer` or `Debugger` and re-dispatch through `dispatch-pi.py`. Note the reclassification in your report.

## Constraints

- Preserve upstream workflow semantics, task dependencies, concurrency, and worktree/context isolation.
- Confine worker edits to `--workdir` (`pi` has no built-in OS sandbox) and never edit the same files concurrently from the host and a Pi worker.
- Wait for actual process completion, inspect diffs, and verify changes and tests independently.
- Never modify upstream skills to accommodate routing.
