from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class Manifest:
    version: int = 1
    files: dict[str, str] = None  # type: ignore
    last_commit: str | None = None

    def __post_init__(self) -> None:
        if self.files is None:
            self.files = {}

    def to_dict(self) -> dict[str, Any]:
        return {"version": self.version, "files": self.files, "last_commit": self.last_commit}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Manifest:
        return cls(
            version=int(d.get("version", 1)),
            files=dict(d.get("files") or {}),
            last_commit=d.get("last_commit"),
        )


def load_manifest(path: Path) -> Manifest:
    if not path.is_file():
        return Manifest()
    return Manifest.from_dict(json.loads(path.read_text(encoding="utf-8")))


def save_manifest(path: Path, m: Manifest) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(m.to_dict(), indent=2), encoding="utf-8")


def diff_files(old: Manifest, new_hashes: dict[str, str]) -> tuple[set[str], set[str], set[str]]:
    """Return (added_or_changed, removed, unchanged)."""
    old_keys = set(old.files.keys())
    new_keys = set(new_hashes.keys())
    removed = old_keys - new_keys
    added = new_keys - old_keys
    maybe_changed = old_keys & new_keys
    changed = {k for k in maybe_changed if old.files.get(k) != new_hashes[k]}
    unchanged = maybe_changed - changed
    return added | changed, removed, unchanged
