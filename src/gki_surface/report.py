"""Readable coverage report, without interpreting static evidence as access."""
from __future__ import annotations
from collections import Counter


def markdown(analysis: dict) -> str:
    summary = analysis["summary"]
    lines = ["# GKI 인터페이스 정적 분석 결과", "", f"- 소스: `{analysis['source_root']}`",
             f"- 소스 식별: `{analysis['source_digest']}`", f"- 설정 식별: `{analysis['config_sha256']}`",
             f"- 빌드 검증: `{analysis['build_status']}`",
             f"- Git HEAD: `{analysis.get('provenance', {}).get('head') or 'UNAVAILABLE'}`",
             f"- 변경 표시된 추적 파일: {len((analysis.get('provenance', {}).get('tracked_status') or '').splitlines())}개", "",
             "실제 등록 성공이나 특정 프로세스의 접근 가능성을 의미하지 않는다.", "",
             "## 계열별 결과", "", "| 계열 | 콜백 후보 | 경로 발견·조건부 | 연결률 | 미확인 | 미확인율 | 제외 | 알려진 경로 차단 |",
             "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for family in sorted(summary["families"]):
        entries = [i for i in analysis["interfaces"] if i["family"] == family]
        states = Counter(i["registration_state"] for i in entries)
        linked = states["CONDITIONAL"] + states["PATH_FOUND"]
        unknown = states["UNKNOWN"]
        lines.append(f"| {family} | {len(entries)} | {linked} | {linked / len(entries):.1%} | {unknown} | {unknown / len(entries):.1%} | {states['INTERFACE_EXCLUDED']} | {states['KNOWN_PATHS_BLOCKED']} |")
    lines += ["", "집계 단위는 객체·연산·소스 분기별 후보다. 비율의 분모는 해당 계열의 모든 콜백 후보이며, 공유 함수와 비활성 분기를 포함하므로 고유 장치 수가 아니다.",
              "", "## 확인 범위", "",
              f"- Clang AST 확인: {summary.get('ast_ok', 0)}/{summary.get('ast_entries', 0)} 작업",
              f"- 타입별 간접 호출 그룹: {summary.get('dispatch_groups', 0)}개 (실제 객체 연결은 별도 확인 필요)",
              f"- 소스 함수 경로 탐색 상한 도달: {summary['bounded_graph_truncated']}",
              f"- 등록 경로 자원 상한으로 추가 확인이 필요한 후보: {summary.get('registration_search_limited_interfaces', 0)}개",
              "", "빌드 포함 상태:", ""]
    lines.extend(f"- {state}: {count}" for state, count in sorted(summary.get("build_states", {}).items()))
    search = analysis.get('registration_search', {})
    if search:
        lines += ["", "등록 경로 탐색 범위:", "",
                  f"- 처리 호출: {search['calls_processed']}/{search['calls_total']}",
                  f"- 발견 상태: {search['states']}/{search['total_state_budget']}, 호출별 상한 {search['call_state_budget']}",
                  f"- 상한 진단 호출: {search['limited_calls']}, 전체 상한 도달: {search['global_limit_reached']}",
                  "- 상한 이후 경로는 접근 불가로 판정하지 않는다. JSON의 registration_search에서 진단 위치를 확인한다."]
    lines += ["", "## 소스 처리 현황", ""]
    lines.extend(f"- {state}: {count}" for state, count in sorted(summary["file_statuses"].items()))
    lines += ["", f"- 파싱·매크로 진단: {summary['parse_diagnostics']}",
              f"- 시스템 콜 테이블 항목: {len(analysis.get('syscalls', []))}", ""]
    lines.extend(f"- {reason}: {count}" for reason, count in sorted(summary.get("diagnostic_reasons", {}).items()))
    lines += ["", "## 해석 제한", ""]
    lines.extend(f"- {item}" for item in analysis["limitations"])
    return "\n".join(lines) + "\n"
