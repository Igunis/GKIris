"""Join compile commands, module metadata, Kbuild and source interfaces.

Exact module relocations and same-build BTF offsets can corroborate a field
link when Clang also confirms its source binding. Runtime deployment and
unsupported make expressions remain unresolved.
"""

from __future__ import annotations

import json
import posixpath
import re
import struct
from collections import Counter, defaultdict
from pathlib import Path

import ijson

from .btf_layout import BtfLayouts
from .kbuild import Kbuild
from .model import SCHEMA, digest, identity, read_json, supports_schema
from .module_elf import ModuleElf


def _selector(selector: str, values: dict, *, module_object: bool) -> bool:
    if selector == "objs":
        return not module_object
    if selector in {"y", "m"}:
        return selector == "m" if module_object else True
    match = re.fullmatch(r"\$\((CONFIG_\w+)\)", selector)
    if match:
        value = values.get(match[1], "n")
        return value == "m" if module_object else value in {"y", "m"}
    # Used by net/l2tp/Makefile: build the PPP target as a module when L2TP=m.
    match = re.fullmatch(r"\$\(subst y,\$\((CONFIG_\w+)\),\$\((CONFIG_\w+)\)\)", selector)
    if match:
        first, second = values.get(match[1], "n"), values.get(match[2], "n")
        selected = second.replace("y", first)
        return selected == "m" if module_object else selected in {"y", "m"}
    return False


def _module_rules(kbuild: Kbuild, root: Path, directory: str) -> list[dict]:
    rules = list(kbuild.rules(root / directory))
    makefile = root / directory / "Makefile"
    if makefile.is_file():
        nested = 0
        for line, raw in enumerate(makefile.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            stripped = raw.strip()
            if re.match(r"(?:ifeq|ifneq|ifdef|ifndef)\b", stripped):
                nested += 1
            elif stripped == "endif":
                nested = max(0, nested - 1)
            if nested:
                continue
            match = re.fullmatch(
                r"obj-(\$\(subst y,\$\(CONFIG_\w+\),\$\(CONFIG_\w+\)\))\s*\+=\s*([A-Za-z0-9_.-]+\.o)",
                stripped)
            if match:
                rules.append({"owner": "obj", "selector": match[1], "operator": "+=",
                              "value": match[2], "guard": "1",
                              "path": makefile.relative_to(root).as_posix(), "line": line})
    for include in list(rules):
        if include.get("reason") != "KBUILD_UNRESOLVED_INCLUDE" or include["guard"] != "1":
            continue
        match = re.fullmatch(r"\$\(srctree\)/([A-Za-z0-9_./-]+)", include["value"])
        if not match:
            continue
        path = (root / match[1]).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            continue
        included = kbuild.rules(path.parent)
        if not included or any(row["path"] != path.relative_to(root).as_posix() for row in included):
            continue
        variables = dict(re.findall(r"(?m)^([A-Za-z_]\w*)\s*\?=\s*([A-Za-z0-9_./-]+)\s*$",
                                    path.read_text(encoding="utf-8", errors="replace")))
        for row in included:
            value = row.get("value", "")
            for name, replacement in variables.items():
                value = value.replace("$(" + name + ")", replacement)
            rules.append({**row, "value": value,
                          "include_evidence": {"path": include["path"], "line": include["line"]}})
    return rules


def _targets(rule: dict, directory: str) -> set[str]:
    return {posixpath.normpath(posixpath.join(directory, token)) for token in rule["value"].split()
            if re.fullmatch(r"[A-Za-z0-9_./+-]+\.o", token)}


def _rule_evidence(rule: dict) -> dict:
    result = {"path": rule["path"], "line": rule["line"], "selector": rule["selector"],
              "value": rule["value"]}
    if "include_evidence" in rule:
        result["included_from"] = rule["include_evidence"]
    return result


def _module_name(command: dict) -> str | None:
    names = [arg.split("=", 1)[1].strip('"') for arg in command["arguments"]
             if arg.startswith("-DKBUILD_MODNAME=")]
    return names[0] if len(names) == 1 and re.fullmatch(r"[A-Za-z0-9_]+", names[0]) else None


def _direct_artifact_unchanged(artifact_id: str, artifacts: dict) -> bool:
    row = artifacts.get(artifact_id, {})
    path = Path(row.get("path", ""))
    return (row.get("kind") == "file" and row.get("status") == "HASHED"
            and path.is_file() and digest(path) == row.get("sha256"))


def _object_list_membership(command: dict, module: dict, object_orders: list[dict],
                            module_lists: list[dict], artifacts: dict) -> dict | None:
    if module.get("package") is not None or not isinstance(command.get("output"), str):
        return None
    scope, path = module.get("artifact_scope"), module["path"]
    matching_lists = [row for row in module_lists if row["artifact_scope"] == scope
                      and row.get("package") is None and row["module_path"] == path
                      and _direct_artifact_unchanged(row["artifact_id"], artifacts)]
    stem = posixpath.basename(path)[:-3]
    matching_orders = [row for row in object_orders if row["artifact_scope"] == scope
                       and row.get("package") is None and posixpath.basename(row["path"]) == stem + ".o"
                       and _direct_artifact_unchanged(row["artifact_id"], artifacts)]
    if len(matching_lists) != 1 or len(matching_orders) != 1:
        return None
    cwd = command["directory"]
    output = posixpath.normpath(posixpath.join(cwd, command["output"]))
    members = [posixpath.normpath(posixpath.join(cwd, member))
               for member in matching_lists[0]["members"]]
    order = posixpath.normpath(posixpath.join(cwd, matching_orders[0]["path"]))
    if output not in members or posixpath.dirname(output) != posixpath.dirname(order):
        return None
    return {"state": "MODULE_MEMBER_COMPILE_CONTEXT", "module_id": module["id"],
            "module_path": path, "module_binary_artifacts": module["binary_artifacts"],
            "object_list_evidence": {"artifact_id": matching_lists[0]["artifact_id"],
                                     "member": command["output"]},
            "object_order_evidence": {"artifact_id": matching_orders[0]["artifact_id"],
                                      "module_object": matching_orders[0]["path"]},
            "source_sha256": command["source_sha256"],
            "final_symbol_linkage": "UNKNOWN", "deployment_state": "UNKNOWN"}


def _module_membership(command: dict, modules: dict, kbuild: Kbuild,
                       root: Path, values: dict, artifacts: dict,
                       object_orders: list[dict] = (), module_lists: list[dict] = ()) -> dict:
    name = _module_name(command)
    if name is None:
        return {"state": "UNKNOWN", "reason": "MODULE_NAME_NOT_UNIQUE_IN_COMPILATION_COMMAND"}
    candidates = modules.get(name, [])
    if len(candidates) != 1:
        return {"state": "UNKNOWN", "reason": "MODULE_ARTIFACT_NOT_UNIQUE", "candidates": len(candidates)}
    module = candidates[0]
    binary_ids = module["binary_artifacts"]
    if not binary_ids or any(artifacts.get(item, {}).get("status") != "HASHED" for item in binary_ids):
        return {"state": "UNKNOWN", "reason": "MODULE_BINARY_NOT_HASHED"}
    relative = module["path"]
    directory, stem = posixpath.dirname(relative), posixpath.basename(relative)[:-3]
    module_object = posixpath.join(directory, stem + ".o")
    source_object = posixpath.normpath(command["file"][:-2] + ".o")
    rules = _module_rules(kbuild, root, directory)
    owners = [rule for rule in rules if rule.get("owner") == "obj" and rule.get("guard") == "1"
              and _selector(rule["selector"], values, module_object=True)
              and module_object in _targets(rule, directory)]
    members = [rule for rule in rules if rule.get("owner") == stem and rule.get("guard") == "1"
               and _selector(rule["selector"], values, module_object=False)
               and source_object in _targets(rule, directory)]
    source = root / command["file"]
    if not owners or source_object != module_object and not members:
        if source.is_file() and digest(source) == command["source_sha256"]:
            recovered = _object_list_membership(command, module, object_orders, module_lists, artifacts)
            if recovered is not None:
                return recovered
        return {"state": "UNKNOWN", "reason": "KBUILD_MODULE_MEMBERSHIP_NOT_PROVEN",
                "module_path_candidate": relative}
    if not source.is_file() or digest(source) != command["source_sha256"]:
        return {"state": "UNKNOWN", "reason": "COMPILE_SOURCE_HASH_MISMATCH"}
    return {"state": "MODULE_MEMBER_COMPILE_CONTEXT", "module_id": module["id"],
            "module_path": relative, "module_binary_artifacts": binary_ids,
            "kbuild_evidence": [_rule_evidence(rule) for rule in owners + members],
            "source_sha256": command["source_sha256"],
            "final_symbol_linkage": "UNKNOWN", "deployment_state": "UNKNOWN"}


def _analysis_metadata(path: Path) -> dict:
    wanted = {"schema", "kind", "source_root", "config_sha256", "source_digest"}
    result = {}
    with path.open("rb") as stream:
        for prefix, event, value in ijson.parse(stream):
            if prefix in wanted and event == "string":
                result[prefix] = value
                if result.keys() >= wanted:
                    break
    if not supports_schema(result.get("schema")) or result.get("kind") != "analysis" or result.keys() < wanted:
        raise ValueError("Analysis metadata is incomplete or invalid")
    return result


def _module_elf_reader(module: dict, artifacts: dict) -> tuple[ModuleElf | None, dict]:
    binary_hashes = {artifacts.get(item, {}).get("sha256") for item in module["binary_artifacts"]}
    if len(binary_hashes) != 1 or None in binary_hashes:
        return None, {"state": "UNKNOWN", "reason": "MODULE_BINARY_HASH_NOT_UNIQUE"}
    if not module.get("artifact_scope"):
        return None, {"state": "UNKNOWN", "reason": "DIRECT_MODULE_ELF_NOT_AVAILABLE"}
    path = Path(module["artifact_scope"]) / module["path"]
    if not path.is_file():
        return None, {"state": "UNKNOWN", "reason": "DIRECT_MODULE_ELF_NOT_AVAILABLE"}
    expected = next(iter(binary_hashes))
    if digest(path) != expected:
        return None, {"state": "UNKNOWN", "reason": "DIRECT_MODULE_ELF_HASH_MISMATCH"}
    try:
        reader = ModuleElf(path)
    except (OSError, ValueError):
        return None, {"state": "UNKNOWN", "reason": "MODULE_ELF_PARSE_ERROR"}
    return reader, {"path": str(path), "sha256": expected}


def _vmlinux_btf(build: dict, inventory: dict) -> tuple[BtfLayouts | None, dict]:
    candidates = [row for row in build["artifacts"] if Path(row["path"]).name == "vmlinux"
                  and row.get("exists")]
    if len(candidates) != 1:
        return None, {"state": "UNKNOWN", "reason": "VMLINUX_ARTIFACT_NOT_UNIQUE"}
    expected = candidates[0]
    matching = [row for row in inventory["artifacts"] if row.get("path") == expected["path"]
                and row.get("status") == "HASHED" and row.get("sha256") == expected["sha256"]]
    if len(matching) != 1:
        return None, {"state": "UNKNOWN", "reason": "VMLINUX_INVENTORY_HASH_MISMATCH"}
    path = Path(expected["path"])
    if not path.is_file() or digest(path) != expected["sha256"]:
        return None, {"state": "UNKNOWN", "reason": "VMLINUX_CURRENT_HASH_MISMATCH"}
    try:
        layouts = BtfLayouts(path)
    except (OSError, ValueError, struct.error):
        return None, {"state": "UNKNOWN", "reason": "VMLINUX_BTF_PARSE_ERROR"}
    return layouts, {"path": str(path), "sha256": expected["sha256"]}


def _build_attestation(build: dict, evidence_path: Path) -> dict:
    evidence_path = evidence_path.resolve()
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    if (evidence.get("format") != "gki-surface/ast-merge-build-evidence"
            or evidence.get("version") != 1 or evidence.get("source_root") != build["source_root"]
            or evidence.get("target") != build["target"]
            or evidence.get("invocation", {}).get("exit_code") != 0):
        raise ValueError("Build attestation metadata or invocation differs from build")
    for name in ("config", "compile_database"):
        expected = build[name]
        if (evidence.get(name) != {"path": expected["path"], "sha256": expected["sha256"]}
                or digest(Path(expected["path"])) != expected["sha256"]):
            raise ValueError(f"Build attestation {name} hash differs from build")
    expected_artifacts = {(row["path"], row["sha256"]) for row in build["artifacts"] if row["exists"]}
    observed_artifacts = {(row["path"], row["sha256"]) for row in evidence.get("artifacts", [])}
    if expected_artifacts != observed_artifacts or len(observed_artifacts) != len(evidence.get("artifacts", [])):
        raise ValueError("Build attestation artifact set differs from build")
    return {"path": str(evidence_path), "sha256": digest(evidence_path),
            "state": "BUILD_INVOCATION_AND_INPUT_HASHES_MATCHED"}


def _system_map(build: dict, inventory: dict, wanted: set[str]) -> tuple[dict, dict]:
    candidates = [row for row in build["artifacts"] if Path(row["path"]).name == "System.map"
                  and row.get("exists")]
    if len(candidates) != 1:
        raise ValueError("Build attestation needs one System.map artifact")
    expected = candidates[0]
    matching = [row for row in inventory["artifacts"] if row.get("path") == expected["path"]
                and row.get("status") == "HASHED" and row.get("sha256") == expected["sha256"]]
    if len(matching) != 1:
        raise ValueError("System.map inventory hash differs from build")
    path = Path(expected["path"])
    if digest(path) != expected["sha256"]:
        raise ValueError("Current System.map hash differs from build")
    result = defaultdict(list)
    with path.open(encoding="utf-8") as stream:
        for number, line in enumerate(stream, 1):
            match = re.fullmatch(r"([0-9a-fA-F]+) ([A-Za-z]) ([^\s]+)\n?", line)
            if match and match[3] in wanted:
                result[match[3]].append({"line": number, "address": match[1],
                                         "binding": match[2], "name": match[3]})
    return result, {"path": str(path), "sha256": expected["sha256"]}


def link_inventory(build_path: Path, inventory_path: Path, analysis_path: Path,
                   build_evidence_path: Path | None = None) -> dict:
    build_path, inventory_path, analysis_path = (path.resolve() for path in
                                                (build_path, inventory_path, analysis_path))
    build = read_json(build_path, "build")
    if len(build.get("source_roots", {})) > 1:
        raise ValueError("Inventory linkage requires a single component build")
    inventory = read_json(inventory_path, "inventory")
    metadata = _analysis_metadata(analysis_path)
    if not inventory.get("summary", {}).get("valid"):
        raise ValueError("Inventory has unresolved diagnostics")
    if (inventory["source_root"] != build["source_root"] or
            metadata["source_root"] != build["source_root"] or
            inventory["config_sha256"] != build["config"]["sha256"] or
            metadata["config_sha256"] != build["config"]["sha256"] or
            inventory["target"] != build["target"]):
        raise ValueError("Build, inventory and analysis inputs differ")
    root = Path(build["source_root"]).resolve()
    values = build["config"]["values"]
    kbuild = Kbuild(root)
    artifacts = {row["id"]: row for row in inventory["artifacts"]}
    btf_layouts, btf_evidence = _vmlinux_btf(build, inventory)
    attestation = _build_attestation(build, build_evidence_path) if build_evidence_path else None
    modules = defaultdict(list)
    modules_by_id = {}
    object_orders = inventory.get("object_order_entries", [])
    module_lists = inventory.get("module_object_lists", [])
    for row in inventory["components"]:
        if row["kind"] != "module" or "BINARY_PROVIDED" not in row["build_states"]:
            continue
        has_ko_order = "MODULE_ORDER_MANIFEST" in row["build_states"]
        has_object_list = any(item["artifact_scope"] == row.get("artifact_scope")
                              and item.get("package") == row.get("package")
                              and item["module_path"] == row["path"] for item in module_lists)
        if not has_ko_order and not has_object_list:
            continue
        stem = posixpath.basename(row["path"])[:-3]
        modules[re.sub(r"[^A-Za-z0-9_]", "_", stem)].append(row)
        modules_by_id[row["id"]] = row
    by_file = {row["file"]: row for row in build["commands"]}
    if len(by_file) != len(build["commands"]):
        raise ValueError("Compilation database has repeated source paths")
    translation_units = []
    by_command = {}
    for command in build["commands"]:
        membership = (_module_membership(command, modules, kbuild, root, values, artifacts,
                                         object_orders, module_lists)
                      if command["module"] else {"state": "BUILTIN_COMPILE_CONTEXT",
                                                  "final_symbol_linkage": "UNKNOWN"})
        row = {"id": identity("translation-unit-link", command["id"]),
               "command_id": command["id"], "source": command["file"],
               "source_sha256": command["source_sha256"], "object_output": command["output"],
               "module_compilation": command["module"], **membership}
        translation_units.append(row)
        by_command[command["id"]] = row
    interface_links = []
    with analysis_path.open("rb") as stream:
        for item in ijson.items(stream, "interfaces.item"):
            source = item.get("source", {})
            command = by_file.get(source.get("path"))
            if command is None or source.get("sha256") != command["source_sha256"]:
                continue
            tu = by_command[command["id"]]
            interface_links.append({"interface_id": item["id"], "translation_unit_id": tu["id"],
                "command_id": command["id"], "source": source["path"],
                "object": item["object"], "operation": item["operation"], "handler": item["handler"],
                "struct": item.get("struct", ""),
                "binding_state": item["binding_state"], "registration_state": item["registration_state"],
                "module_id": tu.get("module_id"), "module_path": tu.get("module_path"),
                "membership_state": tu["state"], "final_symbol_linkage": "UNKNOWN"})
    module_readers = {}
    for row in interface_links:
        module_id = row["module_id"]
        if module_id is None:
            row["module_elf_relation"] = {"state": "NOT_EVALUATED"}
            continue
        if module_id not in module_readers:
            module_readers[module_id] = _module_elf_reader(modules_by_id[module_id], artifacts)
        reader, evidence = module_readers[module_id]
        if reader is None:
            row["module_elf_relation"] = evidence
        elif not re.fullmatch(r"[A-Za-z_]\w*", row["object"]) or \
                not re.fullmatch(r"[A-Za-z_]\w*", row["handler"]):
            row["module_elf_relation"] = {"state": "UNKNOWN", "reason": "NON_SYMBOL_EXPRESSION"}
        else:
            references = reader.object_handler_references(row["object"], row["handler"])
            if not references:
                row["module_elf_relation"] = {
                    "state": "UNKNOWN", "reason": "EXACT_OBJECT_HANDLER_RELOCATION_NOT_PROVEN"}
                continue
            row["module_elf_relation"] = {"state": "OBJECT_REFERENCES_HANDLER", "binary": evidence,
                                          "relocations": references}
            if btf_layouts is None:
                row["field_layout"] = btf_evidence
                continue
            field_offset = btf_layouts.member_offset(
                row["struct"], row["operation"], references[0]["object_size"])
            matched = [ref for ref in references if field_offset is not None
                       and ref["object_size"] == references[0]["object_size"]
                       and ref["object_offset"] == field_offset]
            if matched:
                row["field_layout"] = {"state": "BTF_FIELD_OFFSET_MATCH", "vmlinux": btf_evidence,
                                       "struct": row["struct"], "field": row["operation"],
                                       "offset": matched[0]["object_offset"],
                                       "object_size": matched[0]["object_size"]}
                if row["binding_state"] == "CLANG_CONFIRMED":
                    row["final_symbol_linkage"] = "FIELD_RELOCATION_CONFIRMED"
            else:
                row["field_layout"] = {"state": "UNKNOWN", "reason": "BTF_FIELD_OFFSET_NOT_PROVEN"}
    if attestation is not None:
        wanted = {row["handler"] for row in interface_links
                  if row["membership_state"] == "BUILTIN_COMPILE_CONTEXT"
                  and re.fullmatch(r"[A-Za-z_]\w*", row["handler"])}
        symbols, map_evidence = _system_map(build, inventory, wanted)
        for row in interface_links:
            if row["membership_state"] != "BUILTIN_COMPILE_CONTEXT":
                continue
            matches = symbols.get(row["handler"], ())
            if row["binding_state"] not in {"SOURCE_CANDIDATE", "CLANG_CONFIRMED"} or len(matches) != 1:
                row["builtin_handler_symbol"] = {"state": "UNKNOWN",
                    "reason": "SOURCE_BINDING_NOT_EVIDENCED" if row["binding_state"] not in
                              {"SOURCE_CANDIDATE", "CLANG_CONFIRMED"}
                              else "BUILTIN_HANDLER_SYMBOL_NOT_UNIQUE"}
            else:
                row["builtin_handler_symbol"] = {"state": "SYSTEM_MAP_SYMBOL_FOUND",
                    "symbol": matches[0], "system_map": map_evidence,
                    "build_attestation": attestation}
                row["build_status"] = "BUILTIN_LINKED"
    states = Counter(row["state"] for row in translation_units)
    elf_states = Counter(row["module_elf_relation"]["state"] for row in interface_links)
    layout_states = Counter(row.get("field_layout", {}).get("state") for row in interface_links)
    return {"schema": SCHEMA, "kind": "linkage", "source_root": str(root),
            "source_digest": metadata["source_digest"], "config_sha256": build["config"]["sha256"],
            "inputs": {"build": {"path": str(build_path), "sha256": digest(build_path)},
                       "inventory": {"path": str(inventory_path), "sha256": digest(inventory_path)},
                       "analysis": {"path": str(analysis_path), "sha256": digest(analysis_path)},
                       **({"build_evidence": attestation} if attestation is not None else {})},
            "translation_units": translation_units, "interface_links": interface_links,
            "summary": {"translation_units": len(translation_units),
                        "module_translation_units": sum(row["module_compilation"] for row in translation_units),
                        "module_membership_confirmed": states["MODULE_MEMBER_COMPILE_CONTEXT"],
                        "module_membership_unknown": sum(row["module_compilation"] and row["state"] == "UNKNOWN"
                                                         for row in translation_units),
                        "interface_source_links": len(interface_links),
                        "module_interface_source_links": sum(row["module_id"] is not None for row in interface_links),
                        "module_elf_modules_checked": sum(reader is not None for reader, _ in module_readers.values()),
                        "module_elf_object_handler_references": elf_states["OBJECT_REFERENCES_HANDLER"],
                        "module_elf_field_offset_matches": layout_states["BTF_FIELD_OFFSET_MATCH"],
                        "module_final_field_linkage_confirmed": sum(
                            row["final_symbol_linkage"] == "FIELD_RELOCATION_CONFIRMED"
                            for row in interface_links),
                        "builtin_handler_symbols_in_attested_build": sum(
                            row.get("build_status") == "BUILTIN_LINKED" for row in interface_links)},
            "limitations": ["Kbuild and compile commands prove source membership in a module build context, not a final symbol in the ELF.",
                            "BTF member offsets corroborate a module object-to-handler relocation only for an exact-size struct; compiler-confirmed source binding is additionally required for final field linkage.",
                            "An interface's source file matching a TU does not prove its guard was active or the handler was linked.",
                            "Headers and other source files without a unique compile command remain unlinked.",
                            "A unique System.map symbol in an attested build proves built-in handler symbol inclusion, not its source object's field-level relocation.",
                            "Module deployment, loading and runtime invocation remain unknown."]}
