"""Evidence graph and conservative configuration/registration classification."""
from __future__ import annotations

import re
from collections import Counter, OrderedDict, defaultdict, deque
from pathlib import Path

from .config import Config, conjunction
from .array_flow import index_match, member_selections
from .kbuild import Kbuild
from .model import SCHEMA, digest, identity
from .result_view import enrich_analysis
from .multi_root import component_for
from .public_surface import commands_for, endpoints_for, prepare_ioctl_index
from .rules import REGISTRATIONS, TYPES
from .source import references
from .index_store import OwnerFacts


SELECTOR_FIELDS = {"name", "procname", "disk_name", "ci_namebuf", "family", "type", "protocol", "minor", "devt", "mode", "portid", "groups"}


def selectors(obj):
    return [{"field": f["field"], "value": f["value"], "guard": f["guard"], "line": f["line"]}
            for f in obj["fields"] if f["field"].split(".")[-1] in SELECTOR_FIELDS]


class Analyzer:
    def __init__(self, index: dict, build: dict, ast: dict | Path | None = None, *, ast_cache_dir=None,
                 registration_call_budget=4096, registration_total_budget=100000):
        self.fact_store = None
        self._function_store = None
        if type(registration_call_budget) is not int or registration_call_budget < 1 or \
                type(registration_total_budget) is not int or registration_total_budget < 1:
            raise ValueError("Registration state budgets must be positive integers")
        self.registration_call_budget = registration_call_budget
        self.registration_total_budget = registration_total_budget
        self.registration_diagnostics = []
        self.registration_limited_objects = defaultdict(set)
        self.registration_global_limited = False
        self.registration_coverage = {}
        disk_ast = isinstance(ast, Path)
        if disk_ast:
            from .ast_store import JsonAstReader
            ast = JsonAstReader(ast)
        source_root = Path(index["source_root"]).resolve()
        if source_root != Path(build["source_root"]).resolve():
            raise ValueError("Source roots do not match")
        self.source_roots = index.get("source_roots")
        if self.source_roots:
            if self.source_roots != build.get("source_roots") or \
                    index.get("primary_component") != build.get("primary_component"):
                raise ValueError("Component source roots do not match")
            if set(self.source_roots) != set(build.get("component_configs", {})):
                raise ValueError("Component configs do not match source roots")
            if any(not Path(path).is_absolute() for path in self.source_roots.values()):
                raise ValueError("Component source roots must be absolute")
        if ast is not None:
            if self.source_roots and len(self.source_roots) > 1:
                raise ValueError("Combined AST evidence is not supported; analyze without --ast")
            if ast.get("config_sha256") != build["config"]["sha256"]:
                raise ValueError("AST and build config hashes do not match")
            if not isinstance(ast.get("source_root"), str) or Path(ast.get("source_root")).resolve() != source_root:
                raise ValueError("AST and build source roots do not match")
        self.fact_store = index.get("_fact_store")
        self.index, self.build, self.ast = index, build, ast or {}
        self.config = Config(build["config"]["values"], build["config"]["kind"] == "final",
                             {"__KERNEL__": 1, "__aarch64__": 1, "__LP64__": 1, "__BITS_PER_LONG": 64})
        self.kbuild = Kbuild(Path(index["source_root"]))
        self.configs = {name: Config(row["values"], row["kind"] == "final",
                            {"__KERNEL__": 1, "__aarch64__": 1, "__LP64__": 1, "__BITS_PER_LONG": 64})
                        for name, row in build.get("component_configs", {}).items()}
        self.kbuilds = {name: Kbuild(Path(root)) for name, root in (self.source_roots or {}).items()}
        if self.fact_store is None:
            self.index = {**index, "calls": self.propagate_local_constants(
                index["calls"], index["assignments"])}
        self.objects = {o["id"]: o for o in index["objects"]}
        self.functions = {f["id"]: f for f in index["functions"]}
        self.object_names, self.function_names = defaultdict(list), defaultdict(list)
        for obj in self.objects.values():
            self.object_names[obj["base_name"]].append(obj)
        for fn in self.functions.values():
            self.function_names[fn["name"]].append(fn)
        self.symbol_scopes = {}
        self.header_resolutions = OrderedDict()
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
            if self.config_for(include["path"]).evaluate(include["guard"]) is True:
                self.include_edges[include["path"]].append(include["target"])
        self.graph, self.callers = defaultdict(list), defaultdict(list)
        self.callers_complete = set()
        if self.fact_store is not None:
            self.assignments_by_owner = OwnerFacts(self.fact_store.assignments_for_owner)
            self.calls_by_owner = OwnerFacts(lambda owner: self.propagate_local_constants(
                self.fact_store.calls_for_owner(owner), self.assignments_by_owner.get(owner, ())))
            self.calls_by_callee_name = None
        else:
            self.assignments_by_owner, self.calls_by_owner = defaultdict(list), defaultdict(list)
            self.calls_by_callee_name = defaultdict(list)
            for assignment in index["assignments"]:
                self.assignments_by_owner[assignment["owner"]].append(assignment)
            for call in self.index["calls"]:
                self.calls_by_owner[call["owner"]].append(call)
                self.calls_by_callee_name[call["callee"]].append(call)
        self.reach = defaultdict(list)
        self.truncated = False
        self.ast_bindings = defaultdict(list)
        self.ast_bindings_by_tu_line = defaultdict(list)
        self.ast_stubs = defaultdict(list)
        self.registration_ast_stubs = defaultdict(list)
        if disk_ast:
            from .ast_store import FunctionStore
            self._function_store = FunctionStore(ast_cache_dir)
            self.ast_stubs = self._function_store
        self.dispatch_cache = {}
        self.ioctl_index = None
        self.ioctl_command_cache = {}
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
                self.ast_bindings_by_tu_line[(fact["translation_unit"], fact.get("line"),
                                              fact["name"], fact["struct"])].append(fact)
        for fn in self.ast.get("functions", []):
            if self.valid_ast(fn):
                if self._function_store is not None:
                    self._function_store.append(fn)
                else:
                    self.ast_stubs[(fn["path"], fn["name"])].append(fn)
                    if fn["name"] in REGISTRATIONS:
                        self.registration_ast_stubs[(fn["name"], fn["translation_unit"])].append(fn)
        if self._function_store is not None:
            self._function_store.finish()

    def close(self):
        if self._function_store is not None:
            self._function_store.close()
            self._function_store = None
        if getattr(self, "fact_store", None) is not None:
            self.fact_store.close()
            self.fact_store = None

    def __enter__(self):
        return self

    def __exit__(self, *unused):
        self.close()

    def __del__(self):
        self.close()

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
            target = self.source_path(path)
            self.current_hashes[path] = digest(target) if target.is_file() else None
        return self.current_hashes[path]

    def source_path(self, path: str) -> Path:
        if self.source_roots:
            name, relative = component_for(path, self.source_roots)
            return Path(self.source_roots[name]) / relative
        return Path(self.index["source_root"]) / path

    def config_for(self, path: str) -> Config:
        return self.configs[component_for(path, self.source_roots)[0]] if self.source_roots else self.config

    def contextual_guard(self, guard: str, path: str) -> str:
        if not self.source_roots:
            return guard
        value = self.config_for(path).evaluate(guard)
        return ("1" if value else "0") if value is not None else \
            "COMPONENT_GUARD_UNRESOLVED_" + identity(path, guard)

    def propagate_local_constants(self, calls: list[dict], assignments: list[dict]) -> list[dict]:
        """Resolve only simple local booleans with a known ordered assignment history."""
        by_owner = defaultdict(list)
        for row in assignments:
            if row.get("owner") and re.fullmatch(r"[A-Za-z_]\w*", row.get("left", "")):
                by_owner[(row["path"], row["owner"], row["left"])].append(row)
        result = []
        for call in calls:
            guard = call.get("guard", "1")
            if call.get("owner") and guard != "1":
                for name in set(re.findall(r"\b[A-Za-z_]\w*\b", guard)):
                    history = by_owner.get((call["path"], call["owner"], name), ())
                    initializers = [a for a in history if a.get("origin") == "declaration_initializer"]
                    if len(initializers) != 1 or initializers[0]["offset"] >= call.get("offset", 0):
                        continue
                    state = None
                    for assignment in sorted(history, key=lambda a: a["offset"]):
                        if assignment["offset"] >= call["offset"]:
                            break
                        enabled = self.config_for(call["path"]).evaluate(assignment["guard"])
                        if enabled is False:
                            continue
                        value = self.config_for(call["path"]).evaluate(assignment["right"])
                        state = value if enabled is True else None
                    if state is not None:
                        guard = re.sub(r"\b" + re.escape(name) + r"\b", "1" if state else "0", guard)
            result.append({**call, "guard": guard} if guard != call.get("guard") else call)
        return result

    def registration_calls(self) -> list[dict]:
        if hasattr(self, "_registration_calls"):
            return self._registration_calls
        if self.fact_store is not None:
            raw = self.fact_store.registration_calls(REGISTRATIONS)
            result = []
            for call in raw:
                result.extend(self.propagate_local_constants(
                    [call], self.assignments_by_owner.get(call.get("owner"), ())))
        else:
            result = [call for call in self.index["calls"] if call["callee"] in REGISTRATIONS]
        self._registration_calls = result
        return result

    def callers_for(self, function: dict) -> list[dict]:
        if function["id"] in self.callers_complete:
            return self.callers[function["id"]]
        candidates = (self.fact_store.calls_to(function["name"])
                      if self.fact_store is not None else
                      self.calls_by_callee_name.get(function["name"], ()))
        seen = {(row.get("path"), row.get("line"), row.get("offset"), row.get("owner"))
                for row in self.callers[function["id"]]}
        for raw in candidates:
            rows = (self.propagate_local_constants(
                [raw], self.assignments_by_owner.get(raw.get("owner"), ()))
                if self.fact_store is not None else [raw])
            for call in rows:
                if any(target["id"] == function["id"] for target in
                       self.resolve(call["callee"], call["path"], self.function_names)):
                    key = (call.get("path"), call.get("line"), call.get("offset"), call.get("owner"))
                    if key not in seen:
                        self.callers[function["id"]].append(call)
                        seen.add(key)
        self.callers_complete.add(function["id"])
        return self.callers[function["id"]]

    def inode_assignments(self):
        return (self.fact_store.inode_assignments() if self.fact_store is not None
                else self.index["assignments"])

    def resolve(self, name: str, path: str, collection: dict, owner=None) -> list[dict]:
        matches = collection.get(name, [])
        if not matches:
            return []
        key = (id(collection), name)
        if key not in self.symbol_scopes:
            by_path = defaultdict(list)
            external = []
            for match in matches:
                by_path[match["path"]].append(match)
                if not match.get("static") and not match.get("owner"):
                    external.append(match)
            groups = {(m["path"], m.get("base_name", m["name"])) for m in external}
            self.symbol_scopes[key] = (by_path, external if len(groups) == 1 else [])
        by_path, external = self.symbol_scopes[key]
        local = [m for m in by_path.get(path, ()) if m.get("owner") in (None, owner)]
        if local:
            return local
        header_key = key + (path,)
        if header_key in self.header_resolutions:
            self.header_resolutions.move_to_end(header_key)
            return self.header_resolutions[header_key]
        if path not in self.include_cache:
            included, todo = set(), list(self.include_edges[path])
            while todo:
                header = todo.pop()
                if header not in included:
                    included.add(header)
                    todo.extend(self.include_edges[header])
            self.include_cache[path] = included
        # An inactive inline fallback in an included header must not shadow
        # the linked definition (for example CONFIG_PROC_FS=y proc_root_init).
        # Unknown guards remain candidates rather than being guessed away.
        headers = [m for m in matches if m["path"] in self.include_cache[path]
                   and self.config_for(m["path"]).evaluate(m.get("guard", "1")) is not False]
        # Distinct array entries are one logical object. Multiple definitions are not.
        result = headers or external
        self.header_resolutions[header_key] = result
        if len(self.header_resolutions) > 8192:
            self.header_resolutions.popitem(last=False)
        return result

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
        if self.source_roots:
            name, relative = component_for(path, self.source_roots)
            selection = self.kbuilds[name].explain(relative, self.configs[name])
            selection = {**selection, "evidence": [{**rule, "path": f"{name}/{rule['path']}"}
                                                 for rule in selection["evidence"]]}
        else:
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
        return self.config_for(path).evaluate(guard, self.file_state(path)["module"])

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
                        if "->" in assignment["right"] or "[" in assignment["right"]:
                            self.connect_array_assignment(obj, field, fn, assignment)
                            continue
                        for ref in references(assignment["right"]):
                            for target in self.resolve(ref, assignment["path"], self.object_names, fn["id"]):
                                self.graph[obj["id"]].append((target["id"], conjunction(field["guard"], assignment["guard"]), "callback_assignment"))

    def connect_array_assignment(self, origin, callback, fn, assignment):
        for selection in member_selections(assignment["right"], assignment, self.assignments_by_owner[fn["id"]]):
            for element in self.resolve(selection["array"], assignment["path"], self.object_names, fn["id"]):
                if "array_index" not in element:
                    continue
                match_guard = index_match(selection["index_expression"], element["array_index"])
                if match_guard is None:
                    continue
                for field in element["fields"]:
                    if field["field"] != selection["member"]:
                        continue
                    target_name = re.fullmatch(r"\s*&?\s*([A-Za-z_]\w*)\s*", field["value"])
                    if not target_name:
                        continue
                    for target in self.resolve(target_name[1], element["path"], self.object_names, element.get("owner")):
                        guard = conjunction(callback["guard"], fn["guard"], assignment["guard"],
                                            selection["guard"], element["guard"], field["guard"],
                                            target["guard"], match_guard)
                        evidence = {"array_selection": {
                            "array": selection["array"], "index_expression": selection["index_expression"],
                            "element": element["name"], "element_index": element["array_index"],
                            "member": selection["member"], "path": element["path"], "line": element["line"],
                            "selection_line": selection["selection_line"], "assignment_line": assignment["line"]},
                            "runtime_conditions": ["CALLBACK_ASSIGNMENT_EXECUTED"] +
                                (["ARRAY_INDEX_MATCH"] if match_guard != "1" else [])}
                        self.graph[origin["id"]].append((target["id"], guard, "callback_array_assignment", evidence))

    def roots_and_calls(self):
        registration_owners = {call["owner"] for call in self.registration_calls()
                               if call.get("owner")}
        edge_cache = {}

        def edges(owner):
            if owner in edge_cache:
                return edge_cache[owner]
            result = []
            for call in self.calls_by_owner.get(owner, ()):
                for target in self.resolve(call["callee"], call["path"], self.function_names):
                    result.append((target["id"], call))
                    key = (call.get("path"), call.get("line"), call.get("offset"), call.get("owner"))
                    if not any((row.get("path"), row.get("line"), row.get("offset"), row.get("owner")) == key
                               for row in self.callers[target["id"]]):
                        self.callers[target["id"]].append(call)
                rule = REGISTRATIONS.get(call["callee"])
                if rule:
                    for position in rule[1]:
                        if position >= len(call["args"]):
                            continue
                        for ref in references(call["args"][position]):
                            for obj in self.resolve(ref, call["path"], self.object_names, owner):
                                for field in obj["fields"]:
                                    if field["field"] not in {"probe", "create", "init"}:
                                        continue
                                    for target in self.resolve(field["value"], obj["path"], self.function_names):
                                        edge = {**call, "guard": conjunction(call["guard"],
                                                self.contextual_guard(obj["guard"], obj["path"]),
                                                self.contextual_guard(field["guard"], obj["path"])),
                                                "conditions": rule[2] + ["REGISTERED_CALLBACK_INVOCATION"]}
                                        result.append((target["id"], edge))
            edge_cache[owner] = result
            return result
        queue = deque()
        pending = defaultdict(int)

        def route_limit(function_id):
            # A registration wrapper may receive many distinct callback
            # objects. Preserve more caller routes there so later arguments
            # are not silently lost; keep the normal graph bound elsewhere.
            return 32 if function_id in registration_owners else 8

        def enqueue(current, route):
            if len(self.reach[current]) + pending[current] >= route_limit(current):
                self.truncated = True
                return
            pending[current] += 1
            queue.append((current, route))

        for root in self.index["roots"]:
            if root["kind"] in {"init", "syscall", "usb_function_instance", "bootstrap"}:
                for fn in self.resolve(root["function"], root["path"], self.function_names):
                    is_usb_instance = root["kind"] == "usb_function_instance"
                    is_bootstrap = root["kind"] == "bootstrap"
                    enqueue(fn["id"], {"guard": conjunction(self.contextual_guard(root["guard"], root["path"]),
                                                           self.contextual_guard(fn["guard"], fn["path"])),
                        "steps": [{"function": fn["name"], "path": root["path"], "line": root["line"],
                                   "kind": "USB_FUNCTION_INSTANCE_ROOT" if is_usb_instance else
                                           "BOOTSTRAP_ROOT" if is_bootstrap else "INIT_ROOT"}],
                        "conditions": (["USB_FUNCTION_REGISTRATION_SUCCESS", "USB_FUNCTION_INSTANCE_REQUESTED"]
                                       if is_usb_instance else ["SYSCALL_TABLE_LINK_UNVERIFIED"]
                                       if root["kind"] == "syscall" else ["BOOT_INIT_SEQUENCE"]
                                       if is_bootstrap else ["INIT_SUCCESS"]),
                        "visited": [fn["id"]]})
            else:
                for obj in self.resolve(root["object"], root["path"], self.object_names):
                    for field in obj["fields"]:
                        if field["field"] == "probe":
                            for fn in self.resolve(field["value"], obj["path"], self.function_names):
                                enqueue(fn["id"], {"guard": conjunction(self.contextual_guard(root["guard"], root["path"]),
                                                                   self.contextual_guard(obj["guard"], obj["path"]),
                                                                   self.contextual_guard(field["guard"], obj["path"])),
                                    "steps": [{"function": fn["name"], "path": root["path"], "line": root["line"], "kind": "DRIVER_PROBE_ROOT"}],
                                    "conditions": ["DEVICE_MATCH", "PROBE_SUCCESS"], "visited": [fn["id"]]})
        while queue:
            current, route = queue.popleft()
            pending[current] -= 1
            if len(self.reach[current]) >= route_limit(current):
                self.truncated = True
                continue
            self.reach[current].append(route)
            for target, call in edges(current):
                if target in route["visited"]:
                    continue
                if len(route["visited"]) >= 24:
                    self.truncated = True
                    continue
                enqueue(target, {"guard": conjunction(route["guard"],
                                                       self.contextual_guard(call["guard"], call["path"]),
                                                       self.contextual_guard(self.functions[target]["guard"],
                                                                             self.functions[target]["path"])),
                    "steps": route["steps"] + [{"function": self.functions[target]["name"], "path": call["path"], "line": call["line"], "kind": "CALL"}],
                    "conditions": sorted(set(route["conditions"] + call.get("conditions", []))), "visited": route["visited"] + [target]})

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
                callers = self.callers_for(fn)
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

    def block_member_fops_origins(self, expression: str, call: dict, route: dict) -> list[tuple[str, str, list[dict]]]:
        """Follow an exact disk member through calls, returns and output parameters.

        This handles a disk whose fops is set in a factory, then passed to
        add_disk() in another function. It only accepts simple, source-visible
        value transfers; unrelated fields and ambiguous local writes are not
        treated as the same disk.
        """
        member = re.compile(r"^([A-Za-z_]\w*)((?:(?:->|\.)[A-Za-z_]\w+)+)$")
        simple = re.compile(r"^&?([A-Za-z_]\w*)$")
        compact = lambda value: re.sub(r"\s+", "", value)
        if not member.fullmatch(compact(expression)):
            return []
        results = []
        visited = set()

        def before(item, site):
            return item.get("offset", item["line"]) < site.get("offset", site["line"])

        def visit(disk, site, depth, guard, flow):
            if depth > 6:
                self.truncated = True
                return
            disk = compact(disk)
            matched = member.fullmatch(disk)
            if not matched:
                return
            base, suffix = matched.groups()
            owner = site.get("owner")
            key = (owner, disk, site.get("offset", site["line"]))
            if key in visited:
                return
            visited.add(key)
            assignments = self.assignments_by_owner.get(owner, ())
            base_writes = [a for a in assignments if before(a, site) and compact(a["left"]) == base]
            field_writes = [a for a in assignments if before(a, site) and compact(a["left"]) in {
                disk + "->fops", disk + ".fops"}]
            for assignment in sorted(field_writes, key=lambda a: a.get("offset", a["line"]), reverse=True):
                # A new base value or an unconditional fops store replaces
                # earlier evidence at this exact textual location.
                if any(before(assignment, a) and a["guard"] == "1" for a in base_writes):
                    continue
                target_name = simple.fullmatch(compact(assignment["right"]))
                if target_name:
                    for target in self.resolve(target_name[1], assignment["path"], self.object_names, owner):
                        if target["struct"] != "block_device_operations":
                            continue
                        step = {"kind": "FOPS_ASSIGNMENT", "path": assignment["path"],
                                "line": assignment["line"], "expression": assignment["left"]}
                        results.append((target["id"], conjunction(guard, assignment["guard"], target["guard"]),
                                        list(reversed(flow + [step]))))
                if assignment["guard"] == "1":
                    break

            # An explicit local assignment takes precedence over older writes
            # to the same base variable.
            locals_before = base_writes
            if locals_before:
                latest = max(locals_before, key=lambda a: a.get("offset", a["line"]))
                rhs = compact(latest["right"])
                called = re.fullmatch(r"([A-Za-z_]\w*)\((.*)\)", rhs, re.S)
                if called and any(c["callee"] == called[1] and c["line"] == latest["line"]
                                  for c in self.calls_by_owner.get(owner, ())):
                    for fn in self.resolve(called[1], latest["path"], self.function_names, owner):
                        for returned in fn.get("returns", ()):
                            value = compact(returned["value"])
                            if not re.fullmatch(r"[A-Za-z_]\w*", value):
                                continue
                            synthetic = {"owner": fn["id"], "path": fn["path"],
                                         "line": 10**9, "offset": 10**12}
                            step = {"kind": "FUNCTION_RETURN", "path": latest["path"],
                                    "line": latest["line"], "function": fn["name"]}
                            visit(value + suffix, synthetic, depth + 1,
                                  conjunction(guard, latest["guard"], fn["guard"], returned["guard"]),
                                  flow + [step])
                elif re.fullmatch(r"[A-Za-z_]\w*", rhs):
                    step = {"kind": "LOCAL_ALIAS", "path": latest["path"], "line": latest["line"]}
                    visit(rhs + suffix, latest, depth + 1, conjunction(guard, latest["guard"]), flow + [step])
            else:
                # A call such as create(&md) may assign md through *result.
                setters = [(c, n) for c in self.calls_by_owner.get(owner, ()) if before(c, site)
                           for n, arg in enumerate(c["args"]) if compact(arg) == "&" + base]
                if len(setters) == 1:
                    setter, position = setters[0]
                    for fn in self.resolve(setter["callee"], setter["path"], self.function_names, owner):
                        if position >= len(fn["params"]):
                            continue
                        output = "*" + fn["params"][position]
                        for assignment in self.assignments_by_owner.get(fn["id"], ()):
                            value = compact(assignment["right"])
                            if compact(assignment["left"]) != output or not re.fullmatch(r"[A-Za-z_]\w*", value):
                                continue
                            step = {"kind": "OUTPUT_PARAMETER", "path": setter["path"],
                                    "line": setter["line"], "function": fn["name"]}
                            visit(value + suffix, assignment, depth + 1,
                                  conjunction(guard, setter["guard"], fn["guard"], assignment["guard"]),
                                  flow + [step])

            fn = self.functions.get(owner)
            if fn and base in fn["params"]:
                position = fn["params"].index(base)
                callers = self.callers[fn["id"]]
                visited_route = route.get("visited", ())
                if fn["id"] in visited_route:
                    frame = visited_route.index(fn["id"])
                    if frame > 0:
                        callers = [c for c in callers if c["owner"] == visited_route[frame - 1]
                                   and c["line"] == route["steps"][frame]["line"]]
                for caller in callers:
                    if position >= len(caller["args"]):
                        continue
                    argument = compact(caller["args"][position])
                    if not re.fullmatch(r"[A-Za-z_]\w*(?:(?:->|\.)[A-Za-z_]\w+)*", argument):
                        continue
                    step = {"kind": "CALL_ARGUMENT", "path": caller["path"],
                            "line": caller["line"], "function": fn["name"]}
                    visit(argument + suffix, caller, depth + 1, conjunction(guard, caller["guard"]),
                          flow + [step])

        visit(expression, call, 0, "1", [])
        return list({(obj, guard): (obj, guard, flow) for obj, guard, flow in results}.values())

    def registration_paths(self):
        registrations = defaultdict(list)
        # run() also emits an <unresolved> slot for modeled operation tables
        # with no recognized callback. Their registration evidence still matters.
        interface_objects = {o["id"] for o in self.objects.values() if o["struct"] in TYPES}
        # A container without any path to an emitted callback cannot contribute
        # a registration record. Compute that closure once, ignoring guards so
        # disabled and unknown paths are retained for the normal classification.
        parents = defaultdict(set)
        for source, edges in self.graph.items():
            for edge in edges:
                parents[edge[0]].add(source)
        relevant = set(interface_objects)
        todo = list(relevant)
        while todo:
            for parent in parents.get(todo.pop(), ()):
                if parent not in relevant:
                    relevant.add(parent)
                    todo.append(parent)
        del parents
        # Driver registration can make a probe reachable, but it does not
        # itself publish any callback table created later by that probe.
        calls = [call for call in self.registration_calls()
                 if call["callee"] != "cdev_init" and REGISTRATIONS[call["callee"]][0] != "driver"]
        total_used, processed = 0, 0
        for call in calls:
            if total_used >= self.registration_total_budget:
                self.registration_global_limited = True
                break
            rule = REGISTRATIONS[call["callee"]]
            call_used, limits = 0, set()

            def reserve():
                nonlocal call_used, total_used
                if total_used >= self.registration_total_budget:
                    limits.add("REGISTRATION_TOTAL_STATE_LIMIT")
                    self.registration_global_limited = True
                    return False
                if call_used >= self.registration_call_budget:
                    limits.add("REGISTRATION_CALL_STATE_LIMIT")
                    return False
                call_used += 1
                total_used += 1
                return True
            family, positions, original_conditions = rule
            conditions = list(original_conditions)
            if self.file_state(call["path"])["module"] is True:
                conditions.append("MODULE_LOAD")
            origins = []
            routes = self.reach.get(call.get("owner"), []) or [{"guard": "1", "steps": [], "conditions": ["CALLER_PATH_UNRESOLVED"]}]
            for route in routes:
                route_origins = []
                if call.get("modeled_object_id"):
                    route_origins.append((call["modeled_object_id"], call["guard"], route, []))
                for position in positions:
                    if position < len(call["args"]):
                        route_origins.extend((obj, guard, route, []) for obj, guard in
                                             self.argument_objects(call["args"][position], call, context=route))
                        if call["callee"] in {"add_disk", "device_add_disk"}:
                            known = {origin[0] for origin in route_origins}
                            for obj, guard, flow in self.block_member_fops_origins(call["args"][position], call, route):
                                if obj not in known:
                                    route_origins.append((obj, guard, route, flow))
                                    known.add(obj)
                origins.extend(route_origins)
            stub_functions = self.resolve(call["callee"], call["path"], self.function_names)
            active_stubs = [f for f in stub_functions if self.evaluate(f["guard"], call["path"]) is True]
            api_stub = bool(active_stubs) and all(f["trivial_stub"] for f in active_stubs)
            semantic_stubs = (self._function_store.for_registration(call["callee"], call["path"])
                              if self._function_store is not None else
                              self.registration_ast_stubs.get((call["callee"], call["path"]), []))
            if semantic_stubs:
                api_stub = all(f["trivial_stub"] for f in semantic_stubs)
            for obj_id, source_guard, matched_route, origin_flow in origins:
                if obj_id not in relevant:
                    continue
                if self.source_roots and component_for(self.objects[obj_id]["path"], self.source_roots)[0] != \
                        component_for(call["path"], self.source_roots)[0]:
                    source_guard = self.contextual_guard(source_guard, self.objects[obj_id]["path"])
                if not reserve():
                    break
                queue = deque([(obj_id, source_guard, [])])
                visited = {(obj_id, source_guard)}
                while queue:
                    current, guard, links = queue.popleft()
                    if current in interface_objects:
                        route = matched_route
                        edge_conditions = [condition for link in links for condition in link.get("runtime_conditions", [])]
                        if edge_conditions and call["callee"] in {"register_chrdev", "__register_chrdev"}:
                            edge_conditions += ["DEVICE_NODE_PRESENT", "DEVICE_OPEN_SUCCESS"]
                        runtime_conditions = sorted(set(conditions + route["conditions"] + edge_conditions))
                        if origin_flow:
                            runtime_conditions = sorted(set(runtime_conditions + ["FOPS_VALUE_SURVIVES_TO_REGISTRATION"]))
                        full_guard = conjunction(call["guard"], guard, route["guard"])
                        evaluation = self.evaluate(full_guard, call["path"])
                        call_build = self.file_state(call["path"])["state"]
                        state = "SOURCE_SNAPSHOT_MISMATCH" if self.file_state(call["path"]).get("reason") == "INDEX_SOURCE_MISMATCH" else "BLOCKED_BY_CONFIG" if evaluation is False or call_build == "EXCLUDED" else "STUB_REGISTRATION" if api_stub else "CONDITIONAL" if evaluation is None or runtime_conditions else "PATH_FOUND"
                        registrations[current].append({"api": call["callee"], "path": call["path"], "line": call["line"],
                            "family": family, "guard": full_guard, "state": state, "links": links,
                            "arguments": call["args"],
                            "origin_object": {"id": obj_id, "name": self.objects[obj_id]["name"],
                                              "struct": self.objects[obj_id]["struct"], "selectors": selectors(self.objects[obj_id])},
                            "call_path": route["steps"], "runtime_conditions": runtime_conditions,
                            "build_state": call_build, "root_resolved": bool(route["steps"]),
                            **({"owner_function": {"id": self.functions[call["owner"]]["id"],
                                                   "name": self.functions[call["owner"]]["name"]}}
                               if call.get("owner") in self.functions else {}),
                            **({"origin_flow": origin_flow} if origin_flow else {})})
                    if len(links) >= 12:
                        self.truncated = True
                        continue
                    for edge in self.graph[current]:
                        target, edge_guard, field = edge[:3]
                        if self.source_roots:
                            current_name = component_for(self.objects[current]["path"], self.source_roots)[0]
                            target_name = component_for(self.objects[target]["path"], self.source_roots)[0]
                            call_name = component_for(call["path"], self.source_roots)[0]
                            if current_name != target_name:
                                edge_guard = "CROSS_COMPONENT_OBJECT_EDGE_UNRESOLVED_" + identity(current, target, edge_guard)
                            elif current_name != call_name:
                                edge_guard = self.contextual_guard(edge_guard, self.objects[current]["path"])
                        metadata = edge[3] if len(edge) > 3 else {}
                        if target not in relevant or any(link["object"] == target for link in links):
                            continue
                        target_guard = conjunction(guard, edge_guard)
                        if (target, target_guard) in visited:
                            continue
                        if not reserve():
                            break
                        visited.add((target, target_guard))
                        queue.append((target, target_guard, links + [{"object": current, "field": field, **metadata}]))
            processed += 1
            if limits:
                diagnostic_id = identity("registration-limit", call["path"], call["line"], call.get("offset"))
                self.registration_diagnostics.append({"id": diagnostic_id, "path": call["path"], "line": call["line"],
                    "api": call["callee"], "reasons": sorted(limits), "states": call_used})
                if not self.registration_global_limited:
                    # Conservatively mark all callback objects reachable from
                    # this call's origins, irrespective of guards or route depth.
                    seen, todo = set(), [obj for obj, _, _, _ in origins]
                    while todo:
                        current = todo.pop()
                        if current in seen:
                            continue
                        seen.add(current)
                        if current in interface_objects:
                            self.registration_limited_objects[current].add(diagnostic_id)
                        todo.extend(edge[0] for edge in self.graph.get(current, ()) if edge[0] in relevant)
        self.registration_coverage = {"call_state_budget": self.registration_call_budget,
            "total_state_budget": self.registration_total_budget, "states": total_used,
            "calls_processed": processed, "calls_total": len(calls),
            "global_limit_reached": self.registration_global_limited,
            "limited_calls": len(self.registration_diagnostics)}
        if self.registration_global_limited or self.registration_diagnostics:
            self.truncated = True
        self.special_inode_paths(registrations)
        return registrations

    def special_inode_paths(self, registrations):
        """Record the conditional VFS inode-to-fops assignment as a source path.

        A non-static helper body is a source entry, not proof that a filesystem
        instantiated an inode or that a device node was opened.
        """
        for assignment in self.inode_assignments():
            fn = self.functions.get(assignment.get("owner"))
            if (fn is None or fn["name"] != "init_special_inode" or fn.get("static") or
                    "inode" not in fn.get("params", ()) or
                    not re.fullmatch(r"\s*inode->i_fop\s*", assignment["left"])):
                continue
            name = re.fullmatch(r"\s*&\s*([A-Za-z_]\w*)\s*", assignment["right"])
            if not name:
                continue
            candidates = [obj for obj in self.object_names.get(name[1], ())
                          if obj["struct"] == "file_operations" and not obj.get("owner")]
            compiled = [obj for obj in candidates if self.file_state(obj["path"])["state"] == "COMPILED"]
            targets = compiled if len(compiled) == 1 else candidates if len(candidates) == 1 else []
            for obj in targets:
                full_guard = conjunction(fn["guard"], assignment["guard"], obj["guard"])
                source_state = self.file_state(assignment["path"])
                target_state = self.file_state(obj["path"])
                evaluated = self.evaluate(full_guard, assignment["path"])
                if (source_state.get("reason") == "INDEX_SOURCE_MISMATCH" or
                        target_state.get("reason") == "INDEX_SOURCE_MISMATCH"):
                    state = "SOURCE_SNAPSHOT_MISMATCH"
                elif (source_state["state"] == "EXCLUDED" or target_state["state"] == "EXCLUDED" or
                      evaluated is False):
                    state = "BLOCKED_BY_CONFIG"
                else:
                    state = "CONDITIONAL"
                conditions = ["INIT_SPECIAL_INODE_CALLED", "SPECIAL_INODE_MODE_MATCH",
                              "INODE_OPENED"]
                if "S_ISBLK" in assignment["guard"] or "S_ISCHR" in assignment["guard"]:
                    conditions.append("DEVICE_PRESENT")
                registrations[obj["id"]].append({
                    "api": "init_special_inode", "path": assignment["path"],
                    "line": assignment["line"], "family": "file", "guard": full_guard,
                    "state": state, "links": [{"object": obj["id"], "field": "inode.i_fop",
                                               "assignment_line": assignment["line"]}],
                    "arguments": fn["params"],
                    "origin_object": {"id": obj["id"], "name": obj["name"],
                                      "struct": obj["struct"], "selectors": selectors(obj)},
                    "call_path": [{"function": fn["name"], "path": fn["path"], "line": fn["line"]}],
                    "runtime_conditions": conditions, "build_state": source_state["state"],
                    "root_resolved": False, "source_entry_resolved": True})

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
        self.ioctl_index = prepare_ioctl_index(
            self.index, functions=self.functions, by_name=self.function_names,
            calls=self.calls_by_owner)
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
                if not ast_facts:
                    # Clang can omit the file on a main-TU declaration after a
                    # header declaration. The AST summary then carries the last
                    # header path but retains the main-TU line and command.
                    ast_facts = self.ast_bindings_by_tu_line.get(
                        (obj["path"], obj["line"], obj["name"], obj["struct"]), [])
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
                    resolved = lambda p: p["root_resolved"] or p.get("source_entry_resolved", False)
                    registration = "CONDITIONAL" if any(resolved(p) and p["state"] == "CONDITIONAL" for p in paths) else "PATH_FOUND" if any(resolved(p) and p["state"] == "PATH_FOUND" for p in paths) else "UNKNOWN"
                else:
                    registration = "KNOWN_PATHS_BLOCKED"
                limited = self.registration_global_limited or bool(self.registration_limited_objects.get(obj["id"]))
                if limited and registration == "KNOWN_PATHS_BLOCKED":
                    registration = "UNKNOWN"
                reasons = []
                if limited:
                    reasons.append("REGISTRATION_SEARCH_RESOURCE_LIMIT")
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
                candidate = {"id": identity(obj["id"], field["field"], field["line"]), "family": family,
                    "object": obj["name"], "object_id": obj["id"], "struct": obj["struct"], "operation": field["field"],
                    "handler": handler, "abi": "compat" if "compat" in field["field"] else "native_or_shared",
                    "source": {"path": obj["path"], "line": field["line"], "origin": obj["origin"],
                               "sha256": self.current_hash(obj["path"]),
                               **({"component": component_for(obj["path"], self.source_roots)[0],
                                   "relative_path": component_for(obj["path"], self.source_roots)[1]}
                                  if self.source_roots else {})},
                    "selectors": selectors(obj),
                    "guard": combined, "configs": sorted(set(re.findall(r"CONFIG_\w+", combined + " " + build_state.get("selection", {}).get("guard", "")))),
                    "build": build_state, "binding_state": binding, "registration_state": registration,
                    "stub_state": stub, "registration_paths": paths, "delegation": delegates,
                    "registration_search": {"resource_limit_reached": limited,
                        "diagnostic_ids": sorted(self.registration_limited_objects.get(obj["id"], ()))},
                    "runtime_conditions": sorted({c for p in paths for c in p["runtime_conditions"]}), "reasons": reasons}
                candidate["public_endpoints"] = endpoints_for(
                    candidate, self.index, self.assignments_by_owner)
                command_key = tuple(sorted(fn["id"] for fn in functions))
                if ("ioctl" in field["field"] and command_key
                        and binding not in {"NULL", "CLANG_NULL", "EXCLUDED_BY_CONFIG"}):
                    if command_key not in self.ioctl_command_cache:
                        self.ioctl_command_cache[command_key] = commands_for(
                            functions, self.index, self.ioctl_index)
                    candidate["ioctl_commands"] = self.ioctl_command_cache[command_key]
                else:
                    candidate["ioctl_commands"] = []
                interfaces.append(candidate)
        interfaces.sort(key=lambda x: (x["source"]["path"], x["source"]["line"], x["operation"]))
        dispatch_groups = defaultdict(list)
        for item in interfaces:
            if item["binding_state"] not in {"EXCLUDED_BY_CONFIG", "NULL", "CLANG_NULL"} and item["build"]["state"] != "EXCLUDED":
                dispatch_groups[item["struct"] + "." + item["operation"]].append(item["id"])
        result = {"schema": SCHEMA, "kind": "analysis", "source_digest": self.index["source_digest"],
                "rule_version": self.index.get("rule_version"),
                "extractor_digest": self.index.get("extractor_digest"),
                "source_root": self.index["source_root"], "config_sha256": self.build["config"]["sha256"],
                "config_kind": self.build["config"]["kind"],
                **({"source_roots": self.source_roots, "primary_component": self.index["primary_component"],
                    "component_config_sha256": {name: row["sha256"] for name, row in
                                                 self.build["component_configs"].items()},
                    "component_config_kind": {name: row["kind"] for name, row in
                                              self.build["component_configs"].items()}}
                   if self.source_roots else {}),
                "build_status": self.build["build_status"], "interfaces": interfaces,
                "dispatch_groups": dict(dispatch_groups),
                "registration_search": {**self.registration_coverage, "diagnostics": self.registration_diagnostics},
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
                            "files": len(self.index["files"]),
                            "parse_diagnostics": self.index.get("_diagnostic_total", len(self.index["diagnostics"])),
                            "diagnostic_reasons": self.index.get("_diagnostic_counts",
                                dict(Counter(d["reason"] for d in self.index["diagnostics"]))),
                            "registration_search_limited_interfaces": sum(i["registration_search"]["resource_limit_reached"] for i in interfaces),
                            "public_endpoints": len({endpoint["id"] for i in interfaces for endpoint in i["public_endpoints"]}),
                            "ioctl_commands": len({command["id"] for i in interfaces for command in i["ioctl_commands"]}),
                            "bounded_graph_truncated": self.truncated},
                "limitations": self.index["limitations"] + ["Clang AST 확인은 명시적으로 분석한 번역 단위에 한정된다.",
                    "등록 경로는 소스 구조를 제한적으로 추적한 결과이며 실행 성공을 뜻하지 않는다.",
                    "COMPILED는 최종 링크를 증명하지 않는다. 산출물의 존재만으로 개별 심볼 연결을 확인할 수 없다.",
                    "찾은 경로가 차단돼도 다른 등록 경로의 부재는 확인할 수 없다.",
                    "탐색 상한 뒤의 미조사 경로는 등록 부재나 접근 거부의 근거가 아니다.",
                    "타입별 간접 호출 그룹은 가능한 대상 후보이며 실행 중 객체 연결의 증거가 아니다.",
                    "오류값을 반환하는 일반 함수를 단순 스텁으로 분류하지 않는다."]}
        return enrich_analysis(result)
