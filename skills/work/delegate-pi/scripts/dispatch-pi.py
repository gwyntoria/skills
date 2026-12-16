#!/usr/bin/env python3
"""Resolve Pi subagent routing rules and dispatch execution roles via `pi -p`."""

from __future__ import annotations

import os
import re
import sys
import shlex
import shutil
import argparse
import subprocess
import dataclasses
from pathlib import Path


POLICY_HEADING = "pi subagent routing policy"
TABLE_HEADING = "routing table"
REQUIRED_COLUMNS = ("role", "agent", "model", "thinking", "access")
CLI_EXECUTION_ROLES = frozenset(
    {
        "explorer",
        "implementer",
        "fixer",
        "complex implementer",
        "debugger",
    }
)
READ_ONLY_PROMPT = (
    "Complete the assigned task independently. "
    "Do not delegate to other agents. "
    "Do not modify files or repository state."
)
WORKSPACE_WRITE_PROMPT = (
    "Complete the assigned task independently. "
    "Do not delegate to other agents. "
    "Keep all file modifications within the current working directory."
)

HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
FENCE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})(.*)$")
SEPARATOR_CELL_RE = re.compile(r"^:?-{3,}:?$")


class RoutingError(Exception):
    """Raised when routing configuration or arguments are invalid."""


@dataclasses.dataclass(frozen=True)
class RouteEntry:
    role: str
    agent: str
    provider: str
    model: str
    thinking: str
    access: str

    @property
    def is_cli_role(self) -> bool:
        return self.role.lower() in CLI_EXECUTION_ROLES

    @property
    def is_read_only(self) -> bool:
        return self.access.lower() == "read-only"


def strip_cell(value: str) -> str:
    text = value.strip()
    if len(text) >= 2 and text[0] == "`" and text[-1] == "`":
        text = text[1:-1].strip()
    return text


def split_table_row(line: str) -> list[str] | None:
    stripped = line.strip()
    if not stripped.startswith("|") or stripped.count("|") < 2:
        return None
    inner = stripped[1:-1] if stripped.endswith("|") else stripped[1:]
    return [strip_cell(cell) for cell in inner.split("|")]


def is_separator_row(cells: list[str]) -> bool:
    return bool(cells) and all(SEPARATOR_CELL_RE.match(cell) for cell in cells)


def parse_model_spec(spec: str, role: str) -> tuple[str, str]:
    if "/" not in spec:
        raise RoutingError(
            f"Invalid model '{spec}' for role '{role}': expected provider/model"
        )
    provider, model = spec.split("/", 1)
    if not provider or not model:
        raise RoutingError(
            f"Invalid model '{spec}' for role '{role}': expected provider/model"
        )
    return provider, model


def parse_table_rows(lines: list[str], start: int) -> list[RouteEntry]:
    index = start
    while index < len(lines) and not lines[index].strip():
        index += 1
    if index + 1 >= len(lines):
        return []

    headers = split_table_row(lines[index])
    separator = split_table_row(lines[index + 1])
    if not headers or not separator or not is_separator_row(separator):
        return []

    column_map = {name.lower(): pos for pos, name in enumerate(headers)}
    missing = [col for col in REQUIRED_COLUMNS if col not in column_map]
    if missing:
        raise RoutingError(
            f"Routing table is missing required columns: {', '.join(missing)}"
        )

    entries: list[RouteEntry] = []
    for line in lines[index + 2 :]:
        cells = split_table_row(line)
        if not cells:
            break
        if len(cells) < len(headers):
            continue
        role = cells[column_map["role"]]
        agent = cells[column_map["agent"]]
        model_spec = cells[column_map["model"]]
        thinking = cells[column_map["thinking"]]
        access = cells[column_map["access"]]
        if not role:
            continue
        provider, model = parse_model_spec(model_spec, role)
        entries.append(
            RouteEntry(
                role=role,
                agent=agent,
                provider=provider,
                model=model,
                thinking=thinking,
                access=access,
            )
        )
    return entries


def iter_headings(lines: list[str]) -> list[tuple[int, int, str]]:
    headings: list[tuple[int, int, str]] = []
    fence: str | None = None
    for idx, line in enumerate(lines):
        fence_match = FENCE_RE.match(line)
        if fence:
            if (
                fence_match
                and fence_match.group(1)[0] == fence[0]
                and len(fence_match.group(1)) >= len(fence)
                and not fence_match.group(2).strip()
            ):
                fence = None
            continue
        if fence_match:
            fence = fence_match.group(1)
            continue
        heading_match = HEADING_RE.match(line)
        if heading_match:
            headings.append(
                (
                    idx,
                    len(heading_match.group(1)),
                    heading_match.group(2).strip().lower(),
                )
            )
    return headings


def parse_routing_markdown(text: str) -> list[RouteEntry]:
    lines = text.splitlines()
    headings = iter_headings(lines)
    latest_entries: list[RouteEntry] = []

    for pos, (line_idx, level, title) in enumerate(headings):
        if title != POLICY_HEADING:
            continue
        section_end = len(lines)
        table_line: int | None = None
        for next_idx, next_level, next_title in headings[pos + 1 :]:
            if next_level <= level:
                section_end = next_idx
                break
            if next_title == TABLE_HEADING and table_line is None:
                table_line = next_idx + 1
        if table_line is not None:
            parsed = parse_table_rows(lines[:section_end], table_line)
            if parsed:
                latest_entries = parsed
    return latest_entries


def project_rule_candidates(start_dir: Path) -> list[Path]:
    current = start_dir.resolve()
    candidates: list[Path] = []
    while True:
        candidates.append(current / "rules" / "pi-subagent-routing.md")
        candidates.append(current / "docs" / "rules" / "pi-subagent-routing.md")
        if (current / ".git").exists() or current.parent == current:
            break
        current = current.parent
    return candidates


def global_pi_agents_path() -> Path:
    configured = os.environ.get("PI_CODING_AGENT_DIR", "").strip()
    base = Path(configured or "~/.pi/agent").expanduser()
    return base / "AGENTS.md"


def load_routing_table(
    routing_file: str | None, workdir: Path
) -> tuple[Path, list[RouteEntry]]:
    explicit = routing_file or os.environ.get("PI_ROUTING_FILE", "").strip()
    if explicit:
        path = Path(explicit).expanduser().resolve()
        if not path.is_file():
            raise RoutingError(f"Routing file not found: {path}")
        entries = parse_routing_markdown(path.read_text(encoding="utf-8"))
        if not entries:
            raise RoutingError(
                f"No valid 'Pi Subagent Routing Policy' table found in {path}"
            )
        return path, entries

    checked: list[Path] = [
        *project_rule_candidates(workdir),
        global_pi_agents_path(),
    ]
    seen: set[Path] = set()
    for candidate in checked:
        resolved = candidate.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        if not candidate.is_file():
            continue
        entries = parse_routing_markdown(candidate.read_text(encoding="utf-8"))
        if entries:
            return resolved, entries

    locations = "\n".join(f"  - {path}" for path in checked)
    raise RoutingError(
        "Could not find a 'Pi Subagent Routing Policy' table.\n"
        f"Checked:\n{locations}\n"
        "Install `pi-subagent-routing` to Pi via `gwyn tool` or pass "
        "`--routing-file <path>`."
    )


def select_tools_and_prompt(entry: RouteEntry) -> tuple[str | None, str]:
    if entry.agent.lower() == "scout":
        return "read,grep,find,ls", READ_ONLY_PROMPT
    if entry.is_read_only:
        return "read,grep,find,ls,bash", READ_ONLY_PROMPT
    return None, WORKSPACE_WRITE_PROMPT


def build_pi_command(entry: RouteEntry, prompt: str) -> list[str]:
    tools, system_prompt = select_tools_and_prompt(entry)
    command = [
        "pi",
        "-p",
        "--no-session",
        "--no-extensions",
        "--no-skills",
    ]
    if tools:
        command.extend(["--tools", tools])
    command.extend(
        [
            "--provider",
            entry.provider,
            "--model",
            entry.model,
            "--thinking",
            entry.thinking,
            "--append-system-prompt",
            system_prompt,
            prompt,
        ]
    )
    return command


def resolve_role(
    entries: list[RouteEntry], role_name: str, force: bool
) -> RouteEntry:
    lookup = {entry.role.lower(): entry for entry in entries}
    entry = lookup.get(role_name.strip().lower())
    if entry is None:
        valid = ", ".join(item.role for item in entries)
        raise RoutingError(
            f"Unknown role '{role_name}'. Known roles: {valid}. "
            "Use the host agent's native subagent tool for unknown roles."
        )
    if not entry.is_cli_role and not force:
        cli_roles = ", ".join(item.role for item in entries if item.is_cli_role)
        raise RoutingError(
            f"Role '{entry.role}' is configured to stay on the host agent's "
            "native subagent tool (not dispatched to Pi). "
            f"Pi execution roles: {cli_roles}. "
            "Pass --force only if explicitly overriding this policy."
        )
    return entry


def read_prompt(prompt: str | None, prompt_file: str | None) -> str:
    if prompt is not None:
        text = prompt
    elif prompt_file == "-":
        text = sys.stdin.read()
    elif prompt_file is not None:
        path = Path(prompt_file).expanduser()
        if not path.is_file():
            raise RoutingError(f"Prompt file not found: {path}")
        text = path.read_text(encoding="utf-8")
    else:
        raise RoutingError(
            "Task prompt is required: pass --prompt or --prompt-file (use '-' "
            "for stdin)."
        )
    if not text.strip():
        raise RoutingError("Task prompt must not be empty.")
    return text


def format_role_table(source: Path, entries: list[RouteEntry]) -> str:
    lines = [
        f"Routing source: {source}",
        "",
        "| Role | Target | Agent | Provider | Model | Thinking | Access |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for item in entries:
        target = "pi-cli" if item.is_cli_role else "host-native"
        lines.append(
            f"| {item.role} | {target} | {item.agent} | {item.provider} | "
            f"{item.model} | {item.thinking} | {item.access} |"
        )
    return "\n".join(lines)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Dispatch execution subagents to `pi -p` using the Pi Subagent "
            "Routing Policy."
        )
    )
    parser.add_argument(
        "--role",
        help="Functional role from the Pi Subagent Routing Policy table.",
    )
    parser.add_argument(
        "--workdir",
        help="Absolute or relative path to the task workspace or worktree.",
    )
    prompt_group = parser.add_mutually_exclusive_group()
    prompt_group.add_argument("--prompt", help="Inline task prompt string.")
    prompt_group.add_argument(
        "--prompt-file",
        help="Path to a prompt file, or '-' to read the prompt from stdin.",
    )
    parser.add_argument(
        "--routing-file",
        help="Explicit path to a markdown file containing the routing table.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Allow dispatching host-native roles (e.g., Analyst, Reviewers).",
    )
    parser.add_argument(
        "--list-roles",
        action="store_true",
        help="Print the resolved routing table and exit.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the resolved `pi` command without executing it.",
    )
    return parser.parse_args(argv)


def resolve_workdir(raw_workdir: str | None, required: bool) -> Path:
    if not raw_workdir:
        if required:
            raise RoutingError(
                "--workdir is required when dispatching or dry-running."
            )
        return Path.cwd().resolve()
    path = Path(raw_workdir).expanduser().resolve()
    if not path.is_dir():
        raise RoutingError(
            f"Workdir does not exist or is not a directory: {path}"
        )
    return path


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    try:
        workdir = resolve_workdir(args.workdir, required=not args.list_roles)
        source, entries = load_routing_table(args.routing_file, workdir)
        if args.list_roles:
            print(format_role_table(source, entries))
            return 0
        if not args.role:
            raise RoutingError("--role is required unless --list-roles is set.")
        entry = resolve_role(entries, args.role, force=args.force)
        prompt = read_prompt(args.prompt, args.prompt_file)
        command = build_pi_command(entry, prompt)
    except RoutingError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    pi_bin = shutil.which("pi")
    if args.dry_run:
        print(f"routing_source: {source}")
        print(f"role: {entry.role}")
        print(
            f"target: {'pi-cli' if entry.is_cli_role else 'host-native (forced)'}"
        )
        print(f"workdir: {workdir}")
        print(f"pi_bin: {pi_bin or 'NOT FOUND'}")
        print(f"command: {shlex.join(command)}")
        return 0

    if not pi_bin:
        print(
            "error: `pi` CLI not found in PATH. Install Pi and ensure `pi` is "
            "available before dispatching.",
            file=sys.stderr,
        )
        return 127

    completed = subprocess.run(command, cwd=workdir, check=False)
    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
