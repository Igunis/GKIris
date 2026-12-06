"""Read named C struct member offsets from an AArch64 vmlinux .BTF section.

BTF describes a build's type layout. A matching offset corroborates a module
relocation, but a type name alone does not identify a particular ELF object.
"""

from __future__ import annotations

import struct
from collections import defaultdict
from pathlib import Path


class BtfLayouts:
    def __init__(self, path: Path):
        with path.open("rb") as stream:
            header = stream.read(64)
            if header[:6] != b"\x7fELF\x02\x01" or struct.unpack_from("<HH", header, 16) != (3, 183):
                raise ValueError("Expected little-endian AArch64 ELF64 ET_DYN vmlinux")
            section_offset = struct.unpack_from("<Q", header, 40)[0]
            entry_size, count, names_index = struct.unpack_from("<HHH", header, 58)
            if entry_size != 64 or not 0 < names_index < count < 4096:
                raise ValueError("Invalid vmlinux section table")
            stream.seek(section_offset)
            sections = [struct.unpack("<IIQQQQIIQQ", stream.read(64)) for _ in range(count)]
            name_row = sections[names_index]
            stream.seek(name_row[4])
            names = stream.read(name_row[5])
            btf_rows = []
            for row in sections:
                start = row[0]
                end = names.find(b"\0", start)
                if start >= len(names) or end < 0:
                    raise ValueError("Invalid ELF section name")
                if names[start:end] == b".BTF":
                    btf_rows.append(row)
            if len(btf_rows) != 1:
                raise ValueError("Expected one vmlinux .BTF section")
            row = btf_rows[0]
            stream.seek(row[4])
            blob = stream.read(row[5])
            if len(blob) != row[5]:
                raise ValueError("Truncated vmlinux .BTF section")
        if len(blob) < 24:
            raise ValueError("Truncated BTF header")
        magic, version, flags, header_len, type_off, type_len, str_off, str_len = struct.unpack_from(
            "<HBBIIIII", blob)
        if (magic, version, flags) != (0xeb9f, 1, 0) or header_len < 24:
            raise ValueError("Unsupported BTF header")
        type_start, type_end = header_len + type_off, header_len + type_off + type_len
        str_start, str_end = header_len + str_off, header_len + str_off + str_len
        if type_end > len(blob) or str_end > len(blob) or type_start > type_end or str_start > str_end:
            raise ValueError("BTF section exceeds ELF data")
        strings = blob[str_start:str_end]
        if not strings or strings[0] != 0:
            raise ValueError("Invalid BTF string table")

        def name(index: int) -> str:
            end = strings.find(b"\0", index)
            if index >= len(strings) or end < 0:
                raise ValueError("Invalid BTF name offset")
            return strings[index:end].decode("utf-8", "replace")

        # Extra bytes after the common 12-byte btf_type header, by kind.
        fixed = {1: 4, 2: 0, 3: 12, 7: 0, 8: 0, 9: 0, 10: 0, 11: 0,
                 12: 0, 14: 4, 16: 0, 17: 4, 18: 0}
        per_vlen = {4: 12, 5: 12, 6: 8, 13: 8, 15: 12, 19: 12}
        self.structs = defaultdict(list)
        offset = type_start
        while offset < type_end:
            if offset + 12 > type_end:
                raise ValueError("Truncated BTF type")
            name_off, info, size = struct.unpack_from("<III", blob, offset)
            kind, vlen, kind_flag = (info >> 24) & 31, info & 65535, info >> 31
            extra = fixed.get(kind)
            if extra is None:
                if kind not in per_vlen:
                    raise ValueError(f"Unsupported BTF kind {kind}")
                extra = per_vlen[kind] * vlen
            body = offset + 12
            end = body + extra
            if end > type_end:
                raise ValueError("Truncated BTF type body")
            if kind == 4:
                members = defaultdict(list)
                for member_off in range(body, end, 12):
                    member_name, _, position = struct.unpack_from("<III", blob, member_off)
                    bit_size = position >> 24 if kind_flag else 0
                    bit_offset = position & 0xffffff if kind_flag else position
                    if not bit_size and bit_offset % 8 == 0:
                        members[name(member_name)].append(bit_offset // 8)
                self.structs[name(name_off)].append({"size": size, "members": dict(members)})
            offset = end
        if offset != type_end:
            raise ValueError("Invalid BTF type section length")

    def member_offset(self, struct_name: str, member_name: str, object_size: int) -> int | None:
        rows = [row for row in self.structs.get(struct_name, ()) if row["size"] == object_size]
        if not rows or any(len(row["members"].get(member_name, ())) != 1 for row in rows):
            return None
        offsets = {row["members"][member_name][0] for row in rows}
        return next(iter(offsets)) if len(offsets) == 1 else None
