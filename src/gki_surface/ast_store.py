"""Stream AST arrays and keep validated function evidence in a disk index."""
from __future__ import annotations

import json
import sqlite3
import tempfile
from collections.abc import Mapping
from pathlib import Path

import ijson

from .model import SCHEMA, supports_schema


class JsonAstReader:
    def __init__(self, path):
        self.path = Path(path)
        self.header = {}
        self.stamp = self.path.stat()
        from .ast_merge import layout, value
        try:
            layout(self.path, ("entries", "facts", "functions"), ("schema", "kind", "source_root", "config_sha256"))
            for field in ("schema", "kind", "source_root", "config_sha256"):
                self.header[field] = value(self.path, field)
        except ijson.JSONError as error:
            raise ValueError("Malformed AST JSON") from error
        if not supports_schema(self.header["schema"]) or self.header["kind"] != "ast":
            raise ValueError(f"Expected a {SCHEMA} AST input")
        self.entries = list(self.records("entries"))

    def records(self, field):
        try:
            self.check_unchanged()
            with self.path.open("rb") as stream:
                for row in ijson.items(stream, field + ".item", use_float=True):
                    if not isinstance(row, dict):
                        raise ValueError(f"Invalid AST {field} record")
                    yield row
            self.check_unchanged()
        except ijson.JSONError as error:
            raise ValueError("Malformed AST JSON") from error

    def check_unchanged(self):
        current = self.path.stat()
        if any(getattr(current, key) != getattr(self.stamp, key)
               for key in ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns")):
            raise ValueError("AST input changed while reading")

    def get(self, field, default=None):
        if field == "entries":
            return self.entries
        if field in {"facts", "functions"}:
            return self.records(field)
        return self.header.get(field, default)


class FunctionStore(Mapping):
    """Mapping compatible with the analyzer, without retaining all TU records."""

    def __init__(self, directory=None):
        self.temporary = tempfile.TemporaryDirectory(prefix=".analysis-ast-", dir=directory)
        self.db = sqlite3.connect(Path(self.temporary.name) / "functions.sqlite3")
        self.db.executescript("""
            PRAGMA journal_mode=OFF;
            PRAGMA synchronous=OFF;
            PRAGMA temp_store=FILE;
            PRAGMA cache_size=-2048;
            CREATE TABLE functions(path TEXT, name TEXT, tu TEXT, payload TEXT);
        """)

    def append(self, row):
        self.db.execute("INSERT INTO functions VALUES(?,?,?,?)",
                        (row["path"], row["name"], row["translation_unit"],
                         json.dumps(row, ensure_ascii=False, separators=(",", ":"))))

    def finish(self):
        self.db.executescript("""
            CREATE INDEX by_location ON functions(path, name);
            CREATE INDEX by_translation_unit ON functions(name, tu);
        """)
        self.db.commit()

    def __getitem__(self, key):
        rows = [json.loads(row[0]) for row in self.db.execute(
            "SELECT payload FROM functions WHERE path=? AND name=? ORDER BY rowid", key)]
        if not rows:
            raise KeyError(key)
        return rows

    def __iter__(self):
        return iter(self.db.execute("SELECT DISTINCT path,name FROM functions"))

    def __len__(self):
        return self.db.execute("SELECT count(*) FROM (SELECT DISTINCT path,name FROM functions)").fetchone()[0]

    def for_registration(self, name, translation_unit):
        return [json.loads(row[0]) for row in self.db.execute(
            "SELECT payload FROM functions WHERE name=? AND tu=? ORDER BY rowid", (name, translation_unit))]

    def close(self):
        if self.db is not None:
            self.db.close()
            self.db = None
        self.temporary.cleanup()
