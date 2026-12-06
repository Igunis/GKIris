from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .analysis import Analyzer
from .ast_run import read_ast_build
from .build import extract_ast, import_build
from .config import Config
from .model import read_json, require_separate_output, write_json
from .source import index_tree
from .multi_root import combine_components, component_for, verify_source_copy
from .syscalls import attach_created_interfaces, syscall_inventory


def main(argv=None):
    parser = argparse.ArgumentParser(prog="gkiris", description="GKIris: Android kernel interface evidence analyzer")
    sub = parser.add_subparsers(dest="command", required=True)
    index = sub.add_parser("index", help="Index the whole source, including inactive branches")
    index.add_argument("--source", type=Path, required=True)
    index.add_argument("--output", type=Path, required=True)
    index.add_argument("--workers", type=int, default=4,
                       help="Source parser processes (default: 4)")
    index.add_argument("--cache", type=Path, help="Resumable cache of parsed source files")
    build = sub.add_parser("build-import", help="Import config, compilation database and artifacts")
    build.add_argument("--source", type=Path, required=True)
    build.add_argument("--config", type=Path, required=True)
    build.add_argument("--config-kind", choices=["final", "fragment"], default="final")
    build.add_argument("--compdb", type=Path)
    build.add_argument("--source-alias", type=Path, action="append", default=[],
                       help="Original source tree named by cached commands; files must hash-match --source")
    build.add_argument("--artifact", type=Path, action="append", default=[])
    build.add_argument("--artifact-role", nargs=2, action="append", default=[],
                       metavar=("ROLE", "PATH"), help="Name a supplied artifact's role in this component")
    build.add_argument("--target", default="//common:kernel_aarch64")
    build.add_argument("--output", type=Path, required=True)
    auto_build = sub.add_parser(
        "build-auto-import", help="Discover OEM .cmd, config, module metadata and kernel artifacts")
    auto_build.add_argument("--source", type=Path, required=True)
    auto_build.add_argument("--build-dir", type=Path, action="append", required=True)
    auto_build.add_argument("--config", type=Path,
                            help="Final config; auto-selected only when exactly one .config exists")
    auto_build.add_argument("--config-kind", choices=["final", "fragment"], default="final")
    auto_build.add_argument("--compdb", type=Path,
                            help="Compilation database; otherwise discover one or convert Kbuild .cmd files")
    auto_build.add_argument("--target", default="oem-kernel")
    auto_build.add_argument("--origin", choices=["GKI", "VENDOR", "OTHER", "UNKNOWN"],
                            default="VENDOR")
    auto_build.add_argument("--output-dir", type=Path, required=True)
    config_list = sub.add_parser("config-list", help="List arm64 defconfigs and vendor board fragments")
    config_list.add_argument("--source", type=Path, required=True)
    config_analyze = sub.add_parser("config-analyze", help="Generate a board/defconfig Kconfig result and analyze sources without compiling the kernel")
    config_analyze.add_argument("--source", type=Path, required=True)
    config_analyze.add_argument("--output-dir", type=Path, required=True)
    config_analyze.add_argument("--arch", choices=["arm64"], default="arm64")
    config_analyze.add_argument("--board", help="Board name under arch/ARCH/configs/vendor (or board defconfig)")
    config_analyze.add_argument("--variant", choices=["gki", "consolidate"], default="gki")
    config_analyze.add_argument("--defconfig", help="Defconfig target under arch/ARCH/configs (default: gki_defconfig)")
    config_analyze.add_argument("--fragment", type=Path, action="append", default=[],
                                help="Additional config fragment; repeat in merge order")
    config_analyze.add_argument("--index", type=Path, help="Reuse an existing full-source index")
    config_analyze.add_argument("--component", nargs=2, action="append", default=[],
                                metavar=("NAME", "SOURCE"), help="External source component, e.g. modules")
    config_analyze.add_argument("--component-index", nargs=2, action="append", default=[],
                                metavar=("NAME", "INDEX"), help="Reuse an external component's index")
    config_analyze.add_argument("--allow-fragment-fallback", action="store_true",
                                help="Analyze an incomplete fragment if Kconfig generation fails")
    config_analyze.add_argument("--no-make", action="store_true",
                                help="Merge defconfig/fragments without Kconfig; missing symbols stay unknown")
    config_analyze.add_argument("--config-timeout", type=int, default=600)
    combine = sub.add_parser("combine", help="Join separately indexed kernel source components")
    combine.add_argument("--component", nargs=3, action="append", required=True,
                         metavar=("NAME", "INDEX", "BUILD"),
                         help="Component name, index JSON, and matching build JSON; first is the base kernel")
    combine.add_argument("--index-output", type=Path, required=True)
    combine.add_argument("--build-output", type=Path, required=True)
    verify_copy = sub.add_parser("verify-source-copy", help="Hash-check a cached build's source copy against an index")
    verify_copy.add_argument("--index", type=Path, required=True)
    verify_copy.add_argument("--alternate-root", type=Path, required=True)
    verify_copy.add_argument("--output", type=Path, required=True)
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
    syscall_link.add_argument("--analysis-output", type=Path,
                              help="Write a separate analysis JSON with verified syscall table links")
    analysis_enrich = sub.add_parser("analysis-enrich", help="Add grouped view and matching build, syscall or device evidence")
    analysis_enrich.add_argument("--analysis", type=Path, required=True)
    analysis_enrich.add_argument("--syscall-link", type=Path)
    analysis_enrich.add_argument("--linkage", type=Path,
                                 help="Inventory linkage for this exact analysis and build")
    analysis_enrich.add_argument("--path-alias", nargs=2, type=Path, action="append", default=[],
                                 metavar=("OLD_ROOT", "CURRENT_ROOT"),
                                 help="Hash-check relocated source and ELF paths under a new root")
    analysis_enrich.add_argument("--probe-report", type=Path,
                                 help="Completed ADB probe report for this exact analysis")
    analysis_enrich.add_argument("--probe-run", type=Path,
                                 help="Original run.json and raw outputs used by --probe-report")
    analysis_enrich.add_argument("--output", type=Path, required=True)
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
    ast.add_argument("--plan", type=Path,
                     help="Run only translation units selected by ast-fallback-plan")
    ast.add_argument("--compiler")
    ast.add_argument("--timeout", type=int, default=180)
    ast.add_argument("--evidence", type=Path, action="append", default=[],
                     help="Reference an existing local evidence file in run-record.json")
    ast.add_argument("--compress-ast", action="store_true",
                     help="Losslessly compress temporary AST JSON to reduce disk I/O")
    fallback_plan = sub.add_parser(
        "ast-fallback-plan", help="Select only translation units affected by unresolved source facts")
    fallback_plan.add_argument("--index", type=Path, required=True)
    fallback_plan.add_argument("--build", type=Path, required=True)
    fallback_plan.add_argument("--output", type=Path, required=True)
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
    analyze.add_argument("--index-mode", choices=["auto", "memory", "disk"], default="auto",
                         help="Load large call/assignment facts through a SQLite sidecar (default: auto)")
    analyze.add_argument("--index-cache", type=Path,
                         help="Disk index sidecar path (default: beside --output)")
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
    analysis_store = sub.add_parser(
        "analysis-store", help="Incrementally upsert candidates, endpoints and ioctl commands into SQLite")
    analysis_store.add_argument("--analysis", type=Path, required=True)
    analysis_store.add_argument("--output", type=Path, required=True)
    analysis_store.add_argument("--jsonl", type=Path,
                                help="Also write a streaming line-delimited export")
    report = sub.add_parser("report")
    report.add_argument("--analysis", type=Path, required=True)
    report.add_argument("--output", type=Path, required=True)
    schema_upgrade = sub.add_parser(
        "schema-upgrade", help="Convert a compatible legacy JSON document to the current schema")
    schema_upgrade.add_argument("--input", type=Path, required=True)
    schema_upgrade.add_argument("--output", type=Path, required=True)
    clean_plan = sub.add_parser(
        "output-clean-plan", help="Record exact output targets before deleting anything")
    clean_plan.add_argument("--root", type=Path, required=True)
    clean_plan.add_argument("--target", type=Path, action="append", required=True)
    clean_plan.add_argument("--output", type=Path, required=True)
    clean = sub.add_parser(
        "output-clean", help="Delete an unchanged set of targets from a cleanup plan")
    clean.add_argument("--plan", type=Path, required=True)
    clean.add_argument("--apply", action="store_true",
                       help="Required acknowledgement that deletion is permanent")
    evidence_audit = sub.add_parser(
        "evidence-audit", help="Recheck source, build and binary evidence against current files")
    evidence_audit.add_argument("--analysis", type=Path, required=True)
    evidence_audit.add_argument("--build", type=Path)
    evidence_audit.add_argument("--inventory", type=Path)
    evidence_audit.add_argument("--linkage", type=Path)
    evidence_audit.add_argument("--syscall-link", type=Path)
    evidence_audit.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "index":
            if not 1 <= args.workers <= 16:
                parser.error("--workers must be between 1 and 16")
            require_separate_output(args.output, files=[args.cache], directories=[args.source])
            cache_stats = {}
            result = index_tree(args.source, lambda n, o: print(f"Scanned {n} files; {o} objects", file=sys.stderr, flush=True), args.workers, args.cache, cache_stats)
            write_json(args.output, result)
            print(f"Indexed {len(result['files'])} files, {len(result['objects'])} objects")
            if args.cache:
                print("Parse cache: " + json.dumps(cache_stats, ensure_ascii=False), file=sys.stderr)
            failures = sum(row["status"] in {"READ_ERROR", "PARSE_ERROR"} for row in result["files"])
            if failures:
                print(f"Incomplete index: {failures} files failed; see per-file errors in {args.output}", file=sys.stderr)
                return 2
        elif args.command == "build-import":
            require_separate_output(
                args.output,
                files=[args.config, args.compdb, *args.artifact,
                       *(Path(path) for _, path in args.artifact_role)],
                directories=[args.source, *args.source_alias])
            result = import_build(args.source, args.config, args.compdb, args.artifact, args.target,
                                  args.config_kind, artifact_roles=[(role, Path(path)) for role, path in args.artifact_role],
                                  source_aliases=args.source_alias)
            write_json(args.output, result)
            print(f"Imported {len(result['commands'])} translation units; {result['build_status']}")
        elif args.command == "build-auto-import":
            from .build_discovery import auto_import
            require_separate_output(args.output_dir,
                files=[args.config, args.compdb], directories=[args.source, *args.build_dir])
            result = auto_import(args.source, args.build_dir, args.output_dir,
                                 config=args.config, compdb=args.compdb,
                                 config_kind=args.config_kind, target=args.target,
                                 origin=args.origin)
            print(json.dumps(result["summary"], ensure_ascii=False))
        elif args.command == "config-list":
            from .config_workflow import list_configs
            print(json.dumps(list_configs(args.source), ensure_ascii=False, indent=2))
        elif args.command == "config-analyze":
            from .config_workflow import resolve_config, run_config_analysis
            if args.config_timeout < 1:
                parser.error("--config-timeout must be positive")
            require_separate_output(
                args.output_dir,
                directories=[args.source, *(Path(source) for _, source in args.component)])
            plan = resolve_config(args.source, args.arch, args.board, args.defconfig,
                                  args.variant, args.fragment)
            component_indexes = {}
            for name, path in args.component_index:
                if name in component_indexes:
                    raise ValueError(f"Duplicate component index: {name}")
                component_indexes[name] = Path(path)
            result = run_config_analysis(plan, args.output_dir, index=args.index,
                                         timeout=args.config_timeout,
                                         allow_fragment_fallback=args.allow_fragment_fallback,
                                         no_make=args.no_make,
                                         components=[(name, Path(source)) for name, source in args.component],
                                         component_indexes=component_indexes)
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif args.command == "combine":
            inputs = [Path(path) for _, path, evidence in args.component] + [
                Path(evidence) for _, path, evidence in args.component]
            require_separate_output(args.index_output, files=[*inputs, args.build_output])
            require_separate_output(args.build_output, files=[*inputs, args.index_output])
            parts = [(name, read_json(path, "index"), read_json(evidence, "build"))
                     for name, path, evidence in args.component]
            combined_index, combined_build = combine_components(parts)
            if args.index_output.resolve() == args.build_output.resolve():
                raise ValueError("Index and build outputs must be different files")
            write_json(args.index_output, combined_index)
            write_json(args.build_output, combined_build)
            print(f"Combined {len(parts)} components, {len(combined_index['files'])} files")
        elif args.command == "verify-source-copy":
            require_separate_output(args.output, files=[args.index], directories=[args.alternate_root])
            result = verify_source_copy(read_json(args.index, "index"), args.alternate_root)
            write_json(args.output, result)
            print(json.dumps(result["counts"], ensure_ascii=False))
            return 0 if result["valid"] else 2
        elif args.command == "inventory":
            from .inventory import inventory
            require_separate_output(args.output, files=[args.build], directories=args.artifact_dir)
            result = inventory(read_json(args.build, "build"), args.artifact_dir, origin=args.origin)
            write_json(args.output, result)
            print(json.dumps(result["summary"], ensure_ascii=False))
            return 0 if result["summary"]["valid"] else 2
        elif args.command == "inventory-link":
            from .linkage import link_inventory
            require_separate_output(args.output, files=[args.build, args.inventory,
                                                        args.analysis, args.build_evidence])
            result = link_inventory(args.build, args.inventory, args.analysis, args.build_evidence)
            write_json(args.output, result)
            print(json.dumps(result["summary"], ensure_ascii=False))
        elif args.command == "syscall-link":
            syscall_inputs = [args.build, args.native_evidence, args.compat_evidence, args.analysis]
            require_separate_output(args.output, files=syscall_inputs)
            if args.analysis_output and not args.analysis:
                raise ValueError("--analysis-output requires --analysis and a separate output path")
            if args.analysis_output:
                require_separate_output(args.analysis_output,
                                        files=[*syscall_inputs, args.output])
            from .syscall_link import verify_syscall_link
            result = verify_syscall_link(args.build, args.native_evidence,
                                         args.compat_evidence, args.analysis)
            write_json(args.output, result)
            if args.analysis_output:
                from .syscall_attach import attach_syscall_link
                analysis_data = read_json(args.analysis, "analysis")
                write_json(args.analysis_output, attach_syscall_link(
                    analysis_data, args.analysis, result, args.output))
            print(json.dumps(result["summary"], ensure_ascii=False))
        elif args.command == "analysis-enrich":
            if bool(args.probe_report) != bool(args.probe_run):
                raise ValueError("--probe-report and --probe-run must be supplied together")
            if args.path_alias and not args.linkage:
                raise ValueError("--path-alias requires --linkage")
            inputs = [path for path in (args.analysis, args.syscall_link, args.linkage,
                                         args.probe_report, args.probe_run) if path is not None]
            require_separate_output(args.output, files=inputs)
            from .result_view import enrich_analysis
            analysis_data = read_json(args.analysis, "analysis")
            if args.syscall_link:
                from .syscall_attach import attach_syscall_link
                analysis_data = attach_syscall_link(analysis_data, args.analysis,
                    read_json(args.syscall_link, "syscall-link"), args.syscall_link)
            if args.linkage or args.probe_report:
                from .evidence_attach import attach_linkage, attach_probe_report
                if args.linkage:
                    analysis_data = attach_linkage(analysis_data, args.analysis,
                        read_json(args.linkage, "linkage"), args.linkage,
                        path_aliases=args.path_alias)
                if args.probe_report:
                    analysis_data = attach_probe_report(analysis_data, args.analysis,
                        read_json(args.probe_report, "probe_report"), args.probe_report,
                        args.probe_run)
            analysis_data = enrich_analysis(analysis_data)
            write_json(args.output, analysis_data)
            print(json.dumps({"interfaces": len(analysis_data["interfaces"]),
                              "interface_groups": len(analysis_data["interface_groups"]),
                              "syscall_link_states": analysis_data["summary"].get("syscall_link_states"),
                              "compiled_evidence_states": analysis_data["summary"].get("compiled_evidence_states"),
                              "runtime_observation_states": analysis_data["summary"].get("runtime_observation_states")},
                             ensure_ascii=False))
        elif args.command == "collect":
            from .device import collect_device
            result = collect_device(args.adb, args.serial, args.output_dir, roots=args.root or ('/dev',),
                                    timeout=args.timeout, duration=args.duration,
                                    max_bytes=args.max_bytes, max_objects=args.max_objects)
            print(json.dumps(result['summary'], ensure_ascii=False))
            return 0 if result['status'] == 'COLLECTED_WITHIN_SCOPE' else 2
        elif args.command == "probe-build":
            from .probe import build_runner
            compiler_path = Path(args.cc)
            require_separate_output(args.output,
                                    files=[compiler_path] if compiler_path.exists() else [])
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
            require_separate_output(args.output, files=[args.catalog, args.snapshot])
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
            if args.plan and args.file:
                raise ValueError("Use either --plan or --file, not both")
            files = args.file
            if args.plan:
                from .fallback import plan_files
                files = plan_files(read_json(args.plan, "ast-fallback-plan"), build_data)
            result = extract_ast(build_data, args.output_dir, files, args.compiler, args.timeout,
                                 lambda n, total, r: print(f"{n}/{total} {r['file']}: {r['status']}", flush=True),
                                 build_input=build_input, evidence=args.evidence,
                                 compress_ast=args.compress_ast)
            if any(e["status"] != "OK" for e in result["entries"]):
                return 2
        elif args.command == "ast-fallback-plan":
            from .fallback import ast_fallback_plan
            require_separate_output(args.output, files=[args.index, args.build])
            result = ast_fallback_plan(read_json(args.index, "index"),
                                       read_json(args.build, "build"))
            write_json(args.output, result)
            print(json.dumps(result["summary"], ensure_ascii=False))
        elif args.command == "ast-merge":
            from .ast_merge import merge_ast
            result = merge_ast(args.build, args.run, args.provenance, args.output_dir)
            print(json.dumps({key: result[key] for key in
                              ("validation_status", "counts", "all_build_commands_ok", "excluded_count")},
                             ensure_ascii=False))
            return 0 if result["all_build_commands_ok"] else 1
        elif args.command == "analyze":
            require_separate_output(args.output, files=[args.index, args.build, args.ast, args.index_cache])
            print("Reading source and build evidence", file=sys.stderr, flush=True)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            disk_index = args.index_mode == "disk" or (
                args.index_mode == "auto" and args.index.stat().st_size >= 256 * 1024 * 1024)
            if disk_index:
                from .index_store import load_analysis_index
                cache_path = args.index_cache or args.output.parent / ".analysis-index.sqlite3"
                require_separate_output(cache_path, files=[args.index, args.build, args.ast, args.output])
                index_data = load_analysis_index(args.index, cache_path,
                    lambda message: print(message, file=sys.stderr, flush=True))
            else:
                index_data = read_json(args.index, "index")
            build_data = read_json(args.build, "build")
            with Analyzer(index_data, build_data, args.ast, ast_cache_dir=args.output.parent,
                          registration_call_budget=args.registration_call_budget,
                          registration_total_budget=args.registration_total_budget) as analyzer:
                result = analyzer.run(lambda message: print(message, file=sys.stderr, flush=True))
            syscall_index = index_data
            if index_data.get("source_roots"):
                primary = index_data["primary_component"]
                syscall_index = {"functions": [{**fn, "path": component_for(fn["path"], index_data["source_roots"])[1]}
                                               for fn in index_data["functions"] if fn["path"].startswith(primary + "/")]}
            result["syscalls"] = syscall_inventory(Path(index_data["source_root"]), Config(build_data["config"]["values"], build_data["config"]["kind"] == "final"), syscall_index)
            if index_data.get("source_roots"):
                primary = index_data["primary_component"]
                for syscall in result["syscalls"]:
                    source = syscall["source"]
                    source["relative_path"] = source["path"]
                    source["component"] = primary
                    source["path"] = f"{primary}/{source['path']}"
                    for candidate in syscall["implementation_candidates"]:
                        source = candidate["source"]
                        source["relative_path"] = source["path"]
                        source["component"] = primary
                        source["path"] = f"{primary}/{source['path']}"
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
        elif args.command == "analysis-store":
            from .analysis_store import store_analysis
            require_separate_output(args.output, files=[args.analysis, args.jsonl])
            if args.jsonl:
                require_separate_output(args.jsonl, files=[args.analysis, args.output])
            result = store_analysis(args.output, read_json(args.analysis, "analysis"),
                                    jsonl=args.jsonl)
            print(json.dumps(result["summary"], ensure_ascii=False))
        elif args.command == "report":
            from .report import markdown
            require_separate_output(args.output, files=[args.analysis])
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(markdown(read_json(args.analysis, "analysis")), encoding="utf-8")
        elif args.command == "schema-upgrade":
            from .model import SCHEMA
            require_separate_output(args.output, files=[args.input])
            result = read_json(args.input)
            write_json(args.output, result)
            print(json.dumps({"schema": SCHEMA, "kind": result.get("kind"),
                              "output": str(args.output.resolve())}, ensure_ascii=False))
        elif args.command == "output-clean-plan":
            from .retention import plan_cleanup
            require_separate_output(args.output, directories=args.target)
            result = plan_cleanup(args.root, args.target, plan_path=args.output)
            write_json(args.output, result)
            print(json.dumps(result["summary"], ensure_ascii=False))
        elif args.command == "output-clean":
            if not args.apply:
                raise ValueError("output-clean requires --apply; create and inspect a plan first")
            from .retention import apply_cleanup
            result = apply_cleanup(args.plan)
            print(json.dumps(result["summary"], ensure_ascii=False))
        elif args.command == "evidence-audit":
            from .evidence_audit import audit_evidence
            evidence_inputs = [path for path in (args.analysis, args.build, args.inventory,
                                                  args.linkage, args.syscall_link) if path]
            require_separate_output(args.output, files=evidence_inputs)
            result = audit_evidence(args.analysis, build_path=args.build,
                                    inventory_path=args.inventory, linkage_path=args.linkage,
                                    syscall_link_path=args.syscall_link)
            write_json(args.output, result)
            print(json.dumps({"status": result["status"], **result["summary"]},
                             ensure_ascii=False))
            return 0 if result["status"] != "FAILED" else 2
        else:
            print(json.dumps(read_json(args.analysis, "analysis")["summary"], ensure_ascii=False, indent=2))
        return 0
    except (ValueError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
