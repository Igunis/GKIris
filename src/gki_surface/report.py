"""Readable coverage report, without interpreting static evidence as access."""
from __future__ import annotations
from collections import Counter

from .candidate_status import config_state


def markdown(analysis: dict) -> str:
    summary = analysis["summary"]
    lines = ["# 커널 인터페이스 분석 결과", "", f"- 소스: `{analysis['source_root']}`",
             f"- 소스 식별: `{analysis['source_digest']}`", f"- 설정 식별: `{analysis['config_sha256']}`",
             f"- 설정 종류: `{analysis.get('config_kind', 'UNKNOWN')}`",
             *(["- 구성요소 설정: " + ", ".join(f"`{name}={kind}`" for name, kind in
                sorted(analysis["component_config_kind"].items()))]
               if analysis.get("component_config_kind") else []),
             f"- 빌드 근거 상태: `{analysis['build_status']}`",
             f"- Git HEAD: `{analysis.get('provenance', {}).get('head') or 'UNAVAILABLE'}`",
             f"- 변경 표시된 추적 파일: {len((analysis.get('provenance', {}).get('tracked_status') or '').splitlines())}개", "",
             "설정상 선택과 소스 등록 경로는 실제 등록 성공이나 특정 프로세스의 접근 가능성을 의미하지 않는다.",
             *(["`MULTI_COMPONENT_EVIDENCE`는 소스 구성요소를 결합했다는 뜻이며 컴파일 확인이 아니다."]
               if analysis["build_status"] == "MULTI_COMPONENT_EVIDENCE" else []), "",
             "## 인터페이스 계열별 결과", "", "| 계열 | 콜백 후보 | 경로 발견·조건부 | 후보 대비 비율 | 미확인 | 미확인율 | 제외 | 알려진 경로 차단 |",
             "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for family in sorted(summary["families"]):
        entries = [i for i in analysis["interfaces"] if i["family"] == family]
        states = Counter(i["registration_state"] for i in entries)
        linked = states["CONDITIONAL"] + states["PATH_FOUND"]
        unknown = states["UNKNOWN"]
        lines.append(f"| {family} | {len(entries)} | {linked} | {linked / len(entries):.1%} | {unknown} | {unknown / len(entries):.1%} | {states['INTERFACE_EXCLUDED']} | {states['KNOWN_PATHS_BLOCKED']} |")
    config_states = Counter(config_state(i) for i in analysis["interfaces"])
    selected_paths = Counter(i["registration_state"] for i in analysis["interfaces"]
                             if config_state(i) == "SELECTED")
    lines += ["", "집계 단위는 객체·연산·소스 분기별 후보다. 비율의 분모는 해당 계열의 모든 콜백 후보이며, 공유 함수와 비활성 분기를 포함하므로 고유 장치 수나 탐지율이 아니다.",
              "", "## 설정에 따른 후보 판정", "",
              f"- 설정상 후보: {config_states['SELECTED']}개 (소스 등록 경로 발견·조건부 {selected_paths['PATH_FOUND'] + selected_paths['CONDITIONAL']}개, 경로 미확인 {selected_paths['UNKNOWN']}개, 알려진 경로 차단 {selected_paths['KNOWN_PATHS_BLOCKED']}개)",
              f"- 설정상 제외: {config_states['EXCLUDED_BY_CONFIG']}개",
              *([f"- 컴파일 명령으로 소스 확인: {config_states['SOURCE_COMPILED']}개"]
                if config_states['SOURCE_COMPILED'] else []),
              f"- 콜백 없음: {config_states['NO_HANDLER']}개",
              f"- 설정 근거 부족: {config_states['UNKNOWN']}개", "",
              "설정상 후보는 소스 파일과 콜백 조건을 함께 평가한 값이다. 등록 경로를 찾지 못한 후보의 등록 여부는 보류한다. 설정 조각이나 외부 구성요소는 빠진 조건을 보류한다.",
              "", "## 근거와 분석 범위", "",
              *([f"- 연산 객체별 묶음: {summary['interface_groups']}개 (물리적 드라이버 또는 장치 수가 아님)"]
                if "interface_groups" in summary else []),
              *([f"- 공개 endpoint·식별자: {summary['public_endpoints']}개"]
                if "public_endpoints" in summary else []),
              *([f"- ioctl 명령 분기: {summary['ioctl_commands']}개"]
                if "ioctl_commands" in summary else []),
              f"- Clang AST 확인: {summary.get('ast_ok', 0)}/{summary.get('ast_entries', 0)} 작업",
              f"- 타입별 간접 호출 그룹: {summary.get('dispatch_groups', 0)}개 (실제 객체 연결은 별도 확인 필요)",
              f"- 소스 경로·객체 연결·위임 탐색 중 상한 도달: {summary['bounded_graph_truncated']}",
              f"- 등록 경로 자원 상한으로 추가 확인이 필요한 후보: {summary.get('registration_search_limited_interfaces', 0)}개",
              "", "소스 파일 선택 상태 (콜백 후보별 집계):", ""]
    lines.extend(f"- {state}: {count}" for state, count in sorted(summary.get("build_states", {}).items()))
    if summary.get("unknown_reasons"):
        lines += ["", "미확인 원인 (후보별 중복 집계, 상위 10개):", ""]
        lines.extend(f"- {reason}: {count}" for reason, count in
                     Counter(summary["unknown_reasons"]).most_common(10))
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
    lines += ["", "## 해석과 한계", ""]
    lines.extend(f"- {item}" for item in analysis["limitations"])
    return "\n".join(lines) + "\n"
