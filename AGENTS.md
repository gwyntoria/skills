# Project Agent Rules

This repo mainly contains personal rules and skills used by agents, as well as some common scripts.

## Version Number

Update version number in `scripts/gwyn-tool/version.yaml` after modifying codes in `scripts/gwyn.sh` or `scripts/gwyn-tool`. Only `patch` can be modified by agents.

## Testing

Run tests inline or in a temporary directory outside the repository. Keep new test code, fixtures, and test output out of repository files.

## Pi delegation

Only consult and follow [the pi delegation policy](rules/pi-delegation.md) when the user explicitly requests using `pi` for subagent execution. Otherwise, delegate with the host agent's default subagent mechanism without loading that policy.

## Agent skills

### Issue tracker

Issues and PRDs are tracked in this repo's GitHub Issues. See `docs/agents/issue-tracker.md`.

### Triage labels

Triage uses the five default canonical labels. See `docs/agents/triage-labels.md`.

### Domain docs

For domain terminology, start at `GLOSSARY-MAP.md`. See `docs/agents/domain.md` for glossary and ADR conventions.
