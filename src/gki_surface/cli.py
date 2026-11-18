from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .analysis import Analyzer
from .ast_run import read_ast_build
from .build import extract_ast, import_build
from .config import Config
from .model import read_json, write_json
from .source import index_tree
from .syscalls import attach_created_interfaces, syscall_inventory


def main(argv=None):
    parser = argparse.ArgumentParser(prog="gki-surface", description="GKI interface evidence: build inventory, static analysis and device observations")
    sub = parser.add_subparsers(dest="command", required=True)
    index = sub.add_parser("index", help="Index the whole source, including inactive branches")
    index.add_argument("--source", type=Path, required=True)
    index.add_argument("--output", type=Path, required=True)
    index.add_argument("--workers", type=int, default=1,
                       help="Source parser processes (default: 1 to limit CPU use)")
    index.add_argument("--cache", type=Path, help="Resumable cache of parsed source files")
    build = sub.add_parser("build-import", help="Import config, compilation database and artifacts")
    build.add_argument("--source", type=Path, required=True)
    build.add_argument("--config", type=Path, required=True)
    build.add_argument("--config-kind", choices=["final", "fragment"], default="final")
    build.add_argument("--compdb", type=Path)
    build.add_argument("--artifact", type=Path, action="append", default=[])
    build.add_argument("--target", default="//common:kernel_aarch64")
    build.add_argument("--output", type=Path, required=True)
    inventory = sub.add_parser("inventory", help="Inventory compilation units and provided module/artifact packages")
    inventory.add_argument("--build", type=Path, required=True)
    inventory.add_argument("--artifact-dir", type=Path, action="append", default=[])
    inventory.add_argument("--origin", choices=["GKI", "VENDOR", "OTHER", "UNKNOWN"], default="UNKNOWN")
    inventory.add_argument("--output", type=Path, required=True)
    inventory_link = sub.add_parser("inventory-link", help="Join build membership, module ELF/BTF, and optional built-in symbol evidence")
    inventory_link.add_argument("--build", type=Path, required=True)
    inventory_link.add_argument("--inventory", type=Path, required=True)
    inventory_link.add_argument("--analysis", type=Path, required=True)
    inventory_link.add_argument("--build-evidence", type=Path,
                                help="Recorded successful build invocation and matching input/artifact hashes")
    inventory_link.add_argument("--output", type=Path, required=True)
    syscall_link = sub.add_parser("syscall-link", help="Verify preprocessed arm64 syscall slots against vmlinux and System.map")
    syscall_link.add_argument("--build", type=Path, required=True)
    syscall_link.add_argument("--native-evidence", type=Path, required=True)
    syscall_link.add_argument("--compat-evidence", type=Path, required=True)
    syscall_link.add_argument("--analysis", type=Path)
    syscall_link.add_argument("--output", type=Path, required=True)
    collect = sub.add_parser("collect", help="Collect read-only /dev metadata and sampled ADB credentials")
    collect.add_argument("--serial", required=True, help="Explicit adb device/emulator serial")
    collect.add_argument("--adb", default="adb")
    collect.add_argument("--output-dir", type=Path, required=True, help="New snapshot directory")
    collect.add_argument("--root", action="append", help="Selected /dev root; repeat for nested mounts (default: /dev)")
    collect.add_argument("--timeout", type=float, default=10, help="Per-command timeout in seconds")
    collect.add_argument("--duration", type=float, default=300, help="Overall collection timeout in seconds")
    collect.add_argument("--max-bytes", type=int, default=1024 * 1024, help="Maximum combined stdout/stderr per command")
    collect.add_argument("--max-objects", type=int, default=2000)
    probe_build = sub.add_parser("probe-build", help="Build the bounded C probe with a selected host or Android NDK compiler")
    probe_build.add_argument("--cc", required=True, help="Compiler executable; use an Android NDK target compiler for a device")
    probe_build.add_argument("--output", type=Path, required=True)
    probe_run = sub.add_parser("probe-run", help="Execute selected probes in the actual ADB shell context")
    probe_run.add_argument("--snapshot", type=Path, required=True)
    probe_run.add_argument("--catalog", type=Path, required=True)
    probe_run.add_argument("--prediction", type=Path, required=True,
                           help="Pre-run prediction file; its hash is frozen in run.json")
    probe_run.add_argument("--runner", type=Path, required=True)
    probe_run.add_argument("--build", type=Path, help="Build record containing the vmlinux SHA-256")
    probe_run.add_argument("--vmlinux", type=Path, help="The exact vmlinux artifact recorded by --build")
    probe_run.add_argument("--serial", required=True)
    probe_run.add_argument("--adb", default="adb")
    probe_run.add_argument("--output-dir", type=Path, required=True)
    probe_run.add_argument("--allow-unverified-build", action="store_true",
                           help="Run while the build-to-device match remains UNKNOWN; never marks it matched")
    probe_run.add_argument("--confirm-precondition", action="append", default=[], metavar="PROBE_ID",
                           help="Attest that the named probe's declared preconditions hold; repeat per probe")
    probe_run.add_argument("--accept-state-change", action="append", default=[], metavar="PROBE_ID",
                           help="Accept declared state changes for the named probe")
    probe_predict = sub.add_parser("probe-predict", help="Freeze conservative direct-open predictions before execution")
    probe_predict.add_argument("--catalog", type=Path, required=True)
    probe_predict.add_argument("--snapshot", type=Path, required=True)
    probe_predict.add_argument("--output", type=Path, required=True)
    probe_report = sub.add_parser("probe-report", help="Join probe evidence into JSON, CSV and static HTML")
    probe_report.add_argument("--catalog", type=Path, required=True)
    probe_report.add_argument("--snapshot", type=Path, required=True)
    probe_report.add_argument("--run", type=Path, required=True)
    probe_report.add_argument("--analysis", type=Path)
    probe_report.add_argument("--build", type=Path)
    probe_report.add_argument("--vmlinux", type=Path)
    probe_report.add_argument("--linkage", type=Path)
    probe_report.add_argument("--syscall-link", type=Path)
    probe_report.add_argument("--prediction", type=Path)
    probe_report.add_argument("--output-dir", type=Path, required=True)
    ast = sub.add_parser("ast", help="Replay sanitized Clang commands and summarize ASTs")
    ast.add_argument("--build", type=Path, required=True)
    ast.add_argument("--output-dir", type=Path, required=True)
    ast.add_argument("--file", action="append")
    ast.add_argument("--compiler")
    ast.add_argument("--timeout", type=int, default=180)
    ast.add_argument("--evidence", type=Path, action="append", default=[],
                     help="Reference an existing local evidence file in run-record.json")
    ast.add_argument("--compress-ast", action="store_true",
                     help="Losslessly compress temporary AST JSON to reduce disk I/O")
    merge = sub.add_parser("ast-merge", help="Validate and merge complete v2 AST runs without executing Clang")
    merge.add_argument("--build", type=Path, required=True)
    merge.add_argument("--run", type=Path, action="append", required=True)
    merge.add_argument("--provenance", type=Path, required=True)
    merge.add_argument("--output-dir", type=Path, required=True)
    analyze = sub.add_parser("analyze")
    analyze.add_argument("--index", type=Path, required=True)
    analyze.add_argument("--build", type=Path, required=True)
    analyze.add_argument("--ast", type=Path)
    analyze.add_argument("--output", type=Path, required=True)
    analyze.add_argument("--registration-call-budget", type=int, default=4096,
                         help="Maximum discovered graph states per registration call (default: 4096)")
    analyze.add_argument("--registration-total-budget", type=int, default=100000,
                         help="Maximum discovered registration states overall (default: 100000)")
    explain = sub.add_parser("explain")
    explain.add_argument("--analysis", type=Path, required=True)
    explain.add_argument("--id")
    explain.add_argument("--handler")
    summary = sub.add_parser("summary")
    summary.add_argument("--analysis", type=Path, required=True)
    report = sub.add_parser("report")
    report.add_argument("--analysis", type=Path, required=True)
    report.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "index":
            if not 1 <= args.workers <= 16:
                parser.error("--workers must be between 1 and 16")
            result = index_tree(args.source, lambda n, o: print(f"Scanned {n} files; {o} objects", file=sys.stderr, flush=True), args.workers, args.cache)
            write_json(args.output, result)
            print(f"Indexed {len(result['files'])} files, {len(result['objects'])} objects")
            failures = sum(row["status"] in {"READ_ERROR", "PARSE_ERROR"} for row in result["files"])
            if failures:
                print(f"Incomplete index: {failures} files failed; see per-file errors in {args.output}", file=sys.stderr)
                return 2
        elif args.command == "build-import":
            result = import_build(args.source, args.config, args.compdb, args.artifact, args.target, args.config_kind)
            write_json(args.output, result)
            print(f"Imported {len(result['commands'])} translation units; {result['build_status']}")
        elif args.command == "inventory":
            from .inventory import inventory
            result = inventory(read_json(args.build, "build"), args.artifact_dir, origin=args.origin)
            write_json(args.output, result)
            print(json.dumps(result["summary"], ensure_ascii=False))
            return 0 if result["summary"]["valid"] else 2
        elif args.command == "inventory-link":
            from .linkage import link_inventory
            result = link_inventory(args.build, args.inventory, args.analysis, args.build_evidence)
            write_json(args.output, result)
            print(json.dumps(result["summary"], ensure_ascii=False))
        elif args.command == "syscall-link":
            from .syscall_link import verify_syscall_link
            result = verify_syscall_link(args.build, args.native_evidence,
                                         args.compat_evidence, args.analysis)
            write_json(args.output, result)
            print(json.dumps(result["summary"], ensure_ascii=False))
        elif args.command == "collect":
            from .device import collect_device
            result = collect_device(args.adb, args.serial, args.output_dir, roots=args.root or ('/dev',),
                                    timeout=args.timeout, duration=args.duration,
                                    max_bytes=args.max_bytes, max_objects=args.max_objects)
            print(json.dumps(result['summary'], ensure_ascii=False))
            return 0 if result['status'] == 'COLLECTED_WITHIN_SCOPE' else 2
        elif args.command == "probe-build":
            from .probe import build_runner
            print(json.dumps(build_runner(args.cc, args.output), ensure_ascii=False, indent=2))
        elif args.command == "probe-run":
            from .probe import run_shell_probes
            result = run_shell_probes(args.snapshot, args.catalog, args.prediction, args.runner, args.output_dir,
                                      adb=args.adb, serial=args.serial,
                                      allow_unverified_build=args.allow_unverified_build,
                                      build_path=args.build, vmlinux_path=args.vmlinux,
                                      confirmed_preconditions=args.confirm_precondition,
                                      accepted_state_changes=args.accept_state_change)
            print(json.dumps({"status": result["status"], "summary": result["summary"],
                              "build_match": result["build_match"]}, ensure_ascii=False))
            return 0 if result["status"] == "COMPLETE" else 2
        elif args.command == "probe-predict":
            from .prediction import write_prediction
            result = write_prediction(args.catalog, args.snapshot, args.output)
            print(json.dumps(result["summary"], ensure_ascii=False))
        elif args.command == "probe-report":
            from .probe_report import write_report
            result = write_report(args.catalog, args.snapshot, args.run, args.output_dir,
                                  analysis_path=args.analysis, prediction_path=args.prediction,
                                  build_path=args.build, vmlinux_path=args.vmlinux,
                                  linkage_path=args.linkage, syscall_link_path=args.syscall_link)
            print(json.dumps(result["summary"], ensure_ascii=False))
            return 0 if result["run_status"] == "COMPLETE" else 2
        elif args.command == "ast":
            build_data, build_input = read_ast_build(args.build, output=args.output_dir,
                                                    timeout=args.timeout, evidence=args.evidence)
            result = extract_ast(build_data, args.output_dir, args.file, args.compiler, args.timeout,
                                 lambda n, total, r: print(f"{n}/{total} {r['file']}: {r['status']}", flush=True),
                                 build_input=build_input, evidence=args.evidence,
                                 compress_ast=args.compress_ast)
            if any(e["status"] != "OK" for e in result["entries"]):
                return 2
        elif args.command == "ast-merge":
            from .ast_merge import merge_ast
            result = merge_ast(args.build, args.run, args.provenance, args.output_dir)
            print(json.dumps({key: result[key] for key in
                              ("validation_status", "counts", "all_build_commands_ok", "excluded_count")},
                             ensure_ascii=False))
            return 0 if result["all_build_commands_ok"] else 1
        elif args.command == "analyze":
            print("Reading source and build evidence", file=sys.stderr, flush=True)
            index_data, build_data = read_json(args.index, "index"), read_json(args.build, "build")
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with Analyzer(index_data, build_data, args.ast, ast_cache_dir=args.output.parent,
                          registration_call_budget=args.registration_call_budget,
                          registration_total_budget=args.registration_total_budget) as analyzer:
                result = analyzer.run(lambda message: print(message, file=sys.stderr, flush=True))
            result["syscalls"] = syscall_inventory(Path(index_data["source_root"]), Config(build_data["config"]["values"], build_data["config"]["kind"] == "final"), index_data)
            attach_created_interfaces(result["syscalls"], result["interfaces"])
            result["summary"]["syscalls"] = len(result["syscalls"])
            write_json(args.output, result)
            print(json.dumps(result["summary"], ensure_ascii=False, indent=2))
        elif args.command == "explain":
            if not args.id and not args.handler:
                parser.error("explain requires --id or --handler")
            result = read_json(args.analysis, "analysis")
            matches = [i for i in result["interfaces"] + result.get("syscalls", []) if
                       (args.id and i["id"] == args.id) or (args.handler and i.get("handler", i.get("handler_expression")) == args.handler)]
            print(json.dumps(matches, ensure_ascii=False, indent=2))
            return 0 if matches else 1
        elif args.command == "report":
            from .report import markdown
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(markdown(read_json(args.analysis, "analysis")), encoding="utf-8")
        else:
            print(json.dumps(read_json(args.analysis, "analysis")["summary"], ensure_ascii=False, indent=2))
        return 0
    except (ValueError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
