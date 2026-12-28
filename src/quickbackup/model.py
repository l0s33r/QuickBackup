"""Versioned immutable snapshot metadata and portable path validation."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from pathlib import PurePosixPath
from typing import Any

HEX = re.compile(r"[0-9a-f]{64}\Z")
SET = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}\Z")
RESERVED = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
    *(f"{base}{i}" for base in ("COM", "LPT") for i in "¹²³"),
    "CONIN$",
    "CONOUT$",
}


class BackupError(Exception):
    """Expected user-facing failure."""


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(data: Any) -> bytes:
    return (
        json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n"
    ).encode()


def validate_set(name: str) -> str:
    if not isinstance(name, str) or not SET.fullmatch(name):
        raise BackupError("Set names must contain 1–64 lowercase letters, digits, '_' or '-'.")
    return name


def portable_path(path: str) -> tuple[str, ...]:
    if not isinstance(path, str) or not path or "\\" in path:
        raise BackupError(f"Unsafe snapshot path: {path!r}")
    parts = path.split("/")
    for part in parts:
        if (
            not part
            or part in {".", ".."}
            or part.endswith((" ", "."))
            or part.split(".", 1)[0].upper() in RESERVED
            or any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF or c in '<>:"|?*' for c in part)
        ):
            raise BackupError(f"Unsafe or non-portable snapshot path: {path!r}")
    if PurePosixPath(path).is_absolute():
        raise BackupError(f"Unsafe snapshot path: {path!r}")
    return tuple(parts)


def portable_key(path: str) -> str:
    return unicodedata.normalize("NFC", path).casefold()


@dataclass(frozen=True)
class Entry:
    path: str
    kind: str
    size: int = 0
    sha256: str | None = None

    def as_dict(self) -> dict:
        data: dict = {"path": self.path, "kind": self.kind}
        if self.kind == "file":
            data.update(size=self.size, sha256=self.sha256)
        return data


@dataclass(frozen=True)
class Snapshot:
    name: str
    created: str
    entries: tuple[Entry, ...]

    @property
    def bytes(self) -> int:
        return sum(entry.size for entry in self.entries)

    @property
    def files(self) -> int:
        return sum(entry.kind == "file" for entry in self.entries)

    def encode(self) -> bytes:
        return canonical(
            {
                "version": 1,
                "set": self.name,
                "created": self.created,
                "entries": [entry.as_dict() for entry in self.entries],
            }
        )

    @property
    def id(self) -> str:
        return digest(self.encode())

    @classmethod
    def decode(cls, data: bytes) -> Snapshot:
        try:
            raw = json.loads(data)
            if not isinstance(raw, dict) or set(raw) != {"version", "set", "created", "entries"}:
                raise BackupError("Invalid snapshot schema.")
            if type(raw["version"]) is not int or raw["version"] != 1:
                raise BackupError("Unsupported snapshot version.")
            name = validate_set(raw["set"])
            created = raw["created"]
            if not isinstance(created, str) or datetime.fromisoformat(created).utcoffset() is None:
                raise BackupError("Invalid snapshot timestamp.")
            if not isinstance(raw["entries"], list) or not raw["entries"]:
                raise BackupError("Snapshot has no entries.")
            entries: list[Entry] = []
            kinds: dict[str, str] = {}
            keys: set[str] = set()
            for item in raw["entries"]:
                if not isinstance(item, dict):
                    raise BackupError("Invalid snapshot entry.")
                path = item["path"]
                parts = portable_path(path)
                key = portable_key(path)
                if key in keys:
                    raise BackupError(f"Duplicate or case-colliding entry: {path!r}")
                keys.add(key)
                kind = item["kind"]
                if kind == "dir" and set(item) == {"path", "kind"}:
                    entry = Entry(path, kind)
                elif (
                    kind == "file"
                    and set(item) == {"path", "kind", "size", "sha256"}
                    and type(item["size"]) is int
                    and item["size"] >= 0
                    and isinstance(item["sha256"], str)
                    and HEX.fullmatch(item["sha256"])
                ):
                    entry = Entry(path, kind, item["size"], item["sha256"])
                else:
                    raise BackupError(f"Invalid entry: {path!r}")
                if len(parts) > 1 and kinds.get("/".join(parts[:-1])) != "dir":
                    raise BackupError(f"Missing directory parent: {path!r}")
                kinds[path] = kind
                entries.append(entry)
            snap = cls(name, created, tuple(entries))
            if snap.encode() != data:
                raise BackupError("Snapshot encoding is not canonical.")
            return snap
        except (ValueError, KeyError, TypeError, OverflowError) as exc:
            raise BackupError("Malformed snapshot metadata.") from exc
