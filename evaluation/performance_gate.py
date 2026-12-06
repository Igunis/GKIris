"""Small deterministic CI gate for cache reuse and incremental result storage."""
from __future__ import annotations

import argparse
import json
import tempfile
import time
from pathlib import Path

from gki_surface.analysis import Analyzer
from gki_surface.analysis_store import store_analysis
from gki_surface.build import import_build
from gki_surface.index_store import load_analysis_index
from gki_surface.source import index_tree


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/mini"


def run_gate() -> dict:
    with tempfile.TemporaryDirectory() as name:
        work = Path(name)
        cold_stats, warm_stats = {}, {}
        started = time.perf_counter()
        cold = index_tree(FIXTURE, workers=1, cache_path=work / "parse.sqlite3", stats=cold_stats)
        cold_seconds = time.perf_counter() - started
        started = time.perf_counter()
        warm = index_tree(FIXTURE, workers=1, cache_path=work / "parse.sqlite3", stats=warm_stats)
        warm_seconds = time.perf_counter() - started
        build = import_build(FIXTURE, FIXTURE / "final.config", None, [],
                             "performance-gate", capture_git=False)
        started = time.perf_counter()
        analysis = Analyzer(warm, build).run()
        analysis_seconds = time.perf_counter() - started
        index_path = work / "index.json"
        index_path.write_text(json.dumps(warm, ensure_ascii=False), encoding="utf-8")
        sidecar = work / "analysis-index.sqlite3"
        started = time.perf_counter()
        disk_index = load_analysis_index(index_path, sidecar)
        with Analyzer(disk_index, build) as analyzer:
            disk_analysis = analyzer.run()
        disk_seconds = time.perf_counter() - started
        sidecar_mtime = sidecar.stat().st_mtime_ns
        reused_index = load_analysis_index(index_path, sidecar)
        reused_index["_fact_store"].close()
        first = store_analysis(work / "analysis.sqlite3", analysis)
        second = store_analysis(work / "analysis.sqlite3", analysis)
        checks = {
            "identical_cached_index": cold == warm,
            "cold_cache_populated": cold_stats["misses"] > 0,
            "warm_cache_complete": warm_stats["hits"] == cold_stats["misses"] and warm_stats["misses"] == 0,
            "incremental_store_no_rewrite": second["summary"]["inserted"] == 0 and
                second["summary"]["updated"] == 0 and second["summary"]["removed"] == 0 and
                second["summary"]["unchanged"] == first["summary"]["inserted"],
            "surface_fixture_covered": analysis["summary"]["public_endpoints"] >= 3 and
                analysis["summary"]["ioctl_commands"] == 2,
            "disk_backed_result_identical": disk_analysis == analysis,
            "disk_sidecar_reused": sidecar.stat().st_mtime_ns == sidecar_mtime,
            "cold_index_under_5s": cold_seconds < 5,
            "warm_index_under_5s": warm_seconds < 5,
            "analysis_under_5s": analysis_seconds < 5,
            "disk_analysis_under_5s": disk_seconds < 5,
        }
        return {"passed": all(checks.values()), "checks": checks,
                "timing_seconds": {"cold_index": round(cold_seconds, 6),
                                   "warm_index": round(warm_seconds, 6),
                                   "analysis": round(analysis_seconds, 6),
                                   "disk_analysis": round(disk_seconds, 6)},
                "cache": {"cold": cold_stats, "warm": warm_stats},
                "store": {"first": first["summary"], "second": second["summary"]}}


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    result = run_gate()
    encoded = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(encoded + "\n", encoding="utf-8")
    print(encoded)
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
