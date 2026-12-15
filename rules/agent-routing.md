# Agent Routing Policy

## Routing Table

| Role | Provider | Model | Reasoning | Execution | Tools |
| --- | --- | --- | --- | --- | --- |
| Explorer | deepseek | deepseek-flash | high | CLI | `read,grep,find,ls` |
| Implementer | deepseek | deepseek-flash | max | CLI | Default |
| Complex Implementer | deepseek | deepseek-flash | max | CLI | Default |
| Debugger | deepseek | deepseek-flash | max | CLI | Default |
| Fixer | deepseek | deepseek-flash | max | CLI | Default |
| Merger | Inherited | Inherited | Inherited | Native | Inherited |
| Standards Reviewer | Inherited | Inherited | Inherited | Native | Inherited |
| Spec Reviewer | Inherited | Inherited | Inherited | Native | Inherited |

## Execution Policy

Before delegating a task, resolve its functional role using the routing table.

- Native: use the host agent's native subagent tools.
- CLI: invoke `pi` directly through the shell in non-interactive print mode.
- Unknown roles: default to Native.

## CLI Execution

Before invoking `pi`, verify that `pi` is available and that the routed `PROVIDER` and `MODEL` are configured in `pi` (authentication is handled by `pi`'s own configuration).

Resolve the following variables explicitly in the same shell invocation and never assume they exist in the environment:

- `WORKDIR`: Absolute path to the assigned task workspace or worktree.
- `PROVIDER`: Provider ID specified by the routing table.
- `MODEL`: Model ID specified by the routing table.
- `EFFORT`: Reasoning level specified by the routing table.
- `TASK_PROMPT`: Complete, self-contained task instructions.

For roles with `Tools` set to `Default` (`Implementer`, `Complex Implementer`, `Debugger`, `Fixer`):

```bash
(
  cd "${WORKDIR:?}" &&
  pi \
    -p \
    --no-session \
    --no-extensions \
    --no-skills \
    --provider "${PROVIDER:?}" \
    --model "${MODEL:?}" \
    --thinking "${EFFORT:?}" \
    --append-system-prompt "Complete the assigned task independently. Do not delegate to other agents. Keep all file modifications within the current working directory." \
    "${TASK_PROMPT:?}"
)
```

For `Explorer` (read-only), add `--tools read,grep,find,ls`:

```bash
(
  cd "${WORKDIR:?}" &&
  pi \
    -p \
    --no-session \
    --no-extensions \
    --no-skills \
    --tools read,grep,find,ls \
    --provider "${PROVIDER:?}" \
    --model "${MODEL:?}" \
    --thinking "${EFFORT:?}" \
    --append-system-prompt "Complete the assigned task independently. Do not delegate to other agents." \
    "${TASK_PROMPT:?}"
)
```

## Constraints

- Preserve upstream workflow semantics.
- Preserve task dependencies and concurrency.
- Preserve worktree and context isolation.
- Confine CLI worker edits to `WORKDIR` (`pi` has no built-in OS sandbox).
- External workers must not recursively delegate.
- Wait for actual process completion.
- Verify changes and test results independently.
- Report failures instead of silently changing models or falling back to another execution method.
- Never modify upstream skills.
