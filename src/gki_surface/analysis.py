"""Evidence graph and conservative configuration/registration classification."""
from __future__ import annotations

import re
from collections import Counter, defaultdict, deque
from pathlib import Path

from .config import Config, conjunction
from .kbuild import Kbuild
from .model import SCHEMA, digest, identity
from .rules import REGISTRATIONS, TYPES
from .source import references


SELECTOR_FIELDS = {"name", "procname", "disk_name", "ci_namebuf", "family", "type", "protocol", "minor", "devt", "mode", "portid", "groups"}


def selectors(obj):
    return [{"field": f["field"], "value": f["value"], "guard": f["guard"], "line": f["line"]}
            for f in obj["fields"] if f["field"].split(".")[-1] in SELECTOR_FIELDS]


class Analyzer:
    def __init__(self, index: dict, build: dict, ast: dict | None = None):
        source_root = Path(index["source_root"]).resolve()
        if source_root != Path(build["source_root"]).resolve():
            raise ValueError("Source roots do not match")
        if ast is not None:
            if ast.get("config_sha256") != build["config"]["sha256"]:
                raise ValueError("AST and build config hashes do not match")
            if not isinstance(ast.get("source_root"), str) or Path(ast["source_root"]).resolve() != source_root:
                raise ValueError("AST and build source roots do not match")
        self.index, self.build, self.ast = index, build, ast or {}
        self.config = Config(build["config"]["values"], build["config"]["kind"] == "final",
                             {"__KERNEL__": 1, "__aarch64__": 1, "__LP64__": 1, "__BITS_PER_LONG": 64})
        self.kbuild = Kbuild(Path(index["source_root"]))
        self.objects = {o["id"]: o for o in index["objects"]}
        self.functions = {f["id"]: f for f in index["functions"]}
        self.object_names, self.function_names = defaultdict(list), defaultdict(list)
        for obj in self.objects.values():
            self.object_names[obj["base_name"]].append(obj)
        for fn in self.functions.values():
            self.function_names[fn["name"]].append(fn)
        self.commands = defaultdict(list)
        commands_by_id = defaultdict(list)
        self.file_hashes = {f["path"]: f.get("sha256") for f in index["files"]}
        for command in build["commands"]:
            self.commands[command["file"]].append(command)
            commands_by_id[command["id"]].append(command)
        self.file_states = {}
        self.current_hashes = {}
        self.include_edges = defaultdict(list)
        self.include_cache = {}
        for include in index.get("includes", []):
            if self.config.evaluate(include["guard"]) is True:
                self.include_edges[include["path"]].append(include["target"])
        self.graph, self.callers = defaultdict(list), defaultdict(list)
        self.assignments_by_owner = defaultdict(list)
        for assignment in index["assignments"]:
            self.assignments_by_owner[assignment["owner"]].append(assignment)
        self.reach = defaultdict(list)
        self.truncated = False
        self.ast_bindings = defaultdict(list)
        self.ast_stubs = defaultdict(list)
        self.dispatch_cache = {}
        self.valid_commands = {}
        entries_by_id = {}
        for entry in self.ast.get("entries", []):
            if not isinstance(entry, dict) or not isinstance(entry.get("id"), str) or \
                    type(entry.get("module")) is not bool or not any(
                all(entry.get(field) == command.get(field)
                    for field in ("id", "file", "source_sha256", "module"))
                for command in commands_by_id.get(entry.get("id"), [])
            ):
                raise ValueError("AST command metadata does not match the build")
            previous = entries_by_id.get(entry["id"])
            if previous is not None and previous != entry:
                raise ValueError("AST contains conflicting entries for one command")
            entries_by_id[entry["id"]] = entry
            if entry.get("status") == "OK" and isinstance(entry.get("source_sha256"), str) and \
                    self.file_hashes.get(entry["file"]) == entry["source_sha256"]:
                self.valid_commands[entry["id"]] = entry
        for fact in self.ast.get("facts", []):
            if self.valid_ast(fact):
                self.ast_bindings[(fact["path"], fact["name"], fact["struct"])].append(fact)
        for fn in self.ast.get("functions", []):
            if self.valid_ast(fn):
                self.ast_stubs[(fn["path"], fn["name"])].append(fn)

    def valid_ast(self, fact):
        entry = self.valid_commands.get(fact.get("command_id"))
        path, source_hash = fact.get("path"), fact.get("source_sha256")
        if not entry or fact.get("translation_unit") != entry["file"] or \
                not isinstance(path, str) or not isinstance(source_hash, str) or \
                source_hash != self.file_hashes.get(path):
            return False
        return (self.current_hash(entry["file"]) == entry["source_sha256"]
                and self.current_hash(path) == source_hash)

    def current_hash(self, path: str) -> str | None:
        if path not in self.current_hashes:
            target = Path(self.index["source_root"]) / path
            self.current_hashes[path] = digest(target) if target.is_file() else None
        return self.current_hashes[path]

    def resolve(self, name: str, path: str, collection: dict, owner=None) -> list[dict]:
        matches = collection.get(name, [])
        local = [m for m in matches if m["path"] == path and (m.get("owner") in (None, owner))]
        if local:
            return local
        if path not in self.include_cache:
            included, todo = set(), list(self.include_edges[path])
            while todo:
                header = todo.pop()
                if header not in included:
                    included.add(header)
                    todo.extend(self.include_edges[header])
            self.include_cache[path] = included
        headers = [m for m in matches if m["path"] in self.include_cache[path]]
        if headers:
            return headers
        external = [m for m in matches if not m.get("static") and not m.get("owner")]
        # Distinct array entries are one logical object. Multiple definitions are not.
        groups = {(m["path"], m.get("base_name", m["name"])) for m in external}
        return external if len(groups) == 1 else []

    def file_state(self, path: str) -> dict:
        if path in self.file_states:
            return self.file_states[path]
        if self.current_hash(path) != self.file_hashes.get(path):
            result = {"state": "UNKNOWN", "module": None, "reason": "INDEX_SOURCE_MISMATCH",
                      "selection": {"state": "UNKNOWN", "guard": "SOURCE_CHANGED_SINCE_INDEX", "evidence": []}}
            self.file_states[path] = result
            return result
        commands = self.commands.get(path, [])
        stale = [c for c in commands if c.get("source_sha256") != self.file_hashes.get(path)]
        selection = self.kbuild.explain(path, self.config)
        if commands and not stale:
            modes = {c["module"] for c in commands}
            result = {"state": "COMPILED", "module": next(iter(modes)) if len(modes) == 1 else None,
                      "evidence": [{"command_id": c["id"], "output": c.get("output")} for c in commands],
                      "selection": selection}
        elif stale:
            result = {"state": "UNKNOWN", "module": None, "reason": "SOURCE_BUILD_MISMATCH", "selection": selection}
        else:
            result = {"state": selection["state"], "module": selection["module"], "selection": selection,
                      "reason": "NOT_IN_COMPILATION_DATABASE"}
        self.file_states[path] = result
        return result

    def evaluate(self, guard: str, path: str) -> bool | None:
        return self.config.evaluate(guard, self.file_state(path)["module"])

    def connect_objects(self):
        for obj in self.objects.values():
            for field in obj["fields"]:
                if field["field"] in TYPES.get(obj["struct"], ("", set()))[1]:
                    continue
                for ref in references(field["value"]):
                    for target in self.resolve(ref, obj["path"], self.object_names, obj.get("owner")):
                        if target["id"] != obj["id"]:
                            self.graph[obj["id"]].append((target["id"], field["guard"], field["field"]))
            if not obj["fields"]:
                for ref in obj["references"]:
                    for target in self.resolve(ref, obj["path"], self.object_names, obj.get("owner")):
                        if target["id"] != obj["id"]:
                            self.graph[obj["id"]].append((target["id"], obj["guard"], "pointer_array"))
            # A create/open callback can attach a second operations table.
            for field in obj["fields"]:
                if field["field"] not in {"open", "create", "probe", "init"}:
                    continue
                for fn in self.resolve(field["value"], obj["path"], self.function_names):
                    for assignment in self.assignments_by_owner[fn["id"]]:
                        if not re.search(r"(?:->|\.)(?:f_op|fops|ops)$", assignment["left"]):
                            continue
                        for ref in references(assignment["right"]):
                            for target in self.resolve(ref, assignment["path"], self.object_names, fn["id"]):
                                self.graph[obj["id"]].append((target["id"], conjunction(field["guard"], assignment["guard"]), "callback_assignment"))

    def roots_and_calls(self):
        adjacency = defaultdict(list)
        for call in self.index["calls"]:
            if call["owner"]:
                for target in self.resolve(call["callee"], call["path"], self.function_names):
                    adjacency[call["owner"]].append((target["id"], call))
                    self.callers[target["id"]].append(call)
                rule = REGISTRATIONS.get(call["callee"])
                if rule:
                    for position in rule[1]:
                        if position >= len(call["args"]):
                            continue
                        for ref in references(call["args"][position]):
                            for obj in self.resolve(ref, call["path"], self.object_names, call["owner"]):
                                for field in obj["fields"]:
                                    if field["field"] not in {"probe", "create", "init"}:
                                        continue
                                    for target in self.resolve(field["value"], obj["path"], self.function_names):
                                        edge = {**call, "guard": conjunction(call["guard"], obj["guard"], field["guard"]),
                                                "conditions": rule[2] + ["REGISTERED_CALLBACK_INVOCATION"]}
                                        adjacency[call["owner"]].append((target["id"], edge))
        queue = deque()
        for root in self.index["roots"]:
            if root["kind"] in {"init", "syscall"}:
                for fn in self.resolve(root["function"], root["path"], self.function_names):
                    queue.append((fn["id"], {"guard": conjunction(root["guard"], fn["guard"]),
                        "steps": [{"function": fn["name"], "path": root["path"], "line": root["line"], "kind": "INIT_ROOT"}],
                        "conditions": ["SYSCALL_TABLE_LINK_UNVERIFIED"] if root["kind"] == "syscall" else ["INIT_SUCCESS"], "visited": [fn["id"]]}))
            else:
                for obj in self.resolve(root["object"], root["path"], self.object_names):
                    for field in obj["fields"]:
                        if field["field"] == "probe":
                            for fn in self.resolve(field["value"], obj["path"], self.function_names):
                                queue.append((fn["id"], {"guard": conjunction(root["guard"], obj["guard"], field["guard"]),
                                    "steps": [{"function": fn["name"], "path": root["path"], "line": root["line"], "kind": "DRIVER_PROBE_ROOT"}],
                                    "conditions": ["DEVICE_MATCH", "PROBE_SUCCESS"], "visited": [fn["id"]]}))
        while queue:
            current, route = queue.popleft()
            if len(self.reach[current]) >= 8:
                self.truncated = True
                continue
            self.reach[current].append(route)
            for target, call in adjacency[current]:
                if target in route["visited"]:
                    continue
                if len(route["visited"]) >= 24:
                    self.truncated = True
                    continue
                queue.append((target, {"guard": conjunction(route["guard"], call["guard"], self.functions[target]["guard"]),
                    "steps": route["steps"] + [{"function": self.functions[target]["name"], "path": call["path"], "line": call["line"], "kind": "CALL"}],
                    "conditions": sorted(set(route["conditions"] + call.get("conditions", []))), "visited": route["visited"] + [target]}))

    def argument_objects(self, expression: str, call: dict, depth=0, context=None) -> list[tuple[str, str]]:
        if depth > 6:
            self.truncated = True
            return []
        found = []
        for name in references(expression):
            found.extend((o["id"], o["guard"]) for o in self.resolve(name, call["path"], self.object_names, call.get("owner")))
            if re.search(r"\b" + re.escape(name) + r"\s*\(", expression):
                for returned_by in self.resolve(name, call["path"], self.function_names):
                    for returned in returned_by.get("returns", []):
                        synthetic = {"path": returned_by["path"], "owner": returned_by["id"], "line": 10**9, "offset": 10**12}
                        found.extend((obj, conjunction(guard, returned["guard"])) for obj, guard in self.argument_objects(returned["value"], synthetic, depth + 1, context))
            fn = self.functions.get(call.get("owner"))
            if fn and name in fn["params"]:
                position = fn["params"].index(name)
                callers = self.callers[fn["id"]]
                visited = (context or {}).get("visited", [])
                if fn["id"] in visited:
                    frame = visited.index(fn["id"])
                    callers = [c for c in callers if frame > 0 and c["owner"] == visited[frame - 1]
                               and c["line"] == context["steps"][frame]["line"]]
                for caller in callers:
                    if position < len(caller["args"]):
                        found.extend((obj, conjunction(guard, caller["guard"])) for obj, guard in self.argument_objects(caller["args"][position], caller, depth + 1, context))
            # Local field assignment and simple aliases (disk->fops = ops).
            assignments = [a for a in self.assignments_by_owner.get(call.get("owner"), [])
                if a.get("offset", a["line"]) < call.get("offset", call["line"])
                and re.match(r"^" + re.escape(name) + r"(?:\s*(?:->|\.)|$)", a["left"])]
            # Last unconditional store shadows earlier stores to the same textual
            # location. Conditional/alias-dependent stores remain candidates.
            shadowed = set()
            for assignment in reversed(assignments):
                location = re.sub(r"\s+", "", assignment["left"])
                if location in shadowed:
                    continue
                if assignment["guard"] == "1":
                    shadowed.add(location)
                for ref in references(assignment["right"]):
                    found.extend((o["id"], conjunction(o["guard"], assignment["guard"]))
                                 for o in self.resolve(ref, call["path"], self.object_names, call.get("owner")))
            # Match the cdev whose operations were set earlier in this function.
            for earlier in self.calls_by_owner.get(call.get("owner"), []):
                if earlier["callee"] == "cdev_init" and earlier.get("offset", earlier["line"]) < call.get("offset", call["line"]) and len(earlier["args"]) >= 2 and name in references(earlier["args"][0]):
                    found.extend(self.argument_objects(earlier["args"][1], earlier, depth + 1, context))
        return list(dict.fromkeys(found))

    def registration_paths(self):
        registrations = defaultdict(list)
        self.assignments_by_owner, self.calls_by_owner = defaultdict(list), defaultdict(list)
        for assignment in self.index["assignments"]:
            self.assignments_by_owner[assignment["owner"]].append(assignment)
        for call in self.index["calls"]:
            self.calls_by_owner[call["owner"]].append(call)
        for call in self.index["calls"]:
            rule = REGISTRATIONS.get(call["callee"])
            if not rule or call["callee"] == "cdev_init":
                continue
            family, positions, original_conditions = rule
            conditions = list(original_conditions)
            if self.file_state(call["path"])["module"] is True:
                conditions.append("MODULE_LOAD")
            origins = []
            routes = self.reach.get(call.get("owner"), []) or [{"guard": "1", "steps": [], "conditions": ["CALLER_PATH_UNRESOLVED"]}]
            for route in routes:
                if call.get("modeled_object_id"):
                    origins.append((call["modeled_object_id"], call["guard"], route))
                for position in positions:
                    if position < len(call["args"]):
                        origins.extend((obj, guard, route) for obj, guard in self.argument_objects(call["args"][position], call, context=route))
            stub_functions = self.resolve(call["callee"], call["path"], self.function_names)
            active_stubs = [f for f in stub_functions if self.evaluate(f["guard"], call["path"]) is True]
            api_stub = bool(active_stubs) and all(f["trivial_stub"] for f in active_stubs)
            semantic_stubs = [f for (path, name), values in self.ast_stubs.items() if name == call["callee"]
                              for f in values if f["translation_unit"] == call["path"]]
            if semantic_stubs:
                api_stub = all(f["trivial_stub"] for f in semantic_stubs)
            for obj_id, source_guard, matched_route in origins:
                queue = deque([(obj_id, source_guard, [])])
                visited = set()
                while queue:
                    current, guard, links = queue.popleft()
                    if (current, guard) in visited:
                        continue
                    visited.add((current, guard))
                    for route in [matched_route]:
                        full_guard = conjunction(call["guard"], guard, route["guard"])
                        evaluation = self.evaluate(full_guard, call["path"])
                        call_build = self.file_state(call["path"])["state"]
                        state = "SOURCE_SNAPSHOT_MISMATCH" if self.file_state(call["path"]).get("reason") == "INDEX_SOURCE_MISMATCH" else "BLOCKED_BY_CONFIG" if evaluation is False or call_build == "EXCLUDED" else "STUB_REGISTRATION" if api_stub else "CONDITIONAL" if evaluation is None or route["conditions"] or conditions else "PATH_FOUND"
                        registrations[current].append({"api": call["callee"], "path": call["path"], "line": call["line"],
                            "family": family, "guard": full_guard, "state": state, "links": links,
                            "arguments": call["args"],
                            "origin_object": {"id": obj_id, "name": self.objects[obj_id]["name"],
                                              "struct": self.objects[obj_id]["struct"], "selectors": selectors(self.objects[obj_id])},
                            "call_path": route["steps"], "runtime_conditions": sorted(set(conditions + route["conditions"])),
                            "build_state": call_build, "root_resolved": bool(route["steps"])})
                    if len(links) >= 12:
                        self.truncated = True
                        continue
                    for target, edge_guard, field in self.graph[current]:
                        if any(link["object"] == target for link in links):
                            continue
                        queue.append((target, conjunction(guard, edge_guard), links + [{"object": current, "field": field}]))
        return registrations

    def delegation(self, functions):
        delegates = []
        for fn in functions:
            if fn["id"] in self.dispatch_cache:
                delegates.extend(self.dispatch_cache[fn["id"]])
                continue
            collected, seen, queue = [], set(), deque([(fn, [])])
            while queue and len(seen) < 128:
                current, steps = queue.popleft()
                if current["id"] in seen:
                    continue
                seen.add(current["id"])
                semantic = self.ast_stubs.get((current["path"], current["name"]), [])
                for fact in semantic:
                    for call in fact.get("calls", []):
                        if call["kind"] == "TYPED_INDIRECT":
                            collected.append({"state": "TYPE_CONFIRMED_OBJECT_UNRESOLVED", "struct": call["struct"],
                                "field": call["field"], "dispatch_group": call["struct"] + "." + call["field"],
                                "path": current["path"], "line": call["line"], "via": steps,
                                "command_id": fact["command_id"], "object_expression": call.get("object_expression")})
                        elif call["kind"] == "DIRECT" and len(steps) < 6:
                            for target in self.resolve(call["function"], current["path"], self.function_names):
                                queue.append((target, steps + [{"function": call["function"], "path": current["path"], "line": call["line"]}]))
                if not semantic:
                    for call in self.calls_by_owner.get(current["id"], []):
                        if "->" in call["callee"] or "." in call["callee"]:
                            collected.append({"expression": call["callee"], "path": call["path"], "line": call["line"],
                                              "state": "INDIRECT_TARGET_UNRESOLVED", "via": steps})
            if queue:
                collected.append({"state": "DISPATCH_SEARCH_TRUNCATED"})
                self.truncated = True
            self.dispatch_cache[fn["id"]] = collected
            delegates.extend(collected)
        return delegates

    def run(self, progress=None) -> dict:
        if progress:
            progress("Connecting operation and container objects")
        self.connect_objects()
        if progress:
            progress("Tracing init, syscall, and probe paths")
        self.roots_and_calls()
        if progress:
            progress("Tracing registration and creation calls")
        registrations = self.registration_paths()
        interfaces = []
        if progress:
            progress("Classifying candidate callbacks")
        for obj in self.objects.values():
            if obj["struct"] not in TYPES:
                continue
            family, operations = TYPES[obj["struct"]]
            fields = [f for f in obj["fields"] if f["field"] in operations]
            if not fields:
                fields = [{"field": "<unresolved>", "value": "<unresolved>", "line": obj["line"], "guard": obj["guard"]}]
            for field in fields:
                combined = conjunction(obj["guard"], field["guard"])
                enabled = self.evaluate(combined, obj["path"])
                build_state = self.file_state(obj["path"])
                handler = field["value"].strip().lstrip("&")
                binding = "EXCLUDED_BY_CONFIG" if enabled is False else "NULL" if handler in {"NULL", "0"} else "SOURCE_CANDIDATE"
                if build_state.get("reason") == "INDEX_SOURCE_MISMATCH":
                    binding = "SOURCE_SNAPSHOT_MISMATCH"
                ast_facts = self.ast_bindings.get((obj["path"], obj["name"], obj["struct"]), [])
                typed_values = {f["bindings"].get(field["field"]) for f in ast_facts}
                if binding != "SOURCE_SNAPSHOT_MISMATCH" and enabled is not False and ast_facts and len(typed_values) == 1:
                    typed = next(iter(typed_values))
                    if typed is not None:
                        binding = "CLANG_NULL" if typed == "0" else "CLANG_CONFIRMED"
                        handler = typed
                functions = self.resolve(handler, obj["path"], self.function_names)
                active_functions = [fn for fn in functions if self.evaluate(fn["guard"], obj["path"]) is True]
                stub = "UNKNOWN"
                if active_functions:
                    stub = "SOURCE_TRIVIAL_STUB" if all(fn["trivial_stub"] for fn in active_functions) else "NOT_TRIVIAL_STUB"
                    semantic = [f for fn in active_functions for f in self.ast_stubs.get((fn["path"], fn["name"]), [])]
                    if semantic:
                        stub = "CLANG_TRIVIAL_STUB" if all(f["trivial_stub"] for f in semantic) else "NOT_TRIVIAL_STUB"
                paths = registrations.get(obj["id"], [])
                if binding == "SOURCE_SNAPSHOT_MISMATCH":
                    registration = "UNKNOWN"
                elif enabled is False or build_state["state"] == "EXCLUDED" or binding in {"NULL", "CLANG_NULL"}:
                    registration = "INTERFACE_EXCLUDED"
                elif not paths or all(p["state"] == "SOURCE_SNAPSHOT_MISMATCH" for p in paths):
                    registration = "UNKNOWN"
                elif any(p["state"] in {"PATH_FOUND", "CONDITIONAL"} for p in paths):
                    registration = "CONDITIONAL" if any(p["root_resolved"] and p["state"] == "CONDITIONAL" for p in paths) else "PATH_FOUND" if any(p["root_resolved"] and p["state"] == "PATH_FOUND" for p in paths) else "UNKNOWN"
                else:
                    registration = "KNOWN_PATHS_BLOCKED"
                reasons = []
                if enabled is None:
                    reasons.append("GUARD_UNRESOLVED")
                if binding == "SOURCE_SNAPSHOT_MISMATCH":
                    reasons.append("SOURCE_CHANGED_SINCE_INDEX")
                if not paths:
                    reasons.append("REGISTRATION_PATH_NOT_FOUND_NOT_PROOF_OF_ABSENCE")
                if paths and all(p["state"] == "SOURCE_SNAPSHOT_MISMATCH" for p in paths):
                    reasons.append("PATH_SOURCE_CHANGED_SINCE_INDEX")
                if not functions and handler not in {"0", "NULL"}:
                    reasons.append("HANDLER_TARGET_UNRESOLVED")
                delegates = self.delegation(functions)
                interfaces.append({"id": identity(obj["id"], field["field"], field["line"]), "family": family,
                    "object": obj["name"], "object_id": obj["id"], "struct": obj["struct"], "operation": field["field"],
                    "handler": handler, "abi": "compat" if "compat" in field["field"] else "native_or_shared",
                    "source": {"path": obj["path"], "line": field["line"], "origin": obj["origin"],
                               "sha256": self.current_hash(obj["path"])},
                    "selectors": selectors(obj),
                    "guard": combined, "configs": sorted(set(re.findall(r"CONFIG_\w+", combined + " " + build_state.get("selection", {}).get("guard", "")))),
                    "build": build_state, "binding_state": binding, "registration_state": registration,
                    "stub_state": stub, "registration_paths": paths, "delegation": delegates,
                    "runtime_conditions": sorted({c for p in paths for c in p["runtime_conditions"]}), "reasons": reasons})
        interfaces.sort(key=lambda x: (x["source"]["path"], x["source"]["line"], x["operation"]))
        dispatch_groups = defaultdict(list)
        for item in interfaces:
            if item["binding_state"] not in {"EXCLUDED_BY_CONFIG", "NULL", "CLANG_NULL"} and item["build"]["state"] != "EXCLUDED":
                dispatch_groups[item["struct"] + "." + item["operation"]].append(item["id"])
        return {"schema": SCHEMA, "kind": "analysis", "source_digest": self.index["source_digest"],
                "source_root": self.index["source_root"], "config_sha256": self.build["config"]["sha256"],
                "build_status": self.build["build_status"], "interfaces": interfaces,
                "dispatch_groups": dict(dispatch_groups),
                "provenance": {k: self.build.get("provenance", {}).get(k) for k in ("head", "tracked_status", "status")},
                "summary": {"interfaces": len(interfaces), "families": dict(Counter(i["family"] for i in interfaces)),
                            "binding_states": dict(Counter(i["binding_state"] for i in interfaces)),
                            "registration_states": dict(Counter(i["registration_state"] for i in interfaces)),
                            "build_states": dict(Counter(i["build"]["state"] for i in interfaces)),
                            "stub_states": dict(Counter(i["stub_state"] for i in interfaces)),
                            "delegation_states": dict(Counter(d["state"] for i in interfaces for d in i["delegation"])),
                            "dispatch_groups": len(dispatch_groups),
                            "ast_entries": len(self.ast.get("entries", [])),
                            "ast_ok": sum(e["status"] == "OK" for e in self.ast.get("entries", [])),
                            "file_statuses": dict(Counter(f["status"] for f in self.index["files"])),
                            "files": len(self.index["files"]), "parse_diagnostics": len(self.index["diagnostics"]),
                            "diagnostic_reasons": dict(Counter(d["reason"] for d in self.index["diagnostics"])),
                            "bounded_graph_truncated": self.truncated},
                "limitations": self.index["limitations"] + ["AST is used only for the explicitly analyzed translation units.",
                    "Registration is an under-approximate structural graph, not runtime success.",
                    "COMPILED does not prove final linkage; supplied artifacts are not a per-symbol link proof.",
                    "Known blocked paths are not proof that no alternative registration exists.",
                    "Typed dispatch groups are compatible target candidates, not runtime points-to proofs.",
                    "A nontrivial function returning an error is never classified as a trivial stub."]}
