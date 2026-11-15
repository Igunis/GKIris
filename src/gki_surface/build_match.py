"""Compare a captured running-kernel GNU build ID with a recorded vmlinux."""
from __future__ import annotations

import re
import struct
from pathlib import Path

from .model import digest, read_json

BUILD_ID_TYPE = 3
GNU_NAME = b"GNU\0"


def gnu_build_id_from_notes(data: bytes, encoding="<"):
    if not isinstance(data, bytes):
        raise ValueError("Kernel notes must be bytes")
    position, found = 0, None
    while position < len(data):
        if len(data) - position < 12:
            if not any(data[position:]):
                break
            raise ValueError("Truncated ELF note header")
        name_size, description_size, note_type = struct.unpack_from(encoding + "III", data, position)
        position += 12
        if not (name_size or description_size or note_type) and not any(data[position:]):
            break
        if name_size > 4096 or description_size > 1024 * 1024:
            raise ValueError("Oversized ELF note")
        name_end = position + name_size
        description_start = position + ((name_size + 3) & ~3)
        description_end = description_start + description_size
        next_position = description_start + ((description_size + 3) & ~3)
        if next_position > len(data):
            raise ValueError("Truncated ELF note body")
        if data[position:name_end] == GNU_NAME and note_type == BUILD_ID_TYPE:
            value = data[description_start:description_end].hex()
            if not value or (found is not None and value != found):
                raise ValueError("Conflicting GNU build IDs")
            found = value
        position = next_position
    return found


def _elf_header(stream):
    header = stream.read(64)
    if len(header) < 52 or header[:4] != b"\x7fELF" or header[4] not in (1, 2) or header[5] not in (1, 2):
        raise ValueError("vmlinux must be an ELF file")
    encoding = "<" if header[5] == 1 else ">"
    elf_class = header[4]
    if elf_class == 2 and len(header) < 64:
        raise ValueError("Truncated 64-bit vmlinux ELF header")
    if elf_class == 2:
        values = {
            "program_offset": struct.unpack_from(encoding + "Q", header, 32)[0],
            "program_entry_size": struct.unpack_from(encoding + "H", header, 54)[0],
            "program_count": struct.unpack_from(encoding + "H", header, 56)[0],
            "section_offset": struct.unpack_from(encoding + "Q", header, 40)[0],
            "section_entry_size": struct.unpack_from(encoding + "H", header, 58)[0],
            "section_count": struct.unpack_from(encoding + "H", header, 60)[0],
        }
    else:
        values = {
            "program_offset": struct.unpack_from(encoding + "I", header, 28)[0],
            "program_entry_size": struct.unpack_from(encoding + "H", header, 42)[0],
            "program_count": struct.unpack_from(encoding + "H", header, 44)[0],
            "section_offset": struct.unpack_from(encoding + "I", header, 32)[0],
            "section_entry_size": struct.unpack_from(encoding + "H", header, 46)[0],
            "section_count": struct.unpack_from(encoding + "H", header, 48)[0],
        }
    return elf_class, encoding, values


def vmlinux_build_id(path):
    with Path(path).open("rb") as stream:
        elf_class, encoding, header = _elf_header(stream)
        program_size = 56 if elf_class == 2 else 32
        if header["program_count"] > 4096 or (
                header["program_count"] and header["program_entry_size"] < program_size):
            raise ValueError("Invalid vmlinux program headers")
        for number in range(header["program_count"]):
            stream.seek(header["program_offset"] + number * header["program_entry_size"])
            entry = stream.read(program_size)
            if len(entry) != program_size:
                raise ValueError("Truncated vmlinux program header")
            if struct.unpack_from(encoding + "I", entry, 0)[0] != 4:
                continue
            offset_at, size_at = (8, 32) if elf_class == 2 else (4, 16)
            format_code = "Q" if elf_class == 2 else "I"
            offset = struct.unpack_from(encoding + format_code, entry, offset_at)[0]
            size = struct.unpack_from(encoding + format_code, entry, size_at)[0]
            if size > 16 * 1024 * 1024:
                raise ValueError("Oversized vmlinux note segment")
            stream.seek(offset)
            notes = stream.read(size)
            if len(notes) != size:
                raise ValueError("Truncated vmlinux note segment")
            value = gnu_build_id_from_notes(notes, encoding)
            if value:
                return value
        section_size = 64 if elf_class == 2 else 40
        if header["section_count"] > 4096 or (
                header["section_count"] and header["section_entry_size"] < section_size):
            raise ValueError("Invalid vmlinux section headers")
        for number in range(header["section_count"]):
            stream.seek(header["section_offset"] + number * header["section_entry_size"])
            entry = stream.read(section_size)
            if len(entry) != section_size:
                raise ValueError("Truncated vmlinux section header")
            if struct.unpack_from(encoding + "I", entry, 4)[0] != 7:
                continue
            offset_at, size_at = (24, 32) if elf_class == 2 else (16, 20)
            format_code = "Q" if elf_class == 2 else "I"
            offset = struct.unpack_from(encoding + format_code, entry, offset_at)[0]
            size = struct.unpack_from(encoding + format_code, entry, size_at)[0]
            if size > 16 * 1024 * 1024:
                raise ValueError("Oversized vmlinux note section")
            stream.seek(offset)
            notes = stream.read(size)
            if len(notes) != size:
                raise ValueError("Truncated vmlinux note section")
            value = gnu_build_id_from_notes(notes, encoding)
            if value:
                return value
    return None


def verify_build_match(build_path, vmlinux_path, snapshot):
    build = read_json(build_path, "build")
    expected = {
        item.get("sha256") for item in build.get("artifacts", [])
        if isinstance(item, dict) and isinstance(item.get("path"), str) and
        isinstance(item.get("sha256"), str) and Path(item["path"]).name == "vmlinux"
    }
    if len(expected) != 1 or not re.fullmatch(r"[0-9a-f]{64}", next(iter(expected)) or ""):
        raise ValueError("Build record needs exactly one vmlinux SHA-256")
    actual = digest(Path(vmlinux_path))
    if actual != next(iter(expected)):
        raise ValueError("Provided vmlinux hash does not match the build record")
    binary_id = vmlinux_build_id(vmlinux_path)
    device_record = snapshot.get("device", {}).get("kernel_build_id", {})
    device_id = device_record.get("value") if device_record.get("status") == "OBSERVED" else None
    if binary_id is None or device_id is None:
        state, reason = "UNKNOWN", "KERNEL_BUILD_ID_UNAVAILABLE"
    elif binary_id == device_id:
        state, reason = "MATCHED", "GNU_BUILD_ID_EQUAL"
    else:
        state, reason = "MISMATCH", "GNU_BUILD_ID_DIFFERS"
    return {
        "state": state, "reason": reason,
        "build_sha256": digest(Path(build_path)),
        "vmlinux_sha256": actual,
        "vmlinux_build_id": binary_id,
        "device_build_id": device_id,
        "device_command_id": device_record.get("command_id"),
    }
