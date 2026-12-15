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

Use the following command template:

```bash
codex exec \
  -C "$WORKDIR" \
  -c 'model_provider="deepseek"' \
  -c "model_catalog_json=\"$CATALOG_PATH\"" \
  -m "$MODEL" \
  -c "model_reasoning_effort=\"$EFFORT\"" \
  --sandbox workspace-write \
  --json \
  "$TASK_PROMPT"
```

Resolve all variables before execution.
Use absolute paths for the model catalog.

## Constraints

- Preserve upstream workflow semantics.
- Preserve task dependencies and concurrency.
- Preserve worktree and context isolation.
- External workers must not recursively delegate.
- Wait for actual process completion.
- Verify changes and test results independently.
- Report failures instead of silently changing models.
- Never modify upstream skills.
