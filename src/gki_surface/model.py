"""Small, versioned JSON interchange and deterministic identities."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
from pathlib import Path
from typing import Any

SCHEMA = "gki-surface/2"
LEGACY_SCHEMA = "gki-surface/1"
SUPPORTED_SCHEMAS = frozenset({LEGACY_SCHEMA, SCHEMA})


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
    temporary = path.with_name(f".{path.name}.{os.getpid()}.{secrets.token_hex(8)}.tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            compact = isinstance(value, dict) and value.get("kind") in {"index", "analysis", "ast"}
            json.dump(value, stream, ensure_ascii=False, sort_keys=True,
                      indent=None if compact else 2,
                      separators=(",", ":") if compact else None)
            stream.write("\n")
        temporary.replace(path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def require_separate_output(output: str | Path, *, files=(), directories=()) -> None:
    """Reject an output that would overwrite an input or pollute an input tree."""
    target = Path(output).resolve()
    for item in files:
        if item is not None and target == Path(item).resolve():
            raise ValueError(f"Output must differ from input: {target}")
    for item in directories:
        if item is None:
            continue
        root = Path(item).resolve()
        if target == root or target.is_relative_to(root):
            raise ValueError(f"Output must be outside input directory: {root}")


def supports_schema(value: object) -> bool:
    return isinstance(value, str) and value in SUPPORTED_SCHEMAS


def upgrade_document(result: object, *, source: str | Path = "input") -> dict:
    """Validate and convert a compatible v1 document to the current schema.

    Version 2 makes probe report provenance part of the durable contract.  An
    old report without its input references cannot be reconstructed safely, so
    that one legacy shape is rejected instead of being relabelled.
    """
    if not isinstance(result, dict):
        raise ValueError(f"Expected a JSON object: {source}")
    schema = result.get("schema")
    if schema == SCHEMA:
        return result
    if schema != LEGACY_SCHEMA:
        raise ValueError(f"Unsupported schema in {source}: {schema!r}")
    if result.get("kind") == "probe_report":
        inputs = result.get("inputs")
        required = {"catalog", "snapshot", "run"}
        if (not isinstance(inputs, dict) or not required <= set(inputs) or
                any(not isinstance(inputs[name], dict) or
                    not isinstance(inputs[name].get("path"), str) or
                    not isinstance(inputs[name].get("sha256"), str)
                    for name in required)):
            raise ValueError(
                f"Legacy probe report lacks input provenance and cannot be upgraded safely: {source}")
    result["schema"] = SCHEMA
    return result


def read_json(path: str | Path, kind: str | None = None) -> dict:
    with Path(path).open(encoding="utf-8") as stream:
        result = json.load(stream)
    result = upgrade_document(result, source=path)
    if kind and result.get("kind") != kind:
        raise ValueError(f"Expected {kind} input: {path}")
    return result


def location(path: str, line: int, **extra: Any) -> dict:
    return {"path": path, "line": line, **extra}
