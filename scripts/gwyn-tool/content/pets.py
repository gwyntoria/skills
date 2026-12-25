"""Codex pet discovery and changes scoped to individual pet directories."""

import os
import re
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
from dataclasses import dataclass
from urllib.parse import quote

from .paths import read_json, safe_root
from .catalog import API, RAW, download


def pets_home(home):
    codex = Path(os.environ.get("CODEX_HOME") or home / ".codex").expanduser()
    return safe_root(codex, "CODEX_HOME") / "pets"


BESTIARY = "gwyntoria/bestiary"


def available_pets(work):
    batch = Path(mkdtemp(dir=work))
    index = read_json(
        download(
            f"{API}{BESTIARY}/git/trees/main?recursive=1",
            batch / "index.json",
            "Loading pets",
        )
    )
    revision = index.get("sha", "")
    if index.get("truncated") or not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("Incomplete bestiary index")
    pets = []
    for entry in index["tree"]:
        name, _, file = entry["path"].partition("/")
        if (
            entry["type"] != "blob"
            or file != "pet.json"
            or name in ("", ".", "..")
        ):
            continue
        directory = batch / revision / name
        directory.mkdir(parents=True)
        download(
            f"{RAW}{BESTIARY}/{revision}/{quote(name)}/pet.json",
            directory / "pet.json",
            "Loading pet details",
        )
        pets.append(read_pet(directory))
    return pets


@dataclass(frozen=True)
class Pet:
    id: str
    name: str
    description: str
    directory: Path


def read_pet(directory):
    manifest = directory / "pet.json"
    if (
        directory.is_symlink()
        or manifest.is_symlink()
        or not manifest.is_file()
    ):
        raise ValueError(f"Not a pet directory: {directory}")
    data = read_json(manifest)
    identity = data.get("id") if isinstance(data, dict) else None
    if (
        not isinstance(identity, str)
        or not identity.strip()
        or not identity.isprintable()
        or identity in (".", "..")
        or Path(identity).name != identity
    ):
        raise ValueError(f"Invalid pet ID: {manifest}")
    return Pet(
        identity,
        str(data.get("displayName") or identity),
        str(data.get("description") or ""),
        directory,
    )


def scan_pets(root):
    pets = []
    if root.is_symlink():
        raise ValueError(f"Refusing linked pets directory: {root}")
    if root.exists():
        for directory in sorted(root.iterdir()):
            try:
                pets.append(read_pet(directory))
            except ValueError:
                continue
    return pets


def remove_pet(pet):
    if pet.directory.parent.is_symlink() or read_pet(pet.directory) != pet:
        raise ValueError(f"Pet changed: {pet.directory}")
    shutil.rmtree(pet.directory)


def install_pet(pet, root, previous):
    target = root / pet.id
    if (
        root.is_symlink()
        or target.is_symlink()
        or (target.exists() and (not previous or previous.directory != target))
    ):
        raise ValueError(f"Refusing to overwrite unrelated path: {target}")
    if read_pet(pet.directory) != pet or pet.directory.resolve().is_relative_to(
        root.resolve()
    ):
        raise ValueError(f"Invalid pet source: {pet.directory}")
    manifest = pet.directory / "pet.json"
    sprite = read_json(manifest).get("spritesheetPath")
    if not isinstance(sprite, str) or not sprite or "\x00" in sprite:
        raise ValueError(f"Invalid spritesheetPath: {manifest}")
    image = pet.directory / sprite
    if (
        Path(sprite).is_absolute()
        or ".." in Path(sprite).parts
        or not image.resolve().is_relative_to(pet.directory.resolve())
        or image == manifest
    ):
        raise ValueError(f"Invalid spritesheet: {image}")
    if image.suffix.lower() != ".png":
        raise ValueError(f"Invalid spritesheet: {image}")
    revision = pet.directory.parent.name
    image.parent.mkdir(parents=True, exist_ok=True)
    download(
        f"{RAW}{BESTIARY}/{revision}/{quote(pet.directory.name)}/{quote(sprite)}",
        image,
        "Downloading pet",
    )
    with image.open("rb") as stream:
        if stream.read(8) != b"\x89PNG\r\n\x1a\n":
            raise ValueError(f"Invalid PNG: {image}")
    root.mkdir(parents=True, exist_ok=True)
    # Stage both files before deleting anything. No backup of the old pet is kept.
    with TemporaryDirectory(dir=root) as work:
        staged = Path(work) / pet.id
        (staged / sprite).parent.mkdir(parents=True)
        shutil.copyfile(manifest, staged / "pet.json")
        shutil.copyfile(image, staged / sprite)
        if previous:
            remove_pet(previous)
        staged.rename(target)
