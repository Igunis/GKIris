"""Bounded, journaled ADB commands. This transport never enables root or remounts."""
from __future__ import annotations

import datetime
import hashlib
import json
import math
import os
import selectors
import shlex
import signal
import subprocess
import time
from pathlib import Path

def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


class AdbTransport:
    def __init__(self, adb, serial, output, *, timeout=10, max_bytes=1024 * 1024):
        if not serial or serial.startswith('-') or any(c.isspace() for c in serial) or '\x00' in serial:
            raise ValueError('An explicit ADB serial without whitespace is required')
        if not math.isfinite(timeout) or timeout <= 0 or type(max_bytes) is not int or max_bytes < 1:
            raise ValueError('Command timeout and byte limit must be positive')
        self.adb, self.serial = str(adb), serial
        self.output = Path(output)
        self.timeout, self.max_bytes = timeout, max_bytes
        self.records = []
        if (self.output / 'commands.jsonl').exists():
            raise ValueError('A command journal already exists in the output directory')
        (self.output / 'raw').mkdir(parents=True, exist_ok=False)

    def remote(self, key, command):
        script = shlex.join(command) if isinstance(command, list) else command
        # adb joins the remote argv into a shell command; quote the complete
        # script as the one argument to sh -c, in addition to its inner arguments.
        argv = [self.adb, '-s', self.serial, 'shell', '-T', 'sh', '-c', shlex.quote(script)]
        return self.run(key, argv)

    def run(self, key, argv):
        sequence = len(self.records)
        prefix = self.output / 'raw' / f'{sequence:05d}'
        started, start = utc_now(), time.monotonic()
        data = {'stdout': bytearray(), 'stderr': bytearray()}
        state, code, error, process, interrupted = 'OK', None, None, None, None
        reap_status = 'NOT_STARTED'
        try:
            process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, start_new_session=True)
            deadline = start + self.timeout
            with selectors.DefaultSelector() as poll:
                poll.register(process.stdout, selectors.EVENT_READ, 'stdout')
                poll.register(process.stderr, selectors.EVENT_READ, 'stderr')
                while poll.get_map():
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        state = 'TIMEOUT'
                        break
                    for entry, _ in poll.select(min(remaining, 0.2)):
                        block = os.read(entry.fileobj.fileno(), 65536)
                        if not block:
                            poll.unregister(entry.fileobj)
                            continue
                        room = self.max_bytes - len(data['stdout']) - len(data['stderr'])
                        data[entry.data].extend(block[:max(room, 0)])
                        if len(block) > room:
                            state = 'OUTPUT_LIMIT'
                            break
                    if state != 'OK':
                        break
            if state == 'OK':
                try:
                    code = process.wait(timeout=max(0.001, deadline - time.monotonic()))
                except subprocess.TimeoutExpired:
                    state = 'TIMEOUT'
        except (OSError, ValueError) as exc:
            state, error = 'TOOL_ERROR', str(exc)
        except BaseException as exc:
            state, error, interrupted = 'INTERRUPTED', type(exc).__name__, exc
        finally:
            if process is not None:
                # Kill this invocation's process group on timeout/output limit,
                # including children holding a pipe open after the leader exited.
                if state != 'OK':
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                try:
                    code = process.wait(timeout=2)
                    reap_status = 'REAPED'
                except subprocess.TimeoutExpired:
                    reap_status = 'UNCONFIRMED'
                    error = (error + '; ' if error else '') + 'Process did not exit within 2 seconds after termination'
                process.stdout.close()
                process.stderr.close()
        if state == 'OK' and code != 0:
            state = 'COMMAND_FAILED'
        record = {'id': f'command-{sequence:05d}', 'key': key, 'argv': argv,
                  'started_utc': started, 'finished_utc': utc_now(),
                  'elapsed_seconds': round(time.monotonic() - start, 6),
                  'status': state, 'exit_code': code, 'error': error,
                  'reap_status': reap_status,
                  'timeout_seconds': self.timeout, 'max_bytes': self.max_bytes}
        for stream, body in data.items():
            path = prefix.with_suffix('.' + stream)
            path.write_bytes(body)
            record[stream] = {'path': str(path.relative_to(self.output)), 'size': len(body),
                              'sha256': hashlib.sha256(body).hexdigest()}
        self.records.append(record)
        with (self.output / 'commands.jsonl').open('a', encoding='utf-8') as journal:
            journal.write(json.dumps(record, ensure_ascii=False, separators=(',', ':')) + '\n')
            journal.flush()
            os.fsync(journal.fileno())
        if interrupted is not None:
            raise interrupted
        return record, bytes(data['stdout'])
