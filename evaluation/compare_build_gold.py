"""Score a frozen holdout build review against independently projected output."""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
from pathlib import Path

from evaluation import CASES_DIR, SNAPSHOTS_DIR
from evaluation.compare import compare
from evaluation.validate_cases import validate


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _elf_pointer(path: Path, address: int) -> tuple[int, int]:
    with path.open("rb") as stream:
        header = stream.read(64)
        if header[:6] != b"\x7fELF\x02\x01" or struct.unpack_from("<HH", header, 16) != (3, 183):
            raise ValueError("Expected AArch64 little-endian ELF64 vmlinux")
        phoff = struct.unpack_from("<Q", header, 32)[0]
        phsize, phcount = struct.unpack_from("<HH", header, 54)
        if phsize != 56 or phcount > 1024:
            raise ValueError("Invalid vmlinux program headers")
        stream.seek(phoff)
        headers = [struct.unpack("<IIQQQQQQ", stream.read(phsize)) for _ in range(phcount)]
        for typ, _, offset, vaddr, _, filesz, _, _ in headers:
            if typ == 1 and vaddr <= address and address + 8 <= vaddr + filesz:
                file_offset = offset + address - vaddr
                stream.seek(file_offset)
                return file_offset, struct.unpack("<Q", stream.read(8))[0]
    raise ValueError("Table slot is outside file-backed vmlinux PT_LOAD")


def score(gold_path: Path, predictions_path: Path, source_root: Path) -> dict:
    gold = json.loads(gold_path.read_text(encoding="utf-8"))
    if gold.get("format") != "gki-surface/manual-build-gold" or gold.get("version") != 1:
        raise ValueError("Unexpected build gold format")
    for key in ("build", "build_evidence", "system_map", "vmlinux"):
        ref = gold[key]
        if digest(Path(ref["path"])) != ref["sha256"]:
            raise ValueError(f"Frozen {key} hash differs")
    build = json.loads(Path(gold["build"]["path"]).read_text(encoding="utf-8"))
    observed_build = json.loads(Path(gold["build_evidence"]["path"]).read_text(encoding="utf-8"))
    build_artifacts = {(r["path"], r["sha256"]) for r in build["artifacts"] if r["exists"]}
    if (build["source_root"] != str(source_root.resolve()) or
            observed_build.get("format") != "gki-surface/ast-merge-build-evidence" or
            observed_build.get("invocation", {}).get("exit_code") != 0 or
            {k: build["config"][k] for k in ("path", "sha256")} != observed_build["config"] or
            build["compile_database"] != observed_build["compile_database"] or
            build_artifacts != {(r["path"], r["sha256"]) for r in observed_build["artifacts"]} or
            any((gold[key]["path"], gold[key]["sha256"]) not in build_artifacts
                for key in ("system_map", "vmlinux"))):
        raise ValueError("Frozen build source or config differs")
    commands = {row["file"]: row for row in build["commands"]}
    system_map = Path(gold["system_map"]["path"]).read_text(encoding="utf-8").splitlines()
    cases = []
    for row in gold["cases"]:
        cases_path = CASES_DIR / row["case_file"]
        snapshot_path = SNAPSHOTS_DIR / row["snapshot_file"]
        if digest(cases_path) != row["case_file_sha256"] or digest(snapshot_path) != row["snapshot_file_sha256"]:
            raise ValueError(f"Frozen case/snapshot differs: {row['id']}")
        validate(source_root, snapshot_path, cases_path)
        matches = [case for case in json.loads(cases_path.read_text(encoding="utf-8"))
                   if case["id"] == row["id"]]
        if len(matches) != 1 or row["status"] != "BUILTIN_LINKED":
            raise ValueError(f"Missing frozen case or status: {row['id']}")
        case = matches[0]
        reviewed_kbuild = {(e["path"], e["line"]) for e in case["evidence"]
                           if e["path"].endswith("Makefile")}
        frozen_kbuild = {(e["path"], e["line"]) for e in row["kbuild_source_lines"]}
        if not frozen_kbuild or frozen_kbuild != reviewed_kbuild:
            raise ValueError(f"Frozen Kbuild evidence differs: {row['id']}")
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
        if (case["family"] != row["family"] or case["handler"] != row["handler"]
                or case["analysis_locator"]["path"] != row["source"]
                or snapshot["sha256"][row["source"]] != row["source_sha256"]):
            raise ValueError(f"Frozen source label differs: {row['id']}")
        for selected in row["config"]:
            if build["config"]["values"].get(selected["symbol"]) != selected["value"]:
                raise ValueError(f"Frozen config differs: {row['id']}")
        compile_source = row.get("compat_table", {}).get("source", row["source"])
        command = commands.get(compile_source)
        if (command is None or command["module"] or command["id"] != row["command_id"]
                or command["output"] != row["object_output"] or
                digest(source_root / compile_source) != command["source_sha256"]):
            raise ValueError(f"Frozen compile command differs: {row['id']}")
        if compile_source == row["source"] and command["source_sha256"] != row["source_sha256"]:
            raise ValueError(f"Frozen compile source hash differs: {row['id']}")
        symbol = row["system_map_symbol"]
        expected_line = f"{symbol['address']} {symbol['binding']} {symbol['name']}"
        if system_map[symbol["line"] - 1] != expected_line:
            raise ValueError(f"Frozen System.map symbol differs: {row['id']}")
        if sum(line.endswith(" " + symbol["name"]) for line in system_map) != 1:
            raise ValueError(f"Frozen System.map symbol is ambiguous: {row['id']}")
        if "compat_table" in row:
            table = row["compat_table"]
            implementation = commands.get(row["implementation_source"])
            if (implementation is None or implementation["module"] or
                    implementation["id"] != row["implementation_command_id"] or
                    implementation["source_sha256"] != row["implementation_source_sha256"]):
                raise ValueError("Frozen compat implementation command differs")
            stdout = Path(table["preprocessed_stdout"])
            if (digest(stdout) != table["preprocessed_stdout_sha256"] or
                    stdout.read_text(encoding="utf-8").splitlines()[table["line"] - 1].strip() !=
                    table["initializer"]):
                raise ValueError("Frozen compat initializer differs")
            slot_address = int(table["slot_address"], 16)
            table_line = system_map[table["table_symbol_map_line"] - 1]
            if (not table_line.endswith(" " + table["table_symbol"]) or
                    slot_address != int(table_line.split()[0], 16) + table["slot"] * 8):
                raise ValueError("Frozen compat table address differs")
            file_offset, pointer = _elf_pointer(Path(gold["vmlinux"]["path"]), slot_address)
            if (file_offset != int(table["slot_file_offset"], 16) or
                    pointer != int(table["slot_file_value"], 16) or
                    pointer != int(symbol["address"], 16)):
                raise ValueError("Frozen compat ELF table slot differs")
        cases.append({**case, "build_status": row["status"]})
    predictions_doc = json.loads(predictions_path.read_text(encoding="utf-8"))
    if predictions_doc.get("schema") != "evaluation-predictions/1":
        raise ValueError("Unexpected predictions format")
    result = compare(cases, predictions_doc["predictions"], "holdout")
    result["provenance"] = {"build_gold_sha256": digest(gold_path),
                            "predictions_sha256": digest(predictions_path),
                            "build_sha256": gold["build"]["sha256"]}
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gold", type=Path, required=True)
    parser.add_argument("--predictions", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = score(args.gold, args.predictions, args.source)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result["axes"], ensure_ascii=False))


if __name__ == "__main__":
    main()
