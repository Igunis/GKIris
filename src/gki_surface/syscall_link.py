"""Verify arm64 syscall dispatch slots against preprocessed source and ELF.

This proves static table linkage for one recorded build. It does not infer
whether a target returns ENOSYS or can be invoked by a device process.
"""

from __future__ import annotations

import json
import re
import struct
from collections import Counter, defaultdict
from pathlib import Path

import ijson

from .model import SCHEMA, digest, read_json, supports_schema


TABLES = {"native": ("arch/arm64/kernel/sys.c", "sys_call_table"),
          "compat": ("arch/arm64/kernel/sys32.c", "compat_sys_call_table")}


def _preprocessed_slots(source: str, name: str) -> list[str]:
    matches = list(re.finditer(r"\bconst\s+syscall_fn_t\s+" + re.escape(name) +
                               r"\[(\d+)\]\s*=\s*\{", source))
    if len(matches) != 1:
        raise ValueError(f"Expected one preprocessed {name} definition")
    count = int(matches[0][1])
    if count < 1 or count > 4096:
        raise ValueError("Unexpected syscall table size")
    end = source.find("};", matches[0].end())
    if end < 0:
        raise ValueError("Unterminated syscall table")
    body = source[matches[0].end():end]
    default = re.findall(r"\[\s*0\s*\.\.\.\s*(\d+)\s*-\s*1\s*\]\s*=\s*"
                         r"(__arm64_[A-Za-z0-9_]+)\s*,", body)
    if len(default) != 1 or int(default[0][0]) != count:
        raise ValueError("Syscall table lacks an exact default range")
    slots = [default[0][1]] * count
    seen = set()
    explicit = list(re.finditer(r"\[\s*(\d+)\s*\]\s*=\s*"
                                r"(__arm64_[A-Za-z0-9_]+)\s*,", body))
    for match in explicit:
        number = int(match[1])
        if number >= count or number in seen:
            raise ValueError("Duplicate or out-of-range syscall number")
        seen.add(number)
        slots[number] = match[2]
    # A residual assignment could otherwise be silently ignored.
    scrubbed = re.sub(r"^\s*#.*$", "", body, flags=re.M)
    scrubbed = re.sub(r"\[\s*0\s*\.\.\.\s*\d+\s*-\s*1\s*\]\s*=\s*"
                      r"__arm64_[A-Za-z0-9_]+\s*,", "", scrubbed)
    scrubbed = re.sub(r"\[\s*\d+\s*\]\s*=\s*__arm64_[A-Za-z0-9_]+\s*,", "", scrubbed)
    if scrubbed.strip():
        raise ValueError("Unparsed preprocessed syscall initializer")
    return slots


def _scan_from_record(build: dict, build_path: Path, evidence_path: Path,
                      source_file: str, table_name: str) -> tuple[list[str], dict]:
    record = json.loads(evidence_path.read_text(encoding="utf-8"))
    if record.get("build", {}).get("sha256") != digest(build_path):
        raise ValueError("Preprocessor record uses another build")
    commands = [row for row in record.get("commands", []) if row.get("file") == source_file]
    matching = [row for row in build["commands"] if row["file"] == source_file]
    if len(commands) != 1 or len(matching) != 1:
        raise ValueError(f"Missing or ambiguous preprocessor command: {source_file}")
    command, original = commands[0], matching[0]
    if (command["id"] != original["id"] or
            command["source_sha256"] != original["source_sha256"] or
            digest(Path(build["source_root"]) / source_file) != original["source_sha256"]):
        raise ValueError("Preprocessor command or source differs from build")
    scan = command["forced_header_scan"]
    if scan["exit_code"] != 0:
        raise ValueError("Preprocessor failed")
    stdout = Path(scan["stdout"]["path"])
    if digest(stdout) != scan["stdout"]["sha256"]:
        raise ValueError("Preprocessor output hash changed")
    slots = _preprocessed_slots(stdout.read_text(encoding="utf-8"), table_name)
    return slots, {"record": str(evidence_path), "record_sha256": digest(evidence_path),
                   "stdout": str(stdout), "stdout_sha256": scan["stdout"]["sha256"],
                   "command_id": command["id"], "source_sha256": command["source_sha256"],
                   "nondefault_target_slots": sum(name != "__arm64_sys_ni_syscall" for name in slots)}


class _Elf:
    def __init__(self, path: Path):
        self.path = path
        self.stream = path.open("rb")
        header = self._read(0, 64)
        if header[:6] != b"\x7fELF\x02\x01" or struct.unpack_from("<HH", header, 16) != (3, 183):
            raise ValueError("Expected little-endian AArch64 ELF64 ET_DYN")
        offset = struct.unpack_from("<Q", header, 40)[0]
        size, count, names_index = struct.unpack_from("<HHH", header, 58)
        if size != 64 or not 0 < names_index < count < 4096:
            raise ValueError("Invalid ELF section table")
        sections = [struct.unpack("<IIQQQQIIQQ", self._read(offset + i * size, size))
                    for i in range(count)]
        names = self._read(sections[names_index][4], sections[names_index][5])
        self.sections = {}
        for row in sections:
            start = row[0]
            end = names.find(b"\0", start)
            if start >= len(names) or end < 0:
                raise ValueError("Invalid ELF section name")
            name = names[start:end].decode("ascii")
            if name in self.sections:
                raise ValueError("Repeated ELF section name")
            self.sections[name] = row
        self.symbols = self._symbols()
        self.relocations = self._relocations()

    def close(self):
        self.stream.close()

    def _read(self, offset: int, size: int) -> bytes:
        if offset < 0 or size < 0 or offset + size > self.path.stat().st_size:
            raise ValueError("ELF read outside file")
        self.stream.seek(offset)
        data = self.stream.read(size)
        if len(data) != size:
            raise ValueError("Truncated ELF")
        return data

    def _section(self, name: str) -> tuple:
        if name not in self.sections:
            raise ValueError(f"Missing ELF section {name}")
        return self.sections[name]

    def _symbols(self) -> dict[str, list[dict]]:
        table = self._section(".symtab")
        strings = self._section(".strtab")
        if table[9] != 24 or table[5] % 24:
            raise ValueError("Invalid ELF symbol table")
        names = self._read(strings[4], strings[5])
        result = defaultdict(list)
        data = self._read(table[4], table[5])
        for offset in range(0, len(data), 24):
            index, info, _, section, value, size = struct.unpack_from("<IBBHQQ", data, offset)
            if not index or section == 0:
                continue
            end = names.find(b"\0", index)
            if index >= len(names) or end < 0:
                raise ValueError("Invalid ELF symbol name")
            name = names[index:end].decode("utf-8", "replace")
            if name in {"sys_call_table", "compat_sys_call_table", "sys_ni_syscall"} or name.startswith("__arm64_"):
                result[name].append({"address": value, "size": size,
                                     "binding": {0: "LOCAL", 1: "GLOBAL", 2: "WEAK"}.get(info >> 4, "OTHER"),
                                     "type": info & 15, "section": section})
        return result

    def symbol(self, name: str) -> dict:
        entries = self.symbols.get(name, [])
        if len(entries) != 1:
            raise ValueError(f"Missing or ambiguous ELF symbol {name}: {len(entries)}")
        return entries[0]

    def _relocations(self) -> set[int]:
        result = set()
        if ".relr.dyn" in self.sections:
            row = self._section(".relr.dyn")
            if row[5] % 8:
                raise ValueError("Invalid RELR size")
            base = None
            for (word,) in struct.iter_unpack("<Q", self._read(row[4], row[5])):
                if word & 1:
                    if base is None:
                        raise ValueError("RELR bitmap before base")
                    for bit in range(1, 64):
                        if word & (1 << bit):
                            result.add(base + (bit - 1) * 8)
                    base += 63 * 8
                else:
                    result.add(word)
                    base = word + 8
        if ".rela.dyn" in self.sections:
            row = self._section(".rela.dyn")
            if row[5] % 24:
                raise ValueError("Invalid RELA size")
            for offset, info, _ in struct.iter_unpack("<QQq", self._read(row[4], row[5])):
                if info & 0xffffffff == 1027:  # R_AARCH64_RELATIVE
                    result.add(offset)
        return result

    def table(self, name: str, count: int) -> tuple[int, list[int]]:
        symbol = self.symbol(name)
        section = self._section(".rodata")
        address = symbol["address"]
        if (symbol["size"] != count * 8 or address < section[3] or
                address + count * 8 > section[3] + section[5]):
            raise ValueError(f"Table {name} does not fit .rodata")
        offset = section[4] + address - section[3]
        return address, [item[0] for item in struct.iter_unpack("<Q", self._read(offset, count * 8))]

    def function_bytes(self, name: str) -> bytes:
        symbol = self.symbol(name)
        section = self._section(".text")
        if (symbol["type"] != 2 or symbol["size"] < 1 or symbol["size"] > 4096 or
                not section[3] <= symbol["address"] or
                symbol["address"] + symbol["size"] > section[3] + section[5]):
            raise ValueError(f"Function {name} is not a bounded text symbol")
        return self._read(section[4] + symbol["address"] - section[3], symbol["size"])


def _system_map(path: Path) -> dict[str, set[int]]:
    result = defaultdict(set)
    for line in path.read_text(encoding="ascii").splitlines():
        fields = line.split()
        if len(fields) == 3 and (fields[2].startswith("__arm64_") or
                                 fields[2] in {"sys_call_table", "compat_sys_call_table", "sys_ni_syscall"}):
            result[fields[2]].add(int(fields[0], 16))
    return result


def _direct_ni_wrapper_calls(body: bytes, wrapper_address: int, target_address: int) -> bool:
    if (len(body) != 28 or body[:12] != bytes.fromhex("3f2303d5fd7bbfa9fd030091") or
            body[16:] != bytes.fromhex("fd7bc1a8bf2303d5c0035fd6")):
        return False
    branch = struct.unpack_from("<I", body, 12)[0]
    if branch & 0xfc000000 != 0x94000000:
        return False
    displacement = branch & ((1 << 26) - 1)
    displacement = ((displacement ^ (1 << 25)) - (1 << 25)) << 2
    return wrapper_address + 12 + displacement == target_address


def _analysis_declarations(path: Path, build: dict) -> dict[tuple[str, int], list[dict]]:
    metadata = {}
    with path.open("rb") as stream:
        for prefix, event, value in ijson.parse(stream):
            if prefix in {"schema", "kind", "source_root", "config_sha256"} and event == "string":
                metadata[prefix] = value
                if len(metadata) == 4:
                    break
    if (not supports_schema(metadata.get("schema")) or metadata.get("kind") != "analysis" or
            metadata.get("source_root") != build["source_root"] or
            metadata.get("config_sha256") != build["config"]["sha256"]):
        raise ValueError("Analysis does not match build")
    result = defaultdict(list)
    source_hashes = {}
    with path.open("rb") as stream:
        for row in ijson.items(stream, "syscalls.item"):
            source = row["source"]
            file = source["path"]
            if file not in source_hashes:
                source_hashes[file] = digest(Path(build["source_root"]) / file)
            if source_hashes[file] != source["sha256"]:
                raise ValueError("Analysis syscall source hash changed")
            if isinstance(row.get("number"), int):
                result[(row["abi"], row["number"])].append(
                    {"id": row["id"], "entry": row["entry"], "state": row["state"]})
    return result


def verify_syscall_link(build_path: Path, native_evidence: Path, compat_evidence: Path,
                        analysis_path: Path | None = None) -> dict:
    build_path = build_path.resolve()
    build = read_json(build_path, "build")
    artifacts = {}
    for row in build["artifacts"]:
        name = Path(row["path"]).name
        if name in {"vmlinux", "System.map"}:
            if name in artifacts or digest(Path(row["path"])) != row["sha256"]:
                raise ValueError("Build artifact missing, repeated or hash changed")
            artifacts[name] = Path(row["path"])
    if set(artifacts) != {"vmlinux", "System.map"}:
        raise ValueError("Build needs vmlinux and System.map")
    evidence_paths = {"native": native_evidence.resolve(), "compat": compat_evidence.resolve()}
    preprocessed = {}
    scan_records = {}
    for abi, (source_file, table_name) in TABLES.items():
        preprocessed[abi], scan_records[abi] = _scan_from_record(
            build, build_path, evidence_paths[abi], source_file, table_name)
    declarations = _analysis_declarations(analysis_path.resolve(), build) if analysis_path else {}
    mapped = _system_map(artifacts["System.map"])
    elf = _Elf(artifacts["vmlinux"])
    try:
        rows = []
        text_section = elf._section(".text")
        errno_header = Path(build["source_root"]) / "include/uapi/asm-generic/errno.h"
        errno_text = errno_header.read_text(encoding="utf-8") if errno_header.is_file() else ""
        errno_is_38 = bool(re.search(r"(?m)^#\s*define\s+ENOSYS\s+38(?:\s|$)", errno_text))
        return_negative_38 = bytes.fromhex("a0048092c0035fd6")  # movn x0, #37; ret
        ni_body_confirmed = False
        ni_proof = None
        if errno_is_38 and mapped.get("sys_ni_syscall"):
            ni_symbol = elf.symbol("sys_ni_syscall")
            ni_body = elf.function_bytes("sys_ni_syscall")
            wrapper_body = elf.function_bytes("__arm64_sys_ni_syscall")
            ni_body_confirmed = (mapped["sys_ni_syscall"] == {ni_symbol["address"]} and
                                 ni_body == return_negative_38 and
                                 _direct_ni_wrapper_calls(
                                     wrapper_body, elf.symbol("__arm64_sys_ni_syscall")["address"],
                                     ni_symbol["address"]))
            if ni_body_confirmed:
                ni_proof = {"errno_header": str(errno_header), "errno_header_sha256": digest(errno_header),
                            "sys_ni_address": hex(ni_symbol["address"]),
                            "sys_ni_body": ni_body.hex(), "wrapper_body": wrapper_body.hex(),
                            "weak_body_pattern": return_negative_38.hex()}
        for abi, (_, table_name) in TABLES.items():
            expected = preprocessed[abi]
            table_address, table_values = elf.table(table_name, len(expected))
            if mapped.get(table_name) != {table_address}:
                raise ValueError(f"System.map disagrees on {table_name}")
            for number, (name, actual) in enumerate(zip(expected, table_values)):
                symbol = elf.symbol(name)
                if (symbol["type"] != 2 or symbol["binding"] not in {"GLOBAL", "WEAK"} or
                        not text_section[3] <= symbol["address"] < text_section[3] + text_section[5]):
                    raise ValueError(f"{name} is not a linked global or weak text function")
                if symbol["address"] != actual or mapped.get(name) != {actual}:
                    raise ValueError(f"{abi} syscall {number} differs from {name} in ELF/System.map")
                slot_address = table_address + number * 8
                if slot_address not in elf.relocations:
                    raise ValueError(f"{abi} syscall {number} lacks a relative relocation")
                semantics = "UNKNOWN"
                body_evidence = None
                if ni_body_confirmed and name == "__arm64_sys_ni_syscall":
                    semantics = "ENOSYS_STATIC_BODY_CONFIRMED"
                    body_evidence = {"kind": "DIRECT_NI_WRAPPER", "symbol": name}
                elif errno_is_38 and symbol["binding"] == "WEAK" and \
                        elf.function_bytes(name) == return_negative_38:
                    semantics = "ENOSYS_STATIC_BODY_CONFIRMED"
                    body_evidence = {"kind": "WEAK_DIRECT_RETURN", "symbol": name,
                                     "body": return_negative_38.hex()}
                rows.append({"abi": abi, "number": number, "table_slot_address": hex(slot_address),
                             "target_symbol": name, "target_address": hex(actual),
                             "target_binding": symbol["binding"], "state": "ELF_TABLE_TARGET_CONFIRMED",
                             "analysis_number_declarations": [
                                 {**item, "entry_matches_target": item["entry"] == name}
                                 for item in declarations.get((abi, number), [])],
                             "target_semantics": semantics, "body_evidence": body_evidence,
                             "runtime_invocation": "UNKNOWN"})
    finally:
        elf.close()
    counts = Counter(row["target_binding"] for row in rows)
    enosys = Counter(row["abi"] for row in rows
                     if row["target_semantics"] == "ENOSYS_STATIC_BODY_CONFIRMED")
    return {"schema": SCHEMA, "kind": "syscall-link", "source_root": build["source_root"],
            "config_sha256": build["config"]["sha256"],
            "inputs": {"build": {"path": str(build_path), "sha256": digest(build_path)},
                       "analysis": ({"path": str(analysis_path.resolve()),
                                     "sha256": digest(analysis_path)} if analysis_path else None),
                       "vmlinux": {"path": str(artifacts["vmlinux"]),
                                    "sha256": digest(artifacts["vmlinux"])},
                       "system_map": {"path": str(artifacts["System.map"]),
                                      "sha256": digest(artifacts["System.map"])},
                       "preprocessor": scan_records, "ni_body_proof": ni_proof},
            "slots": rows,
            "summary": {"slots": len(rows), "native_slots": len(preprocessed["native"]),
                        "compat_slots": len(preprocessed["compat"]),
                        "verified_slots": len(rows), "target_bindings": dict(counts),
                        "enosys_static_body_slots": dict(enosys),
                        "other_target_slots": len(rows) - sum(enosys.values()),
                        "analysis_slots_with_number_declarations": sum(
                            bool(row["analysis_number_declarations"]) for row in rows),
                        "analysis_declarations_matching_target": sum(
                            item["entry_matches_target"] for row in rows
                            for item in row["analysis_number_declarations"])},
            "limitations": ["Table slots and target addresses are verified for this static ELF build only.",
                            "Analysis declarations are joined by ABI and number; source entry names can differ through macros or inactive guards.",
                            "ENOSYS body classification requires the exact arm64 return bytes and, for the default wrapper, a verified direct branch to sys_ni_syscall.",
                            "Other target bodies and runtime syscall availability are not classified by this table check.",
                            "Runtime syscall availability, seccomp and access policy are not evaluated."]}
