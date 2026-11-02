#!/usr/bin/env bash
# Small fixture only. Invoke with bash; no installation, compilation or AST replay.
set -euo pipefail
PROJECT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
: "${PYTHON:?Set PYTHON to an existing Python/venv executable}"
: "${OUT:?Set OUT to a new absolute output directory}"
[[ "$OUT" = /* ]] || { printf 'OUT must be an absolute WSL path\n' >&2; exit 2; }
[[ ! -e "$OUT" ]] || { printf 'Refusing existing output: %s\n' "$OUT" >&2; exit 2; }
mkdir -p -- "$(dirname -- "$OUT")"
mkdir -- "$OUT"
mkdir -- "$OUT/logs" "$OUT/input" "$OUT/configs"
cd -- "$PROJECT"
export PYTHONPATH="$PROJECT/src" PYTHONDONTWRITEBYTECODE=1 PYTHONUTF8=1
cp -- tests/fixtures/mini/* "$OUT/input/"
cp -- "$OUT/input/final.config" "$OUT/configs/base.config"
grep -qx '# CONFIG_DISABLED is not set' "$OUT/configs/base.config"
grep -qx '# CONFIG_EXTRA is not set' "$OUT/configs/base.config"
sed 's/^# CONFIG_DISABLED is not set$/CONFIG_DISABLED=y/' "$OUT/configs/base.config" > "$OUT/configs/file_on.config"
sed 's/^# CONFIG_EXTRA is not set$/CONFIG_EXTRA=y/' "$OUT/configs/base.config" > "$OUT/configs/callback_on.config"

run() {
    local label=$1 code
    shift
    printf '%s\0' "$@" > "$OUT/logs/$label.argv.bin"
    printf '%q ' "$@" > "$OUT/logs/$label.command.sh"
    printf '\n' >> "$OUT/logs/$label.command.sh"
    printf '%s\n' "$PWD" > "$OUT/logs/$label.cwd.txt"
    set +e
    "$@" > "$OUT/logs/$label.stdout.log" 2> "$OUT/logs/$label.stderr.log"
    code=$?
    set -e
    printf '%s\n' "$code" > "$OUT/logs/$label.exit.txt"
    printf '%s: exit %s\n' "$label" "$code"
    if [[ "$code" != 0 ]]; then cat "$OUT/logs/$label.stderr.log" >&2; exit "$code"; fi
}
cli() { local label=$1; shift; run "$label" "$PYTHON" -B -m gki_surface.cli "$@"; }
run environment "$PYTHON" -B -c 'import sys,json,os,importlib.metadata as m,gki_surface.source as s; print(json.dumps(dict(python=sys.version,executable=sys.executable,versions={n:m.version(n) for n in ("tree-sitter","tree-sitter-c","ijson")},imported=s.__file__,cwd=os.getcwd(),environment={k:os.environ.get(k) for k in ("PYTHONPATH","PYTHONDONTWRITEBYTECODE","PYTHONUTF8")})))'
cli index index --source "$OUT/input" --workers 1 --output "$OUT/index.json"
for case in base file_on callback_on; do
    mkdir -- "$OUT/$case"
    cli "$case-build" build-import --source "$OUT/input" --config "$OUT/configs/$case.config" --config-kind final --target sky-mini-demo --output "$OUT/$case/build.json"
    cli "$case-analyze" analyze --index "$OUT/index.json" --build "$OUT/$case/build.json" --output "$OUT/$case/analysis.json"
    cli "$case-summary" summary --analysis "$OUT/$case/analysis.json"
    handler=disabled_ioctl
    if [[ "$case" = callback_on ]]; then handler=live_ioctl; fi
    cli "$case-explain" explain --analysis "$OUT/$case/analysis.json" --handler "$handler"
    cli "$case-report" report --analysis "$OUT/$case/analysis.json" --output "$OUT/$case/report.md"
done
run verify "$PYTHON" -B - "$OUT" "$PROJECT" <<'PY'
import hashlib,json,sys
from pathlib import Path
out,project=map(Path,sys.argv[1:])
read=lambda p:json.loads(p.read_text(encoding='utf-8'))
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
docs={c:read(out/c/'analysis.json') for c in ('base','file_on','callback_on')}
items={c:{i['id']:i for i in d['interfaces']} for c,d in docs.items()}
for c,d in docs.items():
    assert len(items[c])==len(d['interfaces'])==21,(c,'candidate count/duplicate IDs')
    assert items[c].keys()==items['base'].keys(),(c,'candidate IDs')
    assert d['build_status']=='BUILD_NOT_VERIFIED'
    assert read(out/c/'build.json')['config']['kind']=='final'
    assert d['syscalls']==[], 'Mini fixture has no real ABI tables'
disabled=next(i['id'] for i in items['base'].values() if i['handler']=='disabled_ioctl')
targets=[i['id'] for i in items['base'].values() if i['object']=='demo_fops' and i['operation']=='compat_ioctl']
assert len(targets)==2
for c,state,registration in [('base','EXCLUDED','INTERFACE_EXCLUDED'),('file_on','SELECTED','CONDITIONAL')]:
    i=items[c][disabled]
    assert (i['handler'],i['binding_state'],i['build']['state'],i['registration_state'])==('disabled_ioctl','SOURCE_CANDIDATE',state,registration)
for key in items['base']:
    if key!=disabled: assert items['base'][key]==items['file_on'][key],('file_on unexpected change',key)
    if key not in targets: assert items['base'][key]==items['callback_on'][key],('callback_on unexpected change',key)
for key in targets:
    a,b=items['base'][key],items['callback_on'][key]
    assert a['handler']==b['handler']
    assert a['build']['state']==b['build']['state']=='SELECTED'
    want=('EXCLUDED_BY_CONFIG','SOURCE_CANDIDATE') if a['handler']=='live_ioctl' else ('NULL','EXCLUDED_BY_CONFIG')
    assert (a['binding_state'],b['binding_state'])==want,(key,'branch transition')
base=(out/'configs/base.config').read_text().splitlines()
for c,symbol in [('file_on','CONFIG_DISABLED'),('callback_on','CONFIG_EXTRA')]:
    changed=(out/'configs'/f'{c}.config').read_text().splitlines()
    assert len(base)==len(changed)
    assert [(a,b) for a,b in zip(base,changed) if a!=b]==[(f'# {symbol} is not set',f'{symbol}=y')]
source=project/'tests/fixtures/mini'
assert sorted(p.name for p in source.iterdir())==sorted(p.name for p in (out/'input').iterdir())
assert all(sha(p)==sha(out/'input'/p.name) for p in source.iterdir())
fields=lambda i:{k:i[k] for k in ('id','object','operation','handler','binding_state','registration_state','build')}
print(json.dumps(dict(result='PASS',candidates={c:len(v) for c,v in items.items()},
    identical_other_candidates=dict(file_on=20,callback_on=19),
    targets={c:[fields(v[k]) for k in [disabled,*targets]] for c,v in items.items()},
    summaries={c:d['summary'] for c,d in docs.items()},input_unchanged=True,
    config_policy='Fixture-only final assumption; absent symbols n; not a real kernel final .config',
    build_status='BUILD_NOT_VERIFIED',index_sha256=sha(out/'index.json')),ensure_ascii=False,indent=2))
PY
cp -- "$OUT/logs/verify.stdout.log" "$OUT/verification.json"
printf 'Demo verified. Read %s/verification.json and each report.md\n' "$OUT"
