"""Incrementally store large analysis results in queryable SQLite/JSONL form."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import sqlite3
from contextlib import closing
from pathlib import Path

from .model import SCHEMA, identity


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _payload(row: dict) -> tuple[str, str]:
    encoded = _json(row)
    return hashlib.sha256(encoded.encode()).hexdigest(), encoded


def _schema(db):
    db.executescript("""
        PRAGMA journal_mode=DELETE;
        PRAGMA foreign_keys=ON;
        CREATE TABLE IF NOT EXISTS documents(
            id TEXT PRIMARY KEY, schema_name TEXT NOT NULL, source_root TEXT NOT NULL,
            source_digest TEXT NOT NULL, config_sha256 TEXT NOT NULL,
            rule_version TEXT, extractor_digest TEXT, payload_sha256 TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS candidates(
            document_id TEXT NOT NULL, id TEXT NOT NULL, family TEXT, operation TEXT,
            handler TEXT, source_path TEXT, payload_sha256 TEXT NOT NULL, payload TEXT NOT NULL,
            PRIMARY KEY(document_id,id), FOREIGN KEY(document_id) REFERENCES documents(id) ON DELETE CASCADE);
        CREATE INDEX IF NOT EXISTS candidate_lookup ON candidates(family,operation,handler,source_path);
        CREATE TABLE IF NOT EXISTS endpoints(
            document_id TEXT NOT NULL, id TEXT NOT NULL, namespace TEXT, kind TEXT,
            path TEXT, name TEXT, resolution TEXT, payload_sha256 TEXT NOT NULL, payload TEXT NOT NULL,
            PRIMARY KEY(document_id,id), FOREIGN KEY(document_id) REFERENCES documents(id) ON DELETE CASCADE);
        CREATE INDEX IF NOT EXISTS endpoint_lookup ON endpoints(namespace,kind,path,name,resolution);
        CREATE TABLE IF NOT EXISTS ioctl_commands(
            document_id TEXT NOT NULL, id TEXT NOT NULL, name TEXT, expression TEXT,
            handler TEXT, direction TEXT, data_type TEXT, source_path TEXT,
            payload_sha256 TEXT NOT NULL, payload TEXT NOT NULL,
            PRIMARY KEY(document_id,id), FOREIGN KEY(document_id) REFERENCES documents(id) ON DELETE CASCADE);
        CREATE INDEX IF NOT EXISTS ioctl_lookup ON ioctl_commands(name,handler,direction,data_type);
        CREATE TABLE IF NOT EXISTS registration_paths(
            document_id TEXT NOT NULL, id TEXT NOT NULL, candidate_id TEXT NOT NULL,
            api TEXT, source_path TEXT, line INTEGER, state TEXT,
            payload_sha256 TEXT NOT NULL, payload TEXT NOT NULL,
            PRIMARY KEY(document_id,id), FOREIGN KEY(document_id) REFERENCES documents(id) ON DELETE CASCADE);
        CREATE INDEX IF NOT EXISTS registration_lookup ON registration_paths(candidate_id,api,state,source_path);
    """)


def _sync(db, table: str, document_id: str, rows: list[tuple]) -> dict:
    columns = {
        "candidates": ("id", "family", "operation", "handler", "source_path"),
        "endpoints": ("id", "namespace", "kind", "path", "name", "resolution"),
        "ioctl_commands": ("id", "name", "expression", "handler", "direction", "data_type", "source_path"),
        "registration_paths": ("id", "candidate_id", "api", "source_path", "line", "state"),
    }[table]
    existing = {row[0]: row[1] for row in db.execute(
        f"SELECT id,payload_sha256 FROM {table} WHERE document_id=?", (document_id,))}
    current = {row[0]: row[-2] for row in rows}
    inserted = sum(row[0] not in existing for row in rows)
    updated = sum(row[0] in existing and existing[row[0]] != row[-2] for row in rows)
    unchanged = len(rows) - inserted - updated
    removed = len(set(existing) - set(current))
    placeholders = ",".join("?" for _ in range(len(columns) + 3))
    update = ",".join(f"{column}=excluded.{column}" for column in (*columns[1:], "payload_sha256", "payload"))
    db.executemany(
        f"INSERT INTO {table}(document_id,{','.join(columns)},payload_sha256,payload) "
        f"VALUES({placeholders}) ON CONFLICT(document_id,id) DO UPDATE SET {update}",
        [(document_id, *row) for row in rows])
    if removed:
        db.executemany(f"DELETE FROM {table} WHERE document_id=? AND id=?",
                       [(document_id, item) for item in set(existing) - set(current)])
    return {"inserted": inserted, "updated": updated, "unchanged": unchanged, "removed": removed}


def _rows(analysis: dict):
    candidates, endpoints, commands, paths = [], [], [], []
    for row in analysis.get("interfaces", []):
        sha, payload = _payload(row)
        candidates.append((row["id"], row.get("family"), row.get("operation"), row.get("handler"),
                           row.get("source", {}).get("path"), sha, payload))
        for number, registration in enumerate(row.get("registration_paths", [])):
            registration_id = identity("registration", row["id"], registration.get("api"),
                registration.get("path"), registration.get("line"), registration.get("guard"), number)
            item = {"id": registration_id, "candidate_id": row["id"], **registration}
            item_sha, item_payload = _payload(item)
            paths.append((registration_id, row["id"], registration.get("api"),
                          registration.get("path"), registration.get("line"),
                          registration.get("state"), item_sha, item_payload))
    for row in analysis.get("public_endpoints", []):
        sha, payload = _payload(row)
        endpoints.append((row["id"], row.get("namespace"), row.get("kind"), row.get("path"),
                          row.get("name"), row.get("resolution"), sha, payload))
    for row in analysis.get("ioctl_commands", []):
        sha, payload = _payload(row)
        encoding = row.get("encoding", {})
        commands.append((row["id"], row.get("name"), row.get("expression"), row.get("handler"),
                         encoding.get("direction"), encoding.get("data_type"),
                         row.get("case_source", {}).get("path"), sha, payload))
    return {"candidates": candidates, "endpoints": endpoints,
            "ioctl_commands": commands, "registration_paths": paths}


def write_jsonl(path: Path, analysis: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.{secrets.token_hex(8)}.tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(_json({"kind": "metadata", "schema": analysis["schema"],
                "source_digest": analysis["source_digest"],
                "config_sha256": analysis["config_sha256"], "summary": analysis.get("summary", {})}) + "\n")
            for kind, rows in (("candidate", analysis.get("interfaces", [])),
                               ("public_endpoint", analysis.get("public_endpoints", [])),
                               ("ioctl_command", analysis.get("ioctl_commands", []))):
                for row in rows:
                    stream.write(_json({"kind": kind, "value": row}) + "\n")
        temporary.replace(path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def store_analysis(path: Path, analysis: dict, *, jsonl: Path | None = None) -> dict:
    if analysis.get("schema") != SCHEMA or analysis.get("kind") != "analysis":
        raise ValueError("Expected current analysis input")
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    document_id = identity("analysis-document", analysis["source_root"], analysis["source_digest"],
                           analysis["config_sha256"])
    document_sha = hashlib.sha256(_json(analysis).encode()).hexdigest()
    rows = _rows(analysis)
    with closing(sqlite3.connect(path)) as db:
        _schema(db)
        with db:
            db.execute("INSERT INTO documents VALUES(?,?,?,?,?,?,?,?) "
                       "ON CONFLICT(id) DO UPDATE SET schema_name=excluded.schema_name,"
                       "source_root=excluded.source_root,source_digest=excluded.source_digest,"
                       "config_sha256=excluded.config_sha256,rule_version=excluded.rule_version,"
                       "extractor_digest=excluded.extractor_digest,payload_sha256=excluded.payload_sha256",
                       (document_id, analysis["schema"], analysis["source_root"], analysis["source_digest"],
                        analysis["config_sha256"], analysis.get("rule_version"),
                        analysis.get("extractor_digest"), document_sha))
            changes = {table: _sync(db, table, document_id, values) for table, values in rows.items()}
    if jsonl is not None:
        write_jsonl(jsonl.resolve(), analysis)
    totals = {key: sum(row[key] for row in changes.values())
              for key in ("inserted", "updated", "unchanged", "removed")}
    return {"schema": SCHEMA, "kind": "analysis-store-result", "database": str(path),
            "document_id": document_id, "document_sha256": document_sha,
            **({"jsonl": str(jsonl.resolve())} if jsonl is not None else {}),
            "tables": changes, "summary": totals}
