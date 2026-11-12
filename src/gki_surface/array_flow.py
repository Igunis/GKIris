"""Bounded source evidence for indexed operation-table selection.

This records possible selections and their guards; it does not assert a runtime
minor value or that opening a device succeeds.
"""
from __future__ import annotations

import re

from .config import conjunction

IDENT = r"[A-Za-z_]\w*"
INDEXED = re.compile(rf"&?\s*({IDENT})\s*\[\s*([^\[\]]+)\s*\]")


def selections(expression, before, assignments, depth=0):
    if depth >= 8:
        return []
    expression = expression.strip()
    direct = INDEXED.fullmatch(expression)
    if direct:
        return [{"array": direct[1], "index_expression": direct[2].strip(),
                 "guard": "1", "selection_line": before["line"]}]
    if not re.fullmatch(IDENT, expression):
        return []
    stores = sorted((a for a in assignments
                     if a["left"].strip() == expression
                     and a.get("offset", a["line"]) < before.get("offset", before["line"])),
                    key=lambda a: a.get("offset", a["line"]), reverse=True)
    remaining, found = "1", []
    for store in stores:
        for selection in selections(store["right"], store, assignments, depth + 1):
            found.append({**selection, "guard": conjunction(remaining, store["guard"], selection["guard"])})
        # Even an unrecognized store kills an earlier value on its taken branch.
        if store["guard"] == "1":
            break
        remaining = conjunction(remaining, f"!({store['guard']})")
    return found


def member_selections(expression, before, assignments):
    alias = re.fullmatch(rf"\s*({IDENT})\s*->\s*({IDENT})\s*", expression)
    direct = re.fullmatch(rf"\s*({IDENT}\s*\[[^\[\]]+\])\s*\.\s*({IDENT})\s*", expression)
    match = alias or direct
    if not match:
        return []
    return [{**selection, "member": match[2]}
            for selection in selections(match[1], before, assignments)]


def index_match(selected, element):
    """Return an explicit runtime condition; reject unequal literal indices."""
    if element.startswith("ARRAY_POSITION_UNRESOLVED_"):
        return None
    try:
        return "1" if int(selected, 0) == int(element, 0) else None
    except ValueError:
        return f"({selected}) == ({element})"
