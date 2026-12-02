"""Bundled statusline definitions and settings.json updates."""

import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from dataclasses import dataclass

from .user_paths import reject_json_constant


@dataclass(frozen=True)
class StatuslineSpec:
    label: str
    source: str
    directory: str
    filename: str
    command: str
    cache: str | None = None


BUNDLED_STATUSLINES = {
    "claude": StatuslineSpec(
        label="Claude statusline",
        source="scripts/statusline/claude-code.sh",
        directory=".claude",
        filename="statusline.sh",
        command="~/.claude/statusline.sh",
        cache=".cache/waza-statusline/highwater.json",
    ),
    "agy": StatuslineSpec(
        label="Antigravity statusline",
        source="scripts/statusline/antigravity.py",
        directory=".gemini/antigravity-cli",
        filename="statusline.py",
        command="~/.gemini/antigravity-cli/statusline.py",
    ),
}


def install_setting(path, command):
    try:
        settings = {}
        if path.exists():
            settings = json.loads(
                path.read_text(encoding="utf-8"),
                parse_constant=reject_json_constant,
            )
        if not isinstance(settings, dict):
            raise ValueError("Expected a JSON object")
    except (OSError, ValueError) as error:
        raise ValueError(f"Error: cannot parse {path}: {error}") from error

    settings["statusLine"] = {"type": "command", "command": command}
    with NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False
    ) as temporary:
        staged = Path(temporary.name)
        try:
            json.dump(settings, temporary, ensure_ascii=False, indent=2)
            temporary.write("\n")
            temporary.close()
            if path.exists():
                staged.chmod(path.stat().st_mode & 0o777)
            staged.replace(path)
        finally:
            staged.unlink(missing_ok=True)
