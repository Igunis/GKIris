"""Read exact object-to-function relocation evidence from an AArch64 module ELF.

An ET_REL relocation proves a binary object refers to a function symbol. It
does not by itself recover the C field name or prove that a module was loaded.
"""

from __future__ import annotations

import struct
from collections import defaultdict
from pathlib import Path


class ModuleElf:
    def __init__(self, path: Path):
        self.path = path
        self.size = path.stat().st_size
        with path.open("rb") as stream:
            self.data = stream.read()
        if len(self.data) != self.size or self.data[:6] != b"\x7fELF\x02\x01" or \
                struct.unpack_from("<HH", self.data, 16) != (1, 183):
            raise ValueError("Expected little-endian AArch64 ELF64 ET_REL module")
        offset = struct.unpack_from("<Q", self.data, 40)[0]
        entry_size, count, _ = struct.unpack_from("<HHH", self.data, 58)
        if entry_size != 64 or not 0 < count < 4096:
            raise ValueError("Invalid module section table")
        self.sections = [struct.unpack("<IIQQQQIIQQ", self._read(offset + i * entry_size, entry_size))
                         for i in range(count)]
        tables = [(i, row) for i, row in enumerate(self.sections) if row[1] == 2]
        if len(tables) != 1:
            raise ValueError("Module needs one symbol table")
        self.symtab_index, table = tables[0]
        if table[9] != 24 or table[5] % 24 or not 0 < table[6] < count:
            raise ValueError("Invalid module symbol table")
        strings = self.sections[table[6]]
        names = self._read(strings[4], strings[5])
        symbol_data = self._read(table[4], table[5])
        self.symbols = []
        self.by_name = defaultdict(list)
        for offset in range(0, table[5], 24):
            name_index, info, _, section, value, size = struct.unpack_from(
                "<IBBHQQ", symbol_data, offset)
            end = names.find(b"\0", name_index)
            if name_index >= len(names) or end < 0:
                raise ValueError("Invalid module symbol name")
            name = names[name_index:end].decode("utf-8", "replace")
            symbol = {"name": name, "type": info & 15, "binding": info >> 4,
                      "section": section, "value": value, "size": size}
            self.symbols.append(symbol)
            if name:
                self.by_name[name].append(symbol)
        self.relocations = defaultdict(list)
        for row in self.sections:
            if row[1] != 4 or row[6] != self.symtab_index:
                continue
            if row[9] != 24 or row[5] % 24 or row[7] >= count:
                raise ValueError("Invalid module RELA section")
            for location, info, addend in struct.iter_unpack("<QQq", self._read(row[4], row[5])):
                symbol_index = info >> 32
                if symbol_index >= len(self.symbols):
                    raise ValueError("Module relocation has invalid symbol index")
                self.relocations[row[7]].append((location, symbol_index, info & 0xffffffff, addend))

    def _read(self, offset: int, size: int) -> bytes:
        if offset < 0 or size < 0 or offset + size > self.size:
            raise ValueError("ELF read outside module file")
        return self.data[offset:offset + size]

    def object_handler_references(self, object_name: str, handler_name: str) -> list[dict] | None:
        objects = [row for row in self.by_name.get(object_name, ())
                   if row["type"] == 1 and row["section"] and row["size"]]
        handlers = [row for row in self.by_name.get(handler_name, ())
                    if row["type"] == 2 and row["section"] and row["size"]]
        if len(objects) != 1 or len(handlers) != 1:
            return None
        obj, handler = objects[0], handlers[0]
        found = []
        for location, symbol_index, relocation_type, addend in self.relocations[obj["section"]]:
            if not obj["value"] <= location < obj["value"] + obj["size"] or relocation_type != 257:
                continue  # R_AARCH64_ABS64 pointer relocation only.
            target = self.symbols[symbol_index]
            direct = target is handler and addend == 0
            section_relative = (target["type"] == 3 and target["section"] == handler["section"] and
                                target["value"] + addend == handler["value"])
            if direct or section_relative:
                found.append({"object_offset": location - obj["value"],
                              "object_size": obj["size"],
                              "relocation_type": "R_AARCH64_ABS64",
                              "handler_section": handler["section"],
                              "handler_section_offset": handler["value"]})
        return found
