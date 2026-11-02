#!/usr/bin/env python3
"""Stream a saved source index using the S2/S5 counting definitions; no analysis/build.

Usage: python docs/sky-index-summary.py source-index.json new-summary.json
Top-level record order is irrelevant to counts; repeated records remain counted.
"""
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import sys

import ijson
from ijson.common import ObjectBuilder
from gki_surface.rules import REGISTRATIONS, TYPES

ARRAYS = {'files', 'objects', 'functions', 'calls', 'roots', 'assignments',
          'layouts', 'diagnostics', 'syscalls', 'includes'}


def records(stream):
    builder = None
    depth = 0
    for prefix, event, value in ijson.parse(stream):
        if builder is None:
            if prefix.endswith('.item') and prefix[:-5] in ARRAYS and event == 'start_map':
                kind, builder, depth = prefix[:-5], ObjectBuilder(), 0
            elif prefix and '.' not in prefix and prefix not in ARRAYS:
                if event in ('start_map', 'start_array'):
                    kind, builder, depth = prefix, ObjectBuilder(), 0
                elif event in ('string', 'number', 'boolean', 'null'):
                    yield prefix, value
        if builder is not None:
            builder.event(event, value)
            depth += (event in ('start_map', 'start_array')) - (event in ('end_map', 'end_array'))
            if depth == 0:
                yield kind, builder.value
                builder = None


def summarize(stream):
    counts = Counter({k: 0 for k in ARRAYS})
    statuses, scopes, structs, families, ops_struct, ops_family = [Counter() for _ in range(6)]
    diag_paths, api_paths = [defaultdict(set) for _ in range(2)]
    diag, apis, roots, object_paths, operation_paths = [Counter() for _ in range(5)]
    files, metadata = {}, {}
    digest = hashlib.sha256()
    for kind, row in records(stream):
        if kind not in ARRAYS:
            metadata[kind] = row
            continue
        counts[kind] += 1
        if kind == 'files':
            path = row['path']
            if path in files:
                raise ValueError('Duplicate file inventory path: ' + path)
            files[path] = row
            statuses[row['status']] += 1
            scopes[row['scope']] += 1
            if 'sha256' in row:
                digest.update(path.encode() + b'\0' + row['sha256'].encode())
        elif kind == 'objects':
            struct = row['struct']
            family, allowed = TYPES.get(struct, ('UNMODELED_STRUCT', set()))
            structs[struct] += 1
            families[family] += 1
            object_paths[row['path']] += 1
            for field in row['fields']:
                if field['field'] in allowed:
                    ops_struct[struct] += 1
                    ops_family[family] += 1
                    operation_paths[row['path']] += 1
        elif kind == 'diagnostics':
            diag[row['reason']] += 1
            diag_paths[row['reason']].add(row['path'])
        elif kind == 'calls' and row['callee'] in REGISTRATIONS:
            apis[row['callee']] += 1
            api_paths[row['callee']].add(row['path'])
        elif kind == 'roots':
            roots[row['kind']] += 1
    if digest.hexdigest() != metadata.get('source_digest'):
        raise ValueError('Inventory hashes/order disagree with source_digest')
    for path, row in files.items():
        if row.get('objects', 0) != object_paths[path]:
            raise ValueError('Per-file object count disagrees: ' + path)
    if sum(structs.values()) != counts['objects'] or sum(diag.values()) != counts['diagnostics']:
        raise ValueError('Record conservation failed')
    return dict(metadata=metadata, files=dict(total=len(files), status=dict(statuses), scope=dict(scopes)),
                records=dict(counts), objects_by_struct=dict(structs), objects_by_family=dict(families),
                supported_operation_fields=sum(ops_struct.values()),
                operation_fields_by_struct={s: ops_struct[s] for s in sorted(TYPES)},
                operation_fields_by_family={f: ops_family[f] for f in sorted({v[0] for v in TYPES.values()})},
                registration_api_calls={k: dict(records=apis[k], files=len(api_paths[k])) for k in sorted(REGISTRATIONS)},
                registration_call_records=sum(apis.values()),
                diagnostics={k: dict(records=n, files=len(diag_paths[k])) for k, n in diag.items()},
                roots_by_kind=dict(roots), zero_object_files=sum(object_paths[p] == 0 for p in files),
                zero_supported_operation_files=sum(operation_paths[p] == 0 for p in files),
                limits='Syntax records, not active interfaces or all kernel functions. NULL/repeated branches count. '
                       'PARSED may retain later layout diagnostics. Syscall expressions/roots are separate units.')


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit('Usage: sky-index-summary.py INDEX.json NEW-SUMMARY.json')
    destination = Path(sys.argv[2])
    if destination.exists():
        raise SystemExit('Refusing existing output: ' + str(destination))
    with Path(sys.argv[1]).open('rb') as stream:
        result = summarize(stream)
    with destination.open('x', encoding='utf-8') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
    print(json.dumps(dict(files=result['files']['total'], records=result['records'],
                         supported_operation_fields=result['supported_operation_fields'])))
