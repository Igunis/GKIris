"""Generate a kernel configuration and run a source-only analysis for it.

Only Kconfig make targets are invoked. No vmlinux, module, or object build is
requested, and the generated configuration is not build or runtime evidence.
"""

from __future__ import annotations

import csv
import json
import re
import subprocess
import sys
from pathlib import Path

from .config import Config
from .candidate_status import config_state
from .result_view import uncertainty_reasons
from .model import digest, write_json
import ijson


CONFIG_LINE = re.compile(r"(?:CONFIG_\w+=.*|# CONFIG_\w+ is not set)")
CONFIG_NAME = re.compile(r"(?:# )?(CONFIG_\w+)(?:=| is not set)")
SAFE_NAME = re.compile(r"[A-Za-z0-9_.-]+")


def _inside(path: Path, root: Path) -> bool:
    return path.resolve().is_relative_to(root.resolve())


def _named_file(directory: Path, name: str) -> Path | None:
    matches = [path for path in directory.iterdir() if path.is_file() and path.name.lower() == name.lower()] if directory.is_dir() else []
    if len(matches) > 1:
        raise ValueError(f"Ambiguous configuration name {name}: {matches}")
    return matches[0] if matches else None


def list_configs(source: Path, arch: str = "arm64") -> dict:
    source = source.resolve()
    if arch != "arm64":
        raise ValueError("The analyzer currently supports only arm64 configuration analysis")
    configs = source / "arch" / arch / "configs"
    if not configs.is_dir():
        raise ValueError(f"Missing architecture configs: {configs}")
    boards = {}
    for path in (configs / "vendor").glob("*.config"):
        match = re.fullmatch(r"(.+)_(GKI|consolidate)\.config", path.name)
        if match:
            boards.setdefault(match[1], []).append(match[2].lower())
    return {"source": str(source), "arch": arch,
            "defconfigs": sorted(path.name for path in configs.glob("*defconfig") if path.is_file()),
            "boards": {name: sorted(kinds) for name, kinds in sorted(boards.items())}}


def _board_layers(source: Path, vendor: Path, board: str) -> list[str]:
    """Read only literal Qualcomm build.config inheritance, never source shell."""
    ordered, visiting = [], set()

    def visit(name: str):
        if name in ordered:
            return
        if name in visiting:
            raise ValueError(f"Cyclic build.config board inheritance: {name}")
        visiting.add(name)
        build_config = source / f"build.config.msm.{name}"
        if build_config.is_file():
            for line in build_config.read_text(encoding="utf-8", errors="replace").splitlines():
                match = re.fullmatch(
                    r"\s*\.\s+(?:\$\{ROOT_DIR\}/msm-kernel|\$\{KERNEL_DIR\})/build\.config\.msm\.([A-Za-z0-9_.-]+)\s*",
                    line)
                if match and _named_file(vendor, f"{match[1]}_GKI.config"):
                    visit(match[1])
        visiting.remove(name)
        ordered.append(name)

    visit(board)
    return ordered


def resolve_config(source: Path, arch: str = "arm64", board: str | None = None,
                   defconfig: str | None = None, variant: str = "gki",
                   fragments: list[Path] | None = None) -> dict:
    """Resolve only named defconfigs and literal fragment files, never shell code."""
    source = source.resolve()
    if not (source / "Makefile").is_file() or not (source / "Kconfig").is_file():
        raise ValueError(f"Not a kernel source root: {source}")
    if arch != "arm64":
        raise ValueError("The analyzer currently supports only arm64 configuration analysis")
    if not SAFE_NAME.fullmatch(arch) or (board and not SAFE_NAME.fullmatch(board)):
        raise ValueError("ARCH and board must be simple names")
    if variant == "consolidate" and not board:
        raise ValueError("Consolidate variant requires --board")
    configs = source / "arch" / arch / "configs"
    if not configs.is_dir():
        raise ValueError(f"Missing architecture configs: {configs}")
    board_files, board_layers = [], []
    if board:
        vendor = configs / "vendor"
        board_layers = _board_layers(source, vendor, board)
        gki = _named_file(vendor, f"{board}_GKI.config")
        board_defconfig = _named_file(configs, f"{board}_defconfig")
        if gki:
            board_files.extend(path for name in board_layers
                               if (path := _named_file(vendor, f"{name}_GKI.config")))
            if variant == "consolidate":
                common = configs / "consolidate.fragment"
                if common.is_file():
                    board_files.append(common)
                consolidated = _named_file(vendor, f"{board}_consolidate.config")
                if not consolidated:
                    raise ValueError(f"No consolidate configuration for board {board}")
                board_files.extend(path for name in board_layers
                                   if (path := _named_file(vendor, f"{name}_consolidate.config")))
        elif board_defconfig and variant == "gki" and defconfig is None:
            defconfig = board_defconfig.name
        else:
            raise ValueError(f"No {variant} configuration for board {board} under {configs}")
    if defconfig is None:
        defconfig = "gki_defconfig" if (configs / "gki_defconfig").is_file() else "defconfig"
    candidate = (configs / defconfig).resolve()
    if not _inside(candidate, configs) or not candidate.is_file() or not candidate.name.endswith("defconfig"):
        raise ValueError(f"Defconfig not found under {configs}: {defconfig}")
    target = candidate.relative_to(configs).as_posix()
    extras = []
    for item in fragments or []:
        path = (source / item).resolve() if not item.is_absolute() else item.resolve()
        if not path.is_file():
            raise ValueError(f"Configuration fragment not found: {path}")
        extras.append(path)
    return {"source": str(source), "arch": arch, "board": board, "board_layers": board_layers,
            "variant": variant,
            "defconfig": str(candidate), "target": target,
            "fragments": [str(p) for p in board_files + extras]}


def _config_rows(path: Path) -> dict[str, str]:
    rows = {}
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line or line.startswith("#") and not re.fullmatch(r"# CONFIG_\w+ is not set", line):
            continue
        if not CONFIG_LINE.fullmatch(line):
            raise ValueError(f"Invalid configuration line: {path}:{number}: {line[:100]}")
        match = CONFIG_NAME.match(line)
        assert match is not None
        rows[match[1]] = line
    if not rows:
        raise ValueError(f"No CONFIG assignments in {path}")
    return rows


def _merge_config(base: Path, fragments: list[Path]) -> dict[str, str]:
    rows = _config_rows(base)
    overrides = {}
    for path in fragments:
        overrides.update(_config_rows(path))
    rows.update(overrides)
    base.write_text("\n".join(rows.values()) + "\n", encoding="utf-8")
    return {name: "n" if line.startswith("# ") else line.split("=", 1)[1]
            for name, line in overrides.items()}


def _make_config(source: Path, output: Path, arch: str, target: str, make: str,
                 log: Path, timeout: int) -> tuple[int, str]:
    command = [make, "-j1", "-C", str(source), f"O={output}", f"ARCH={arch}", target]
    try:
        completed = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   text=True, errors="replace", timeout=timeout, check=False)
        message, code = completed.stdout, completed.returncode
    except (OSError, subprocess.TimeoutExpired) as error:
        message, code = str(error), 2
    with log.open("a", encoding="utf-8") as stream:
        stream.write("$ " + " ".join(command) + "\n" + message + "\n")
    return code, message


def generate_config(plan: dict, output_dir: Path, *, make: str = "make", timeout: int = 600,
                    allow_fragment_fallback: bool = False, no_make: bool = False) -> dict:
    source, output_dir = Path(plan["source"]).resolve(), output_dir.resolve()
    if _inside(output_dir, source):
        raise ValueError("Output directory must be outside the source tree")
    output_dir.mkdir(parents=True, exist_ok=True)
    config_dir = output_dir / "config"
    if config_dir.is_symlink() or _inside(config_dir, source):
        raise ValueError("Configuration output must be a real directory outside the source tree")
    config_dir.mkdir(exist_ok=True)
    config = config_dir / ("merged.fragment" if no_make else ".config")
    log = output_dir / "config-generation.log"
    log.write_text("", encoding="utf-8")
    fragments = [Path(path) for path in plan["fragments"]]
    fallback_reason = None
    if config.exists():
        config.unlink()
    if no_make:
        fallback_reason = "Kconfig was not executed (--no-make); unresolved symbols remain unknown"
        config.write_bytes(Path(plan["defconfig"]).read_bytes())
    else:
        code, _ = _make_config(source, config_dir, plan["arch"], plan["target"], make, log, timeout)
        if code or not config.is_file():
            fallback_reason = f"{plan['target']} failed (exit {code}); see {log}"
            if not allow_fragment_fallback:
                raise ValueError(fallback_reason)
            config.write_bytes(Path(plan["defconfig"]).read_bytes())
    requested = _merge_config(config, fragments) if fragments else {}
    kind = "fragment" if fallback_reason else "final"
    if not fallback_reason and fragments:
        code, message = _make_config(source, config_dir, plan["arch"], "olddefconfig", make, log, timeout)
        if code:
            fallback_reason = f"olddefconfig failed (exit {code}); see {log}"
            if not allow_fragment_fallback:
                raise ValueError(fallback_reason)
            kind = "fragment"
    if not config.is_file():
        raise ValueError(f"No configuration produced; see {log}")
    effective = Config.load(config, complete=kind == "final").values
    changed = {name: {"requested": value, "effective": effective.get(name)}
               for name, value in requested.items() if effective.get(name) != value}
    record = {**plan, "kind": kind, "method": "fragment_merge" if no_make else "kconfig_make",
              "config": str(config), "config_sha256": digest(config),
              "defconfig_sha256": digest(Path(plan["defconfig"])),
              "fragment_sha256": {path: digest(Path(path)) for path in plan["fragments"]},
              "requested_options": len(requested), "adjusted_options": changed,
              "fallback_reason": fallback_reason, "log": str(log),
              "note": "Config selection is not evidence of compilation, linkage, or runtime registration."}
    write_json(output_dir / "config-generation.json", record)
    return record


def write_candidate_status(analysis: Path, output: Path) -> int:
    """Export one row per interface candidate without loading the full analysis."""
    columns = ("source_path", "source_line", "object", "operation", "handler",
               "source_build_state", "binding_state", "registration_state",
               "candidate_config_state", "config_kind", "unknown_reasons", "candidate_id")
    count = 0
    with analysis.open("rb") as source, output.open("w", encoding="utf-8", newline="") as target:
        config_kind = "UNKNOWN"
        component_kinds = {}
        for prefix, event, value in ijson.parse(source):
            if prefix == "" and event == "map_key" and value in {"interface_groups", "interfaces"}:
                break
            if prefix == "config_kind" and event == "string":
                config_kind = value
            elif prefix.startswith("component_config_kind.") and event == "string":
                component_kinds[prefix.removeprefix("component_config_kind.")] = value
        source.seek(0)
        writer = csv.writer(target, lineterminator="\n")
        writer.writerow(columns)
        for candidate in ijson.items(source, "interfaces.item"):
            component = candidate["source"].get("component")
            kind = component_kinds.get(component, config_kind)
            writer.writerow((candidate["source"]["path"], candidate["source"]["line"],
                             candidate["object"], candidate["operation"], candidate["handler"],
                             candidate["build"]["state"], candidate["binding_state"],
                             candidate["registration_state"], config_state(candidate),
                             kind, ";".join(candidate.get("unknown_reasons") or
                                            uncertainty_reasons(candidate, kind)), candidate["id"]))
            count += 1
    return count


def run_config_analysis(plan: dict, output_dir: Path, *, index: Path | None = None,
                        make: str = "make", timeout: int = 600,
                        allow_fragment_fallback: bool = False, no_make: bool = False,
                        components: list[tuple[str, Path]] | None = None,
                        component_indexes: dict[str, Path] | None = None) -> dict:
    output_dir = output_dir.resolve()
    components = components or []
    component_indexes = component_indexes or {}
    names = [name for name, _ in components]
    if len(set(names)) != len(names) or any(name == "base" or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", name)
                                           for name in names):
        raise ValueError("Component names must be unique simple names other than base")
    if set(component_indexes) - set(names):
        raise ValueError(f"Index supplied for unknown component: {sorted(set(component_indexes) - set(names))}")
    record = generate_config(plan, output_dir, make=make, timeout=timeout,
                             allow_fragment_fallback=allow_fragment_fallback, no_make=no_make)
    combined = bool(components)
    base_index = index.resolve() if index else output_dir / ("base-index.json" if combined else "index.json")
    base_build = output_dir / ("base-build.json" if combined else "build.json")
    index_path = output_dir / "index.json" if combined else base_index
    build_path, analysis_path = output_dir / "build.json", output_dir / "analysis.json"
    report_path = output_dir / "report.md"
    if combined and base_index == index_path:
        raise ValueError("Combined index output must differ from the reused base index")
    used_indexes = {base_index, index_path}
    prefix = [sys.executable, "-m", "gki_surface.cli"]
    commands = []
    if index is None:
        commands.append(prefix + ["index", "--source", plan["source"], "--workers", "1",
                                  "--output", str(base_index)])
    elif not base_index.is_file():
        raise ValueError(f"Index not found: {base_index}")
    commands.append(prefix + ["build-import", "--source", plan["source"], "--config", record["config"],
                              "--config-kind", record["kind"], "--output", str(base_build)])
    component_inputs = [("base", base_index, base_build)]
    for name, source in components:
        source = source.resolve()
        if not source.is_dir():
            raise ValueError(f"Component source not found: {source}")
        part_index = component_indexes[name].resolve() if name in component_indexes else output_dir / f"{name}-index.json"
        part_build = output_dir / f"{name}-build.json"
        if part_index in used_indexes:
            raise ValueError(f"Component index output conflicts with another index: {part_index}")
        used_indexes.add(part_index)
        if name not in component_indexes:
            commands.append(prefix + ["index", "--source", str(source), "--workers", "1",
                                      "--output", str(part_index)])
        elif not part_index.is_file():
            raise ValueError(f"Component index not found: {part_index}")
        # A base .config does not resolve the external module tree's own
        # Kconfig/Kbuild context, so it is imported only as fragment evidence.
        commands.append(prefix + ["build-import", "--source", str(source), "--config", record["config"],
                                  "--config-kind", "fragment", "--output", str(part_build)])
        component_inputs.append((name, part_index, part_build))
    if combined:
        combine = prefix + ["combine"]
        for name, part_index, part_build in component_inputs:
            combine.extend(["--component", name, str(part_index), str(part_build)])
        combine.extend(["--index-output", str(index_path), "--build-output", str(build_path)])
        commands.append(combine)
    commands.append(prefix + ["analyze", "--index", str(index_path), "--build", str(build_path),
                              "--output", str(analysis_path)])
    commands.append(prefix + ["report", "--analysis", str(analysis_path), "--output", str(report_path)])
    for command in commands:
        completed = subprocess.run(command, check=False)
        if completed.returncode:
            raise ValueError(f"Analysis stage failed ({completed.returncode}): {' '.join(command)}")
    status_path = output_dir / "candidate-status.csv"
    write_candidate_status(analysis_path, status_path)
    result = {"config_generation": str(output_dir / "config-generation.json"),
              "index": str(index_path), "build": str(build_path),
              "analysis": str(analysis_path), "report": str(report_path),
              "candidate_status": str(status_path), "config_kind": record["kind"],
              "build_status": "MULTI_COMPONENT_EVIDENCE" if combined else "BUILD_NOT_VERIFIED",
              "components": [{"name": name, "index": str(part_index), "build": str(part_build)}
                             for name, part_index, part_build in component_inputs]}
    write_json(output_dir / "config-analysis-run.json", result)
    return result
