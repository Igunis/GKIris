"""Small, versioned JSON interchange and deterministic identities."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

SCHEMA = "gki-surface/1"


def identity(*parts: object) -> str:
    return hashlib.sha256("\0".join(map(str, parts)).encode()).hexdigest()[:24]


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def write_json(path: str | Path, value: Any) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as stream:
        compact = isinstance(value, dict) and value.get("kind") in {"index", "analysis", "ast"}
        json.dump(value, stream, ensure_ascii=False, sort_keys=True,
                  indent=None if compact else 2,
                  separators=(",", ":") if compact else None)
        stream.write("\n")
    temporary.replace(path)


def read_json(path: str | Path, kind: str | None = None) -> dict:
    with Path(path).open(encoding="utf-8") as stream:
        result = json.load(stream)
    if result.get("schema") != SCHEMA:
        raise ValueError(f"Unsupported schema in {path}")
    if kind and result.get("kind") != kind:
        raise ValueError(f"Expected {kind} input: {path}")
    return result


def location(path: str, line: int, **extra: Any) -> dict:
    return {"path": path, "line": line, **extra}
