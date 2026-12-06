"""Conservative public endpoint and ioctl-command views.

These helpers describe what source evidence names.  They never turn a source
registration call into proof that an endpoint existed on a running device.
"""
from __future__ import annotations

import ast
import re
from collections import defaultdict

from .model import identity


STRING_TOKEN = re.compile(r'(?:u8|u|U|L)?"(?:\\.|[^"\\])*"')
IOCTL_MACRO = re.compile(r"^\s*(_IO(?:WR|R|W)?)\s*\((.*)\)\s*$", re.S)


def c_string(expression: str) -> str | None:
    """Return a concatenated C string only when the whole expression is literal."""
    tokens = list(STRING_TOKEN.finditer(expression.strip()))
    if not tokens:
        return None
    remainder = STRING_TOKEN.sub("", expression).strip()
    if remainder:
        return None
    values = []
    try:
        for token in tokens:
            raw = re.sub(r"^(?:u8|u|U|L)", "", token.group())
            value = ast.literal_eval(raw)
            if not isinstance(value, str):
                return None
            values.append(value)
    except (SyntaxError, ValueError):
        return None
    return "".join(values)


def _selector(selectors: list[dict], field: str) -> tuple[str | None, str | None]:
    matches = [row["value"] for row in selectors if row["field"].split(".")[-1] == field]
    if not matches:
        return None, None
    values = {value for value in matches}
    expression = matches[0] if len(values) == 1 else " | ".join(sorted(values))
    return c_string(expression), expression


def _null(expression: str) -> bool:
    return re.fullmatch(r"\s*(?:NULL|0|\(\s*void\s*\*\s*\)\s*0)\s*", expression) is not None


def _endpoint(candidate: dict, registration: dict, *, kind: str, namespace: str,
              name: str | None = None, expression: str | None = None,
              path: str | None = None, resolution: str) -> dict:
    evidence = {"api": registration["api"], "path": registration["path"],
                "line": registration["line"], "guard": registration.get("guard")}
    key = path if path is not None else name if name is not None else expression
    return {"id": identity("public-endpoint", candidate["object_id"], kind, key,
                           evidence["path"], evidence["line"]),
            "kind": kind, "namespace": namespace, "name": name,
            **({"expression": expression} if expression is not None else {}),
            **({"path": path} if path is not None else {}),
            "resolution": resolution,
            "registration_state": registration["state"],
            "runtime_conditions": registration.get("runtime_conditions", []),
            "evidence": evidence}


def _assigned_member(index: dict, registration: dict, member: str,
                     assignments_by_owner=None) -> tuple[str | None, dict | None]:
    owner = registration.get("owner_function", {}).get("id")
    args = registration.get("arguments", [])
    if not owner or not args:
        return None, None
    base = re.sub(r"\s+", "", args[0]).lstrip("&")
    while base.startswith("(") and base.endswith(")"):
        base = base[1:-1]
    locations = {base + "." + member, base + "->" + member}
    assignments = (assignments_by_owner.get(owner, ()) if assignments_by_owner is not None
                   else index.get("assignments", []))
    matches = [row for row in assignments
               if row.get("owner") == owner and row.get("path") == registration.get("path")
               and row.get("line", 0) <= registration.get("line", 0)
               and re.sub(r"\s+", "", row.get("left", "")) in locations]
    if not matches:
        return None, None
    latest = max(matches, key=lambda row: (row.get("offset", 0), row.get("line", 0)))
    value = c_string(latest.get("right", ""))
    if value is None or latest.get("guard") != "1":
        return None, None
    return value, {"path": latest["path"], "line": latest["line"],
                   "expression": latest["right"], "member": member}


def endpoints_for(candidate: dict, index: dict | None = None, assignments_by_owner=None) -> list[dict]:
    """Derive endpoint names from the registration evidence of one candidate."""
    rows = []
    candidate_selectors = candidate.get("selectors", [])
    for registration in candidate.get("registration_paths", []):
        api = registration["api"]
        args = registration.get("arguments", [])
        selectors = registration.get("origin_object", {}).get("selectors", [])
        literal, expression = _selector(selectors, "name")

        if api == "misc_register":
            name_evidence = None
            nodename, node_evidence = _assigned_member(
                index or {}, registration, "nodename", assignments_by_owner)
            assigned_name, assigned_evidence = _assigned_member(
                index or {}, registration, "name", assignments_by_owner)
            if nodename is not None:
                literal, expression, name_evidence = nodename, node_evidence["expression"], node_evidence
            elif literal is None and assigned_name is not None:
                literal, expression, name_evidence = assigned_name, assigned_evidence["expression"], assigned_evidence
            endpoint = _endpoint(candidate, registration, kind="device_node",
                namespace="devfs", name=literal, expression=expression,
                path="/dev/" + literal.lstrip("/") if literal else None,
                resolution="EXACT" if literal else "DYNAMIC_NAME")
            if name_evidence:
                endpoint["name_evidence"] = name_evidence
            rows.append(endpoint)
        elif api.startswith("proc_create") and args:
            name = c_string(args[0])
            parent = args[2] if len(args) > 2 else "<missing>"
            exact = name is not None and _null(parent) and "/" not in name
            rows.append(_endpoint(candidate, registration, kind="procfs_entry",
                namespace="procfs", name=name, expression=args[0],
                path="/proc/" + name if exact else None,
                resolution="EXACT" if exact else "PARENT_UNRESOLVED" if name else "DYNAMIC_NAME"))
        elif api.startswith("debugfs_create_file") and args:
            name = c_string(args[0])
            parent = args[2] if len(args) > 2 else "<missing>"
            exact = name is not None and _null(parent) and "/" not in name
            rows.append(_endpoint(candidate, registration, kind="debugfs_entry",
                namespace="debugfs", name=name, expression=args[0],
                path="/sys/kernel/debug/" + name if exact else None,
                resolution="EXACT" if exact else "PARENT_UNRESOLVED" if name else "DYNAMIC_NAME"))
        elif api.startswith("anon_inode_") or api in {"alloc_file_pseudo", "alloc_file_clone"}:
            expression = args[0] if args and api.startswith("anon_inode_") else None
            rows.append(_endpoint(candidate, registration, kind="anonymous_fd",
                namespace="file_descriptor", name=c_string(expression) if expression else None,
                expression=expression, resolution="NO_FILESYSTEM_PATH"))
        elif api.startswith("register_sysctl") or api == "__register_sysctl_base":
            procname, proc_expr = _selector(candidate_selectors, "procname")
            prefix = c_string(args[0]) if args and api not in {"register_sysctl_table", "register_sysctl_paths"} else None
            exact = procname is not None and (prefix is not None or api == "register_sysctl_table")
            location = "/proc/sys/" + "/".join(x.strip("/") for x in (prefix, procname) if x) if exact else None
            rows.append(_endpoint(candidate, registration, kind="sysctl_entry",
                namespace="proc_sys", name=procname, expression=proc_expr, path=location,
                resolution="EXACT" if exact else "PARENT_UNRESOLVED" if procname else "DYNAMIC_NAME"))
        elif api in {"sysfs_create_file", "sysfs_create_files", "sysfs_create_group",
                     "sysfs_create_groups", "sysfs_create_bin_file", "device_create_file",
                     "device_add_groups", "kobject_init_and_add"}:
            attr, attr_expr = _selector(candidate_selectors, "name")
            if attr is None and candidate.get("source", {}).get("origin") == "modeled_macro":
                match = re.match(r"(?:dev|driver|bus|class|kobj)_attr_(.+)$", candidate["object"])
                if match:
                    attr, attr_expr = match[1], candidate["object"]
            rows.append(_endpoint(candidate, registration, kind="sysfs_attribute",
                namespace="sysfs", name=attr, expression=attr_expr,
                resolution="PARENT_UNRESOLVED" if attr else "DYNAMIC_NAME"))
        elif api == "configfs_register_subsystem":
            attr, attr_expr = _selector(candidate_selectors, "name")
            rows.append(_endpoint(candidate, registration, kind="configfs_attribute",
                namespace="configfs", name=attr, expression=attr_expr,
                resolution="PARENT_UNRESOLVED" if attr else "DYNAMIC_NAME"))
        elif api == "genl_register_family":
            rows.append(_endpoint(candidate, registration, kind="generic_netlink_family",
                namespace="generic_netlink", name=literal, expression=expression,
                resolution="NON_FILESYSTEM_IDENTIFIER"))
        elif api in {"netlink_kernel_create", "__netlink_kernel_create"}:
            at = 1 if api == "netlink_kernel_create" else 2
            expression = args[at] if len(args) > at else None
            rows.append(_endpoint(candidate, registration, kind="netlink_protocol",
                namespace="netlink", expression=expression,
                resolution="NON_FILESYSTEM_IDENTIFIER"))
        elif api == "sock_register":
            family, family_expr = _selector(selectors, "family")
            rows.append(_endpoint(candidate, registration, kind="socket_family",
                namespace="socket", name=family, expression=family_expr,
                resolution="NON_FILESYSTEM_IDENTIFIER"))
        elif api in {"inet_register_protosw", "inet6_register_protosw", "proto_register"}:
            _, type_expr = _selector(selectors, "type")
            _, protocol_expr = _selector(selectors, "protocol")
            expression = "/".join(x for x in (type_expr, protocol_expr) if x) or None
            rows.append(_endpoint(candidate, registration, kind="socket_protocol",
                namespace="socket", expression=expression,
                resolution="NON_FILESYSTEM_IDENTIFIER"))
        elif api == "register_filesystem":
            rows.append(_endpoint(candidate, registration, kind="filesystem_type",
                namespace="mount", name=literal, expression=expression,
                resolution="NON_FILESYSTEM_IDENTIFIER"))
        elif api in {"add_disk", "device_add_disk"}:
            disk_name, disk_expr = _selector(selectors, "disk_name")
            rows.append(_endpoint(candidate, registration, kind="block_device",
                namespace="block", name=disk_name, expression=disk_expr,
                resolution="DEVICE_NODE_RUNTIME_ASSIGNED"))
        elif api in {"register_chrdev", "__register_chrdev", "cdev_add", "cdev_device_add"}:
            name_at = 1 if api == "register_chrdev" else 3 if api == "__register_chrdev" else None
            name_expr = args[name_at] if name_at is not None and len(args) > name_at else None
            rows.append(_endpoint(candidate, registration, kind="character_device",
                namespace="char_device", name=c_string(name_expr) if name_expr else None,
                expression=name_expr, resolution="DEVICE_NODE_NOT_PROVEN"))

    deduplicated = {row["id"]: row for row in rows}
    return sorted(deduplicated.values(), key=lambda row: (row["kind"], row.get("path", ""), row["id"]))


def _split_arguments(value: str) -> list[str] | None:
    args, start, depth, quote, escaped = [], 0, 0, None, False
    for offset, char in enumerate(value):
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
        elif char in {'"', "'"}:
            quote = char
        elif char in "([{":
            depth += 1
        elif char in ")]}" and depth:
            depth -= 1
        elif char == "," and depth == 0:
            args.append(value[start:offset].strip())
            start = offset + 1
    if quote or depth:
        return None
    args.append(value[start:].strip())
    return args


def ioctl_encoding(expression: str) -> dict | None:
    match = IOCTL_MACRO.fullmatch(expression)
    if not match:
        return None
    args = _split_arguments(match[2])
    expected = 2 if match[1] == "_IO" else 3
    if args is None or len(args) != expected:
        return None
    directions = {"_IO": "NONE", "_IOR": "READ", "_IOW": "WRITE", "_IOWR": "READ_WRITE"}
    return {"macro": match[1], "direction": directions[match[1]], "type": args[0],
            "number": args[1], **({"data_type": args[2]} if len(args) == 3 else {})}


def _selector_name(expression: str) -> str:
    value = expression.strip()
    while value.startswith("(") and value.endswith(")"):
        value = value[1:-1].strip()
    return value


def prepare_ioctl_index(index: dict, *, functions=None, by_name=None, calls=None) -> dict:
    all_functions = functions if functions is not None else {
        row["id"]: row for row in index.get("functions", [])}
    if by_name is None:
        by_name = defaultdict(list)
        for row in all_functions.values():
            by_name[row["name"]].append(row)
    if calls is None:
        calls = defaultdict(list)
        for row in index.get("calls", []):
            calls[row.get("owner")].append(row)
    definitions, cases_by_owner = defaultdict(list), defaultdict(list)
    for row in index.get("ioctl_definitions", []):
        definitions[row["name"]].append(row)
    for row in index.get("ioctl_cases", []):
        cases_by_owner[row.get("owner")].append(row)
    return {"functions": all_functions, "by_name": by_name, "calls": calls,
            "definitions": definitions, "cases_by_owner": cases_by_owner}


def commands_for(functions: list[dict], index: dict, prepared: dict | None = None) -> list[dict]:
    """Join switch cases in resolved ioctl handlers with reviewed UAPI defines."""
    roots = {function["id"]: function for function in functions}
    if not roots:
        return []
    prepared = prepared or prepare_ioctl_index(index)
    all_functions, by_name, calls = (prepared["functions"], prepared["by_name"], prepared["calls"])

    # Follow only direct calls where an ioctl command parameter is visibly
    # passed to a callee parameter. This covers wrapper/helper dispatch without
    # treating every switch reachable from the handler as an ioctl table.
    owners = {}
    routes = {}
    queue = []
    command_name = re.compile(r"(?:cmd|command|request|ioctl)(?:_|$)", re.I)
    for function in roots.values():
        parameters = {name for name in function.get("params", []) if command_name.search(name)}
        if not parameters:
            parameters = set(function.get("params", []))
        queue.append((function, parameters, []))
    seen = set()
    while queue:
        function, command_parameters, route = queue.pop(0)
        state = (function["id"], tuple(sorted(command_parameters)))
        if state in seen or len(route) > 4:
            continue
        seen.add(state)
        owners[function["id"]] = (function, command_parameters)
        routes.setdefault(function["id"], route)
        for call in calls.get(function["id"], []):
            if not re.fullmatch(r"[A-Za-z_]\w*", call.get("callee", "")):
                continue
            targets = by_name.get(call["callee"], [])
            same_file = [target for target in targets if target["path"] == function["path"]]
            targets = same_file or targets if len(targets) == 1 else same_file
            for target in targets:
                propagated = set()
                for offset, argument in enumerate(call.get("args", [])):
                    if offset >= len(target.get("params", [])):
                        break
                    identifiers = set(re.findall(r"\b[A-Za-z_]\w*\b", argument))
                    if identifiers & command_parameters:
                        propagated.add(target["params"][offset])
                if propagated:
                    queue.append((target, propagated, route + [{"function": target["name"],
                        "path": call["path"], "line": call["line"]}]))
    definitions = prepared["definitions"]

    def resolve_definition(expression: str):
        chain, seen, ambiguous = [], set(), False
        current = expression
        for _ in range(8):
            if current in seen or not re.fullmatch(r"[A-Za-z_]\w*", current):
                break
            seen.add(current)
            matching = definitions.get(current, [])
            unique = {row["expression"] for row in matching}
            if len(unique) != 1:
                ambiguous = len(unique) > 1
                break
            definition = matching[0]
            chain.append(definition)
            current = definition["expression"]
            if ioctl_encoding(current):
                return definition, current, chain, ambiguous
        return (chain[-1] if chain else None), current, chain, ambiguous
    rows = []
    for owner_id, resolved in owners.items():
        for case in prepared["cases_by_owner"].get(owner_id, ()):
            function, command_parameters = resolved
            selector = _selector_name(case.get("selector", ""))
            selector_state = ("HANDLER_PARAMETER" if function["id"] in roots and selector in command_parameters
                              else "PROPAGATED_HANDLER_PARAMETER" if selector in command_parameters
                              else "UNCONFIRMED_SELECTOR")
            expression = case["expression"]
            definition, encoded_expression, definition_chain, ambiguous = resolve_definition(expression)
            encoding = ioctl_encoding(encoded_expression)
            rows.append({"id": identity("ioctl-command", function["id"], expression, case["line"]),
                "name": expression if re.fullmatch(r"[A-Za-z_]\w*", expression) else None,
                "expression": expression, "selector": case.get("selector"),
                "selector_state": selector_state,
                "handler": functions[0]["name"] if len({row["name"] for row in functions}) == 1 else None,
                "dispatch_handler": function["name"],
                "guard": case.get("guard", "1"),
                "case_source": {"path": case["path"], "line": case["line"]},
                **({"via": routes[function["id"]]} if routes.get(function["id"]) else {}),
                **({"definition": {key: definition[key] for key in
                                    ("path", "line", "expression", "guard", "origin")}}
                   if definition else {}),
                **({"definition_chain": [{key: item[key] for key in
                                          ("name", "path", "line", "expression", "guard", "origin")}
                                         for item in definition_chain]}
                   if len(definition_chain) > 1 else {}),
                **({"encoding": encoding} if encoding else {}),
                **({"definition_state": "AMBIGUOUS"} if ambiguous else {})})
    return sorted(rows, key=lambda row: (row["case_source"]["path"], row["case_source"]["line"], row["expression"]))
