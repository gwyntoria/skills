# Agent Routing Policy

## Routing Table

| Role | Provider | Model | Reasoning | Execution |
| --- | --- | --- | --- | --- |
| Explorer | DeepSeek | deepseek-flash | high | CLI |
| Implementer | DeepSeek | deepseek-flash | max | CLI |
| Complex Implementer | DeepSeek | deepseek-flash | max | CLI |
| Debugger | DeepSeek | deepseek-flash | max | CLI |
| Fixer | DeepSeek | deepseek-flash | max | CLI |
| Merger | OpenAI | Inherited | Inherited | Native |
| Standards Reviewer | OpenAI | Inherited | Inherited | Native |
| Spec Reviewer | OpenAI | Inherited | Inherited | Native |

## Execution Policy

Before delegating a task, resolve its functional
role using the routing table.

- Native: use Codex's native subagent tools.
- CLI: invoke codex exec directly through the shell.
- Unknown roles: default to Native.

## CLI Execution

Before invoking the CLI, resolve the following variables:

- `WORKDIR`: Absolute path to the assigned task workspace or worktree.
- `MODEL`: Model specified by the routing table.
- `EFFORT`: Reasoning level specified by the routing table.
- `TASK_PROMPT`: Complete, self-contained task instructions.

Set these variables explicitly in the same shell invocation.
Never assume they exist in the environment.
Require `DEEPSEEK_API_KEY` to be present in the environment.

```bash
codex exec \
  -C "${WORKDIR:?}" \
  -c 'model_provider="deepseek"' \
  -c "model_catalog_json=\"$HOME/.codex/models/deepseek.json\"" \
  -m "${MODEL:?}" \
  -c "model_reasoning_effort=\"${EFFORT:?}\"" \
  --sandbox workspace-write \
  --json \
  "${TASK_PROMPT:?}"
```

## Constraints

- Preserve upstream workflow semantics.
- Preserve task dependencies and concurrency.
- Preserve worktree and context isolation.
- External workers must not recursively delegate.
- Wait for actual process completion.
- Verify changes and test results independently.
- Report failures instead of silently changing models.
- Never modify upstream skills.
