---
name: delegate-codex
description: >
  Delegate independent code reviews, implementation, refactoring,
  debugging, and technical verification to Codex via the local codex exec CLI.
  Use when the user explicitly requests Codex, or when independent
  verification or specialized implementation is beneficial.
---

# Codex Delegation

## Role

Act as the primary agent responsible for planning, orchestration,
integration, and final verification.

## Task Selection

Delegate to Codex when:

- The user explicitly requests Codex.
- Independent code review is needed.
- Complex implementation or refactoring can be isolated.
- A difficult bug requires an independent investigation.
- A second technical opinion would improve confidence.

Do not delegate trivial tasks unnecessarily.

## Run Codex from the shell

From the intended repository, replace the bracketed text with the task.
Keep the heredoc delimiter quoted so the shell passes the prompt literally.

```bash
root="$(git rev-parse --show-toplevel)" || exit 1
codex exec --model 6.3-astra -c model_reasoning_effort=medium -c approval_policy=never --ephemeral --cd "$root" --sandbox read-only - <<'TASK'
Perform this task directly without delegating.
[Objective, relevant files, constraints, acceptance criteria, and deliverables]
TASK
```

Default to `--sandbox read-only`. For authorized implementation work,
replace it with `--sandbox workspace-write`. Keep `-c approval_policy=never` and stop
if additional permissions are required. Never bypass the sandbox.

Check the exit status and use the final answer on stdout. On failure,
report the relevant error from stderr. Do not simulate a Codex response.

## Code Review Mode

Use `--sandbox read-only`.

Instruct Codex to:

- Inspect the relevant code and Git diff.
- Identify correctness, security, concurrency, and regression issues.
- Prioritize actionable findings over stylistic preferences.
- Report severity, file path, line number, evidence, and suggested fix.
- Never modify files.

Independently validate the findings before applying fixes.

## Implementation Mode

Use `--sandbox workspace-write`.

Instruct Codex to:

- Modify only files relevant to the delegated task.
- Preserve existing interfaces unless explicitly authorized.
- Follow project conventions and repository instructions.
- Run relevant tests when permitted.
- Report changed files, test results, and unresolved issues.

Never modify the same files concurrently with Codex.

After Codex completes, inspect the actual Git diff and verify
the implementation independently.

## Session Management

Each `--ephemeral` invocation starts a fresh session. For follow-ups,
include the relevant findings, current changes, and remaining task in the
new prompt.

Use a new read-only session for independent review of
code previously implemented by Codex.

## Safety and Failure Handling

- Never commit or push without user authorization.
- Never overwrite unrelated user changes.
- Never expand the task scope without authorization.
- If the CLI is unavailable, check `command -v codex` and `codex login status`.
- If Codex times out, inspect the workspace before retrying.
- Do not silently fall back to another agent.

## Final Reporting

Summarize:

- Tasks delegated to Codex.
- Findings or implementation results.
- Changes accepted or rejected and why.
- Verification and test results.
- Remaining issues.

## Collaboration Workflow

For non-trivial development tasks, follow this workflow:

1. Analyze requirements and design the implementation.
2. Implement the solution or delegate isolated tasks to Codex.
3. Invoke Codex for an independent read-only code review.
4. Evaluate the review findings independently.
5. Fix all confirmed issues.
6. Request a follow-up review if substantial fixes were made.
7. Run relevant tests and deliver the final result.

Do not wait for the user to explicitly request each step.

Do not report task completion before the review and
verification steps are finished.

Skip external review for trivial changes, documentation
updates, and formatting-only changes.

If Codex is unavailable, explicitly report the limitation.
