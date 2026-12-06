"""Disk-backed loading for analysis of multi-gigabyte source indexes."""
from __future__ import annotations

import json
import os
import secrets
import sqlite3
from collections import Counter, OrderedDict
from contextlib import closing
from pathlib import Path

import ijson

from .model import SCHEMA, digest


class OwnerFacts:
    """Small LRU facade used where Analyzer expects an owner -> rows mapping."""

    def __init__(self, loader, limit=4096):
        self.loader, self.limit, self.cache = loader, limit, OrderedDict()

    def get(self, owner, default=()):
        if owner is None:
            return default
        if owner in self.cache:
            self.cache.move_to_end(owner)
            return self.cache[owner]
        rows = self.loader(owner)
        self.cache[owner] = rows
        if len(self.cache) > self.limit:
            self.cache.popitem(last=False)
        return rows if rows else default

    def __getitem__(self, owner):
        return self.get(owner, [])


class AnalysisFactStore:
    def __init__(self, path: Path):
        self.path = path
        self.db = sqlite3.connect(path)

    def close(self):
        if self.db is not None:
            self.db.close()
            self.db = None

    @staticmethod
    def _decode(rows):
        return [json.loads(row[0]) for row in rows]

    def calls_for_owner(self, owner: str) -> list[dict]:
        return self._decode(self.db.execute(
            "SELECT payload FROM calls WHERE owner=? ORDER BY offset,line", (owner,)))

    def assignments_for_owner(self, owner: str) -> list[dict]:
        return self._decode(self.db.execute(
            "SELECT payload FROM assignments WHERE owner=? ORDER BY offset,line", (owner,)))

    def calls_to(self, callee: str) -> list[dict]:
        return self._decode(self.db.execute(
            "SELECT payload FROM calls WHERE callee=? ORDER BY path,line,offset", (callee,)))

    def registration_calls(self, callees) -> list[dict]:
        names = sorted(set(callees))
        if not names:
            return []
        placeholders = ",".join("?" for _ in names)
        return self._decode(self.db.execute(
            f"SELECT payload FROM calls WHERE callee IN ({placeholders}) ORDER BY path,line,offset", names))

    def inode_assignments(self) -> list[dict]:
        return self._decode(self.db.execute(
            "SELECT payload FROM assignments WHERE compact_left LIKE ? ORDER BY path,line,offset",
            ("%i_fop",)))


def _build_fact_store(index_path: Path, store_path: Path, index_sha: str, progress=None) -> None:
    store_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = store_path.with_name(
        f".{store_path.name}.{os.getpid()}.{secrets.token_hex(8)}.tmp")
    db = sqlite3.connect(temporary)
    try:
        db.executescript("""
            PRAGMA journal_mode=OFF;
            PRAGMA synchronous=OFF;
            CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
            CREATE TABLE calls(owner TEXT,callee TEXT,path TEXT,line INTEGER,offset INTEGER,payload TEXT NOT NULL);
            CREATE TABLE assignments(owner TEXT,compact_left TEXT,path TEXT,line INTEGER,offset INTEGER,payload TEXT NOT NULL);
        """)
        db.execute("INSERT INTO metadata VALUES('index_sha256',?)", (index_sha,))
        for prefix, statement, fields in (
            ("calls.item", "INSERT INTO calls VALUES(?,?,?,?,?,?)",
             lambda row, payload: (row.get("owner"), row.get("callee"), row.get("path"),
                                   row.get("line"), row.get("offset"), payload)),
            ("assignments.item", "INSERT INTO assignments VALUES(?,?,?,?,?,?)",
             lambda row, payload: (row.get("owner"), "".join(row.get("left", "").split()),
                                   row.get("path"), row.get("line"), row.get("offset"), payload)),
        ):
            count, batch = 0, []
            with index_path.open("rb") as stream:
                for row in ijson.items(stream, prefix):
                    payload = json.dumps(row, ensure_ascii=False, separators=(",", ":"))
                    batch.append(fields(row, payload))
                    count += 1
                    if len(batch) >= 10000:
                        db.executemany(statement, batch)
                        batch.clear()
                        if progress and count % 250000 == 0:
                            progress(f"Stored {count:,} {prefix.split('.')[0]} facts")
            if batch:
                db.executemany(statement, batch)
        db.executescript("""
            CREATE INDEX calls_owner ON calls(owner);
            CREATE INDEX calls_callee ON calls(callee);
            CREATE INDEX assignments_owner ON assignments(owner);
            CREATE INDEX assignments_left ON assignments(compact_left);
        """)
        db.commit()
        db.close()
        temporary.replace(store_path)
    except BaseException:
        db.close()
        temporary.unlink(missing_ok=True)
        raise


def _store_matches(path: Path, index_sha: str) -> bool:
    if not path.is_file():
        return False
    try:
        with closing(sqlite3.connect(path)) as db:
            row = db.execute("SELECT value FROM metadata WHERE key='index_sha256'").fetchone()
            return row is not None and row[0] == index_sha
    except sqlite3.DatabaseError:
        return False


def _items(path: Path, prefix: str):
    with path.open("rb") as stream:
        return list(ijson.items(stream, prefix))


def load_analysis_index(index_path: Path, store_path: Path, progress=None) -> dict:
    """Load graph vertices in memory and keep high-volume edge facts on disk."""
    index_path = index_path.resolve()
    index_sha = digest(index_path)
    if not _store_matches(store_path, index_sha):
        if progress:
            progress("Building disk-backed call and assignment index")
        _build_fact_store(index_path, store_path, index_sha, progress)

    metadata, limitations, source_roots = {}, [], {}
    diagnostics = Counter()
    with index_path.open("rb") as stream:
        for prefix, event, value in ijson.parse(stream):
            if "." not in prefix and event in {"string", "number", "boolean", "null"}:
                metadata[prefix] = value
            elif prefix == "limitations.item" and event == "string":
                limitations.append(value)
            elif prefix.startswith("source_roots.") and event == "string":
                source_roots[prefix.split(".", 1)[1]] = value
            elif prefix == "diagnostics.item.reason" and event == "string":
                diagnostics[value] += 1
    if metadata.get("schema") != SCHEMA or metadata.get("kind") != "index":
        raise ValueError(f"Expected a {SCHEMA} index input: {index_path}")
    result = {**metadata, "limitations": limitations, "diagnostics": [],
              "_diagnostic_total": sum(diagnostics.values()),
              "_diagnostic_counts": dict(diagnostics), "_fact_store": AnalysisFactStore(store_path),
              "layouts": [], "syscalls": [], "calls": [], "assignments": []}
    if source_roots:
        result["source_roots"] = source_roots
    for key in ("files", "objects", "functions", "roots", "includes",
                "ioctl_cases", "ioctl_definitions"):
        if progress:
            progress(f"Loading {key} from source index")
        rows = _items(index_path, key + ".item")
        if key == "files":
            rows = [{field: row[field] for field in ("path", "sha256", "status") if field in row}
                    for row in rows]
        result[key] = rows
    result["_index_sha256"] = index_sha
    return result
