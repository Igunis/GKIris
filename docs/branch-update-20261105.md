# 브랜치 업데이트 — 2026-11-05

2026-11-05 원격을 다시 가져와 `t0uch3`의 새 작업을 병합 커밋 `b6cdf22`로 `main`에 통합했다. 이전 상태와 시험은 [2026-11-02 통합 기록](branch-integration-20261102.md)에 남긴다.

| 원격 브랜치 | 통합 전 확인한 끝 커밋 | 이전 통합 뒤 변화 |
|---|---|---|
| `main` | `5702bb3` | AST·평가 소스 근거 대조가 들어간 기준점 |
| `sky` | `033fdd2` | 새 원격 커밋 없음 |
| `t0uch3` | `583d3e6` | `214126e`, `583d3e6` 두 커밋 추가 |

`214126e`는 선택적 `ast --compress-ast` 임시 저장, Clang 실행 디렉터리 기준 상대 AST 위치 해석, 압축 작업자와 자식 프로세스 정리, 회귀 시험을 추가했다. `583d3e6`은 고정 run-003의 syscall 테이블 최종 링크 대조와 재조회 절차를 기록했다. touch 문서는 수집된 2,867개 명령 모두 `OK`, 정식 `ast-merge` `VALID`, 원본 DB의 소스 밖 생성 C 6개 제외를 보고한다. native·compat 각 451개 syscall 슬롯의 고정 빌드 정적 연결 결과도 보고한다.

README와 TODO의 충돌은 sky의 소스 색인·독립 평가 상태와 touch의 새 빌드·AST 완료 범위를 함께 표시하도록 해결했다. 2026-10-30 중단 인계는 당시 기록으로 보존하고, 그 뒤 2026-10-31 완료 기록을 문서 상단에서 안내한다. 분석기의 기존 AST 명령·파일 해시 검증과 평가 스냅샷 대조는 유지한다.

## 이번 통합 검증

현재 작업 공간의 `common`과 Android Clang 17.0.2를 명시하고 Python 3.12.3에서 실행했다.

| 시험 모음 | 결과 |
|---|---:|
| `python -m unittest discover -s tests` | 302개 통과 |
| `python -m unittest discover -s baselines` | 9개 통과 |
| `python -m unittest discover -s evaluation` | 21개 통과 |

총 **332개 통과**, 실패·오류·건너뜀 0개다. `ast --help`에 `--compress-ast`가 표시되는 것도 확인했다. 이 시험은 병합 코드와 작은 실제 Clang 입력을 확인한다.

## 증거와 다음 연결

touch가 기록한 전체 AST manifest, 원본 run-003 build와 ELF, 실행 로그는 이 작업 공간에 없다. 따라서 위 2,867개 AST와 902개 syscall 슬롯의 원시 증거를 여기서 재대조하거나 전체 `Analyzer`에 소비시키지는 못했다. touch 문서의 수치는 해당 PC에서 작성한 검증 기록이며 이번 통합 시험의 새 측정값이 아니다. 기존 로컬 `feature/independent-evaluation` 커밋 `6514cdc`는 원격 브랜치가 아니며 별도 작업 상태로 보존했다.

다음 통합 입력은 같은 내용의 `common` 색인, 최종 설정·build, touch의 결합 AST, 독립 평가 스냅샷이다. 각 경로·소스 해시를 대조한 뒤 전체 분석과 보류 표본 평가를 진행해야 한다. 고정 빌드의 syscall 링크 점검은 범용 분석기의 자동 링크 판정이나 실기기 접근 결과가 아니다.
