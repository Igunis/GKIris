"""Candidate-independent /dev metadata and sampled ADB collector credentials."""
from __future__ import annotations

import base64
import re
import stat
import time
from pathlib import Path, PurePosixPath

from . import __version__
from .build_match import gnu_build_id_from_notes
from .device_transport import AdbTransport, utc_now
from .model import SCHEMA, identity, write_json

PROPERTIES = ('ro.build.fingerprint', 'ro.product.device', 'ro.product.model',
              'ro.product.cpu.abi', 'ro.product.cpu.abilist', 'ro.kernel.qemu',
              'ro.build.type', 'ro.build.version.release', 'ro.build.version.sdk')
NAMESPACES = ('mnt', 'pid', 'user', 'net', 'ipc', 'uts', 'cgroup', 'time')
STAT_FORMAT = '%f %u %g %t %T %i %d %s'


def subject_script():
    # Capture the shell's /proc entries, not the short-lived cat/readlink child.
    lines = ['gki_subject_pid=$$', 'printf "GKI_PID %s\\n" "$gki_subject_pid"']
    commands = [('status', 'cat "/proc/$gki_subject_pid/status"'),
                ('selinux', 'cat "/proc/$gki_subject_pid/attr/current"')]
    commands.extend(('ns_' + name, f'readlink "/proc/$gki_subject_pid/ns/{name}"') for name in NAMESPACES)
    for key, command in commands:
        lines += [f'printf "GKI_BEGIN {key}\\n"', command, 'gki_subject_rc=$?',
                  f'printf "\\nGKI_END {key} %s\\n" "$gki_subject_rc"']
    return '\n'.join(lines)


def parse_subject(text):
    match = re.match(r'GKI_PID ([1-9][0-9]*)\n', text)
    if not match:
        raise ValueError('Missing collector PID')
    sections, cursor = {}, match.end()
    for key in ('status', 'selinux', *('ns_' + name for name in NAMESPACES)):
        start = 'GKI_BEGIN ' + key + '\n'
        if not text.startswith(start, cursor):
            raise ValueError('Malformed subject section')
        end = re.search(r'\nGKI_END ' + key + r' ([0-9]+)\n', text[cursor + len(start):])
        if end is None:
            raise ValueError('Missing subject section terminator')
        body_start = cursor + len(start)
        body = text[body_start:body_start + end.start()]
        if 'GKI_BEGIN ' in body or 'GKI_END ' in body:
            raise ValueError('Conflicting subject frame markers')
        sections[key] = {'value': body.strip() if end[1] == '0' else None,
                         'status': 'OBSERVED' if end[1] == '0' else 'COMMAND_FAILED', 'exit_code': int(end[1])}
        cursor = body_start + end.end()
    if text[cursor:].strip():
        raise ValueError('Unexpected subject trailing data')
    fields = {}
    for line in (sections['status']['value'] or '').splitlines():
        if ':' in line:
            key, value = line.split(':', 1)
            if key in fields:
                raise ValueError('Duplicate proc status field')
            fields[key] = value.strip()
    credentials, missing = {}, []
    for key in ('Uid', 'Gid', 'Groups'):
        value = fields.get(key)
        if value is not None and re.fullmatch(r'\d+(?:\s+\d+)*|', value):
            parsed = [int(n) for n in value.split()]
            if key == 'Groups' or len(parsed) == 4:
                credentials[key] = parsed
                continue
        credentials[key] = None
        missing.append(key)
    for key in ('CapInh', 'CapPrm', 'CapEff', 'CapBnd', 'CapAmb', 'Seccomp', 'Seccomp_filters', 'NoNewPrivs'):
        value = fields.get(key)
        valid = value is not None and re.fullmatch(r'[0-9a-fA-F]+' if key.startswith('Cap') else r'\d+', value)
        credentials[key] = value if valid else None
        if not valid:
            missing.append(key)
    if fields.get('Pid') != match[1]:
        missing.append('PID_STATUS_MISMATCH')
    if not re.fullmatch(r'[^:\s]+:[^:\s]+:[^:\s]+:[^\s]+', sections['selinux']['value'] or ''):
        sections['selinux']['status'] = 'UNKNOWN'
        missing.append('selinux')
    for name in NAMESPACES:
        entry = sections['ns_' + name]
        if not re.fullmatch(r'[a-z_]+:\[\d+\]', entry['value'] or ''):
            entry['status'] = 'UNKNOWN'
            missing.append('ns_' + name)
    return {'pid': int(match[1]), 'credentials': credentials,
            'selinux': sections['selinux'], 'namespaces': {name: sections['ns_' + name] for name in NAMESPACES},
            'missing': missing, 'role': 'ADB_COLLECTOR_SAMPLE',
            'note': 'UID/GID contain real, effective, saved and filesystem IDs. This is not a probe execution context; seccomp filters were not recovered.'}


def parse_stat(raw):
    parts = raw.decode('ascii').split()
    if len(parts) != 8:
        raise ValueError('Unexpected stat field count')
    mode, uid, gid, major, minor, inode, device, size = [int(v, 16 if n in (0, 3, 4) else 10) for n, v in enumerate(parts)]
    if min(mode, uid, gid, major, minor, inode, device, size) < 0:
        raise ValueError('Negative stat field')
    kind = {stat.S_IFCHR: 'char', stat.S_IFBLK: 'block', stat.S_IFDIR: 'directory',
            stat.S_IFREG: 'file', stat.S_IFLNK: 'symlink', stat.S_IFIFO: 'fifo', stat.S_IFSOCK: 'socket'}.get(stat.S_IFMT(mode), 'unknown')
    return {'mode': mode, 'permissions_octal': oct(stat.S_IMODE(mode)), 'uid': uid, 'gid': gid,
            'kind': kind, 'inode': inode, 'filesystem_device': device, 'size': size,
            'major': major if kind in {'char', 'block'} else None,
            'minor': minor if kind in {'char', 'block'} else None}


def parse_modules(text):
    rows = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        fields = line.split()
        if len(fields) < 6 or not fields[1].isdigit() or not re.fullmatch(r'-?\d+', fields[2]):
            raise ValueError(f'Malformed /proc/modules row {number}')
        rows.append({'name': fields[0], 'size': int(fields[1]), 'references': int(fields[2]),
                     'dependents': [] if fields[3] == '-' else [x for x in fields[3].split(',') if x],
                     'kernel_state': fields[4], 'address': fields[5], 'extra_fields': fields[6:],
                     'load_state': 'OBSERVED_LOADED', 'line': number})
    return rows


def collect_device(adb, serial, output, *, roots=('/dev',), timeout=10, max_bytes=1024 * 1024,
                   max_objects=2000, duration=300, transport_factory=AdbTransport):
    if type(max_objects) is not int or max_objects < 1 or not 0 < duration <= 86400:
        raise ValueError('Object limit must be positive and duration must be in (0,86400] seconds')
    roots = sorted(set(roots))
    if not roots or any(not (p == '/dev' or p.startswith('/dev/')) or
                        '..' in PurePosixPath(p).parts or '\x00' in p for p in roots):
        raise ValueError('Collection roots must be absolute paths within /dev without parent traversal')
    ancestor_paths = set()
    for root in roots:
        parent = PurePosixPath(root).parent
        while True:
            ancestor_paths.add(str(parent))
            if str(parent) == '/':
                break
            parent = parent.parent
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    transport = transport_factory(adb, serial, output, timeout=timeout, max_bytes=max_bytes)
    started, deadline = utc_now(), time.monotonic() + duration
    snapshot = {'schema': SCHEMA, 'kind': 'device', 'id': identity(serial, started), 'serial': serial,
                'tool_version': __version__, 'started_utc': started, 'status': 'RUNNING',
                'scope': {'roots': roots, 'cross_mounts': False, 'follow_symlinks': False,
                          'independent_of_static_candidates': True, 'max_objects': max_objects,
                          'duration_seconds': duration},
                'device': {}, 'subjects': [], 'path_ancestors': [], 'objects': [], 'diagnostics': [], 'commands': [],
                'limitations': ['Sequential collection is not an atomic snapshot.',
                    'Unobserved or inaccessible paths are UNKNOWN, not ABSENT.',
                    'Loaded modules do not enumerate built-in drivers.',
                    'ADB collector credentials are sampled; a later probe must record its own credentials.',
                    'No System/Radio execution context, policy evaluation or probe execution is established.',
                    'Path ancestor metadata is sampled, but POSIX ACLs and mount access restrictions are not evaluated.',
                    'Device/profile names and matching release strings do not prove a kernel build match.',
                    'find -xdev excludes nested mounts; select their /dev roots explicitly if needed.']}
    write_json(output / 'snapshot.json', snapshot)

    def command(key, args):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError('Collection duration limit reached')
        transport.timeout = min(timeout, remaining)
        record, body = transport.remote(key, args)
        if record['status'] != 'OK':
            snapshot['diagnostics'].append({'reason': record['status'], 'command_id': record['id'], 'key': key})
            return record['id'], None
        return record['id'], body

    def value(key, args):
        reference, body = command(key, args)
        return {'value': body.decode('utf-8', errors='replace').strip() if body is not None else None,
                'status': 'OBSERVED' if body is not None else 'UNKNOWN', 'command_id': reference}

    def subject(phase):
        reference, body = command('subject_' + phase, subject_script())
        row = {'phase': phase, 'command_id': reference, 'status': 'UNKNOWN'}
        if body is not None:
            try:
                row.update(parse_subject(body.decode('utf-8')))
                row['status'] = 'OBSERVED' if not row['missing'] else 'PARTIAL'
            except (ValueError, UnicodeError) as error:
                snapshot['diagnostics'].append({'reason': 'SUBJECT_PARSE_ERROR', 'command_id': reference, 'error': str(error)})
        snapshot['subjects'].append(row)

    try:
        device = snapshot['device']
        device['boot_id_before'] = value('boot_before', ['cat', '/proc/sys/kernel/random/boot_id'])
        device['kernel_release'] = value('kernel_release', ['uname', '-r'])
        device['kernel_machine'] = value('kernel_machine', ['uname', '-m'])
        notes_reference, notes_body = command('kernel_notes', ['cat', '/sys/kernel/notes'])
        device['kernel_build_id'] = {'value': None, 'status': 'UNKNOWN',
                                     'command_id': notes_reference}
        if notes_body is not None:
            try:
                build_id = gnu_build_id_from_notes(notes_body)
                if build_id:
                    device['kernel_build_id'].update(value=build_id, status='OBSERVED')
                else:
                    snapshot['diagnostics'].append({'reason': 'KERNEL_BUILD_ID_NOT_FOUND',
                        'command_id': notes_reference})
            except ValueError as error:
                snapshot['diagnostics'].append({'reason': 'KERNEL_NOTES_PARSE_ERROR',
                    'command_id': notes_reference, 'error': str(error)})
        device['properties'] = {key: value(key, ['getprop', key]) for key in PROPERTIES}
        device['selinux_enforcement_before'] = value('selinux_before', ['getenforce'])
        device['policy_sha256'] = value('policy_sha256', ['sha256sum', '/sys/fs/selinux/policy'])
        policy_output = device['policy_sha256']['value'] or ''
        policy_match = re.fullmatch(r'([0-9a-fA-F]{64})\s+\*?/sys/fs/selinux/policy', policy_output)
        device['policy_sha256']['digest'] = policy_match[1].lower() if policy_match else None
        if not policy_match:
            device['policy_sha256']['status'] = 'UNKNOWN'
        subject('before')
        for path in sorted(ancestor_paths):
            reference, body = command('ancestor_stat:' + path, ['stat', '-c', STAT_FORMAT, '--', path])
            row = {'path': path, 'presence': 'UNKNOWN', 'command_id': reference}
            if body is not None:
                try:
                    row.update(parse_stat(body))
                    row['presence'] = 'PRESENT'
                    if row['kind'] != 'directory':
                        snapshot['diagnostics'].append({'reason': 'ANCESTOR_NOT_DIRECTORY',
                            'command_id': reference, 'path': path})
                except (ValueError, UnicodeError) as error:
                    snapshot['diagnostics'].append({'reason': 'ANCESTOR_STAT_PARSE_ERROR',
                        'command_id': reference, 'path': path, 'error': str(error)})
            if row['presence'] == 'PRESENT':
                row['selinux'] = value('ancestor_label:' + path, ['stat', '-c', '%C', '--', path])
                label = row['selinux']['value']
                if not label or not re.fullmatch(r'[^:\s]+:[^:\s]+:[^:\s]+:[^\s]+', label):
                    row['selinux']['status'] = 'UNKNOWN'
            snapshot['path_ancestors'].append(row)
        device['loaded_modules'] = value('loaded_modules', ['cat', '/proc/modules'])
        device['loaded_modules']['entries'] = None
        if device['loaded_modules']['value'] is not None:
            try:
                device['loaded_modules']['entries'] = parse_modules(device['loaded_modules']['value'])
            except ValueError as error:
                snapshot['diagnostics'].append({'reason': 'MODULES_PARSE_ERROR',
                    'command_id': device['loaded_modules']['command_id'], 'error': str(error)})
        paths = set()
        enumeration = []
        for root in roots:
            reference, body = command('enumerate:' + root, ['find', root, '-xdev', '-print0'])
            complete = body is not None and body.endswith(b'\0')
            enumeration.append({'root': root, 'command_id': reference, 'complete': complete})
            if body is None:
                continue
            if not complete:
                snapshot['diagnostics'].append({'reason': 'ENUMERATION_FRAMING_ERROR', 'command_id': reference})
            for raw in body.split(b'\0')[:-1]:
                try:
                    path = raw.decode('utf-8')
                    if not (path == root or path.startswith(root.rstrip('/') + '/')) or '..' in PurePosixPath(path).parts:
                        raise ValueError('Enumerated path escapes the requested root')
                    paths.add(path)
                except (ValueError, UnicodeError) as error:
                    snapshot['diagnostics'].append({'reason': 'UNREPRESENTABLE_PATH', 'command_id': reference,
                        'path_base64': base64.b64encode(raw).decode(), 'error': str(error)})
        snapshot['enumeration'] = enumeration
        snapshot['discovered_paths'] = len(paths)
        if len(paths) > max_objects:
            snapshot['diagnostics'].append({'reason': 'OBJECT_LIMIT', 'discovered': len(paths), 'limit': max_objects})
        for path in sorted(paths)[:max_objects]:
            reference, body = command('stat:' + path, ['stat', '-c', STAT_FORMAT, '--', path])
            row = {'id': identity(snapshot['id'], path), 'path': path, 'presence': 'UNKNOWN', 'command_id': reference}
            if body is not None:
                try:
                    row.update(parse_stat(body))
                    row['presence'] = 'PRESENT'
                except (ValueError, UnicodeError) as error:
                    snapshot['diagnostics'].append({'reason': 'STAT_PARSE_ERROR', 'command_id': reference, 'error': str(error)})
            snapshot['objects'].append(row)
            if row['presence'] != 'PRESENT':
                continue
            row['selinux'] = value('label:' + path, ['stat', '-c', '%C', '--', path])
            label = row['selinux']['value']
            if not label or not re.fullmatch(r'[^:\s]+:[^:\s]+:[^:\s]+:[^\s]+', label):
                row['selinux']['status'] = 'UNKNOWN'
            if row['kind'] in {'char', 'block'}:
                sysfs = f"/sys/dev/{row['kind']}/{row['major']}:{row['minor']}"
                row['sysfs'] = value('sysfs:' + path, ['readlink', '-f', sysfs])
                row['driver'] = value('driver:' + path, ['readlink', '-f', sysfs + '/device/driver'])
        subject('after')
        device['selinux_enforcement_after'] = value('selinux_after', ['getenforce'])
        device['boot_id_after'] = value('boot_after', ['cat', '/proc/sys/kernel/random/boot_id'])
    except TimeoutError as error:
        snapshot['diagnostics'].append({'reason': 'COLLECTION_TIMEOUT', 'error': str(error)})
    except BaseException as error:
        snapshot['diagnostics'].append({'reason': 'COLLECTION_INTERRUPTED', 'error': type(error).__name__})
        raise
    finally:
        snapshot['finished_utc'] = utc_now()
        snapshot['commands'] = transport.records
        before = snapshot['device'].get('boot_id_before', {}).get('value')
        after = snapshot['device'].get('boot_id_after', {}).get('value')
        snapshot['boot_consistency'] = 'UNKNOWN' if not before or not after else 'SAME_BOOT' if before == after else 'CHANGED'
        if snapshot['boot_consistency'] != 'SAME_BOOT':
            snapshot['diagnostics'].append({'reason': 'BOOT_' + snapshot['boot_consistency']})
        enforcement = [snapshot['device'].get('selinux_enforcement_' + phase, {}).get('value') for phase in ('before', 'after')]
        if all(enforcement) and enforcement[0] != enforcement[1]:
            snapshot['diagnostics'].append({'reason': 'SELINUX_ENFORCEMENT_CHANGED'})
        subjects = snapshot['subjects']
        if len(subjects) == 2 and all(s['status'] == 'OBSERVED' for s in subjects):
            def context(s):
                return (s['credentials'], s['selinux']['value'], {k: v['value'] for k, v in s['namespaces'].items()})
            if context(subjects[0]) != context(subjects[1]):
                snapshot['diagnostics'].append({'reason': 'COLLECTOR_CREDENTIALS_CHANGED'})
        missing_metadata = sum(o['presence'] != 'PRESENT' or o.get('selinux', {}).get('status') != 'OBSERVED'
                               for o in snapshot['objects'] + snapshot['path_ancestors'])
        policy_unknown = snapshot['device'].get('policy_sha256', {}).get('status') != 'OBSERVED'
        build_id_unknown = snapshot['device'].get('kernel_build_id', {}).get('status') != 'OBSERVED'
        snapshot['status'] = 'PARTIAL' if snapshot['diagnostics'] or missing_metadata or policy_unknown or build_id_unknown or any(s['status'] != 'OBSERVED' for s in snapshot['subjects']) else 'COLLECTED_WITHIN_SCOPE'
        snapshot['summary'] = {'objects': len(snapshot['objects']), 'present': sum(o['presence'] == 'PRESENT' for o in snapshot['objects']),
            'path_ancestors': len(snapshot['path_ancestors']),
            'objects_with_missing_metadata': missing_metadata, 'commands': len(transport.records),
            'diagnostics': len(snapshot['diagnostics']), 'status': snapshot['status']}
        write_json(output / 'snapshot.json', snapshot)
    return snapshot
