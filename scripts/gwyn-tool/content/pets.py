"""Codex pet discovery and changes scoped to individual pet directories."""

import os
import re
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from dataclasses import dataclass
from urllib.parse import quote

import tomllib

from .paths import read_json, safe_root
from .catalog import RAW, download


def pets_home(home):
    codex = Path(os.environ.get("CODEX_HOME") or home / ".codex").expanduser()
    return safe_root(codex, "CODEX_HOME") / "pets"


PET_CATALOG = f"{RAW}gwyntoria/skills/main/scripts/gwyn-tool/pets.toml"


@dataclass(frozen=True)
class CatalogPet:
    id: str
    name: str
    description: str
    source: str


def available_pets(work):
    path = download(PET_CATALOG, work / "pets.toml", "Loading pets")
    with path.open("rb") as stream:
        entries = tomllib.load(stream).get("pets")
    if not isinstance(entries, list):
        raise ValueError("pets.toml requires a list of pets")
    pets = []
    fields = ("id", "name", "description", "repository", "ref", "path")
    for number, entry in enumerate(entries, 1):
        if not isinstance(entry, dict) or any(
            not isinstance(entry.get(key), str) or not entry[key].strip()
            for key in fields
        ):
            raise ValueError(f"Invalid fields in pets.toml entry {number}")
        identity, name, description, repo, ref, folder = (
            entry[k] for k in fields
        )
        if (
            not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", repo)
            or any(
                part in ("", ".", "..")
                for part in f"{repo}/{ref}/{folder}".split("/")
            )
            or not identity.isprintable()
            or identity in (".", "..")
            or Path(identity).name != identity
        ):
            raise ValueError(
                f"Invalid ID or source in pets.toml entry {number}"
            )
        source = f"{RAW}{repo}/{quote(ref)}/{quote(folder)}"
        pets.append(CatalogPet(identity, name, description, source))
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
    root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=root) as work:
        directory = Path(work) / "download"
        directory.mkdir()
        manifest = download(
            f"{pet.source}/pet.json",
            directory / "pet.json",
            "Loading pet details",
        )
        data = read_json(manifest)
        if not isinstance(data, dict) or data.get("id") != pet.id:
            raise ValueError(f"Pet ID does not match pets.toml: {pet.id}")
        sprite = data.get("spritesheetPath")
        if not isinstance(sprite, str) or not sprite or "\x00" in sprite:
            raise ValueError(f"Invalid spritesheetPath: {manifest}")
        image = directory / sprite
        if (
            Path(sprite).is_absolute()
            or ".." in Path(sprite).parts
            or not image.resolve().is_relative_to(directory.resolve())
            or image == manifest
        ):
            raise ValueError(f"Invalid spritesheet: {image}")
        if image.suffix.lower() != ".png":
            raise ValueError(f"Invalid spritesheet: {image}")
        image.parent.mkdir(parents=True, exist_ok=True)
        download(
            f"{pet.source}/{quote(sprite)}",
            image,
            "Downloading pet",
        )
        with image.open("rb") as stream:
            if stream.read(8) != b"\x89PNG\r\n\x1a\n":
                raise ValueError(f"Invalid PNG: {image}")
        # Only the manifest and PNG belong in the installed directory.
        staged = Path(work) / "staged"
        (staged / sprite).parent.mkdir(parents=True)
        manifest.rename(staged / "pet.json")
        image.rename(staged / sprite)
        if previous:
            remove_pet(previous)
        staged.rename(target)
