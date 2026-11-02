# S4 남은 계열·ABI·동적 대입 근거

최신 안내(2026-10-29): F01/F02 보완은 [S4 검수](evidence/s4-fix-review-20261027.txt)에서
`PASS_FOR_S4_FIX_SCOPE`로 통과했다. 이후 물리 행 수정도 [독립 검수](evidence/physical-line-fix-review-20261029.txt) 통과다.
[현재 인계](sky-final-handoff.md)와 [개인 기준 대조](sky-phase1-acceptance.md)를 함께 읽는다.
개인 기준 대조는 [독립 검수](evidence/phase1-final-20261029/REVIEW.txt)를 통과했다. 아래 대기 문구와105개 등 수치는 당시 기록으로 보존한다.

2026-10-27: **G02~G08 자체 검증 완료·독립 검수 대기**다. 전체 1차 완료가 아니다.
입력은 README common `6612ef9d0b09420469e261578372ab3cc9aa9cf1` 원본이며,
팀장님의 로컬 수정 13개는 미반영이다. [작은 근거 JSON](evidence/s4-remaining-20261027.json)에
입력·코드 해시, 시험 수와 상세 집계 단위를 보존했다.

## 실제 계열 비교

11개 C 파일을 부분 파싱하고 20개 fragment를 분석했다. 모든 결과는 후보 279개이며
ID 중복·추가·삭제가 없었다. 각 변형은 기준의 설정 하나만 바꿨다.
사전 지정한 영향 집합 밖의 후보는 모든 필드가 같았고, 대상의 모든 차이는 따로 보존했다.

| 항목 | 원문과 설정 | 결과와 해석 |
|---|---|---|
| G02 block | `loop.c:1762` lo_fops.ioctl, `:2064` disk->fops, `:2071` add_disk | BLK_DEV_LOOP y/m은 SELECTED, n은 EXCLUDED, 미지정은 UNKNOWN. m의 등록 경로에 MODULE_LOAD |
| G03 socket/proto | `af_inet.c:1044` inet_stream_ops, `tcp_ipv4.c:3068` tcp_prot | COMPAT=n에서 compat 슬롯 제외, 미지정에서 GUARD_UNRESOLVED. INET=n도 상위 미해석 경로 때문에 파일 UNKNOWN |
| G04 configfs | `configfs.c:1907` gadgets_ops와 `:1943` 등록 | 직접 빌드 게이트는 USB_LIBCOMPOSITE. n은 EXCLUDED, 미지정은 UNKNOWN. USB_CONFIGFS/CONFIGFS_FS만 바꾼 fragment는 후보가 유지됨 |
| G05 sysctl | `kernel/sysctl.c:1635~1654` kern_table의 NUMA handler | SYSCTL 또는 NUMA_BALANCING=n이면 콜백 제외. 파일은 SELECTED. 미지정은 SOURCE_CANDIDATE와 GUARD_UNRESOLVED |
| G06 Netlink | `genetlink.c:1382` genl_ctrl_ops, `:1484` 등록 | NET=n/미지정은 파일 UNKNOWN. 등록 후보·원문은 유지 |

INET/NET의 UNKNOWN은 루트 Kbuild의 `arch/$(SRCARCH)/`, `$(ARCH_CORE)`, `$(ARCH_LIB)`,
`$(ARCH_DRIVERS)` 대체 경로를 확정하지 못한 결과다. 이를 원하는 EXCLUDED로 바꾸지 않았다.
미지정 콜백의 기존 계약은 `SOURCE_CANDIDATE + GUARD_UNRESOLVED`다. UNKNOWN_CONFIG라는
새 상태를 만들지 않았다. 두 항목은 사전 예상 오류와 정정 근거를 따로 남겼다.

USB_LIBCOMPOSITE=y와 CONFIGFS_FS=n 등 Kconfig select에 모순되는 조합은 구조적 경계다.
fragment의 빈 값을 n으로 채우거나 유효한 final 설정이라고 부르지 않는다.
sysctl의 `data=NULL`은 handler NULL이 아니다. C23의 등록 매크로 연결·handler 본문은
부분 입력에서 미확인이다. `include/linux/sysctl.h`의 비활성 등록 스텁도 별도 원문 근거다.
SELECTED/CONDITIONAL은 컴파일·등록·접근 성공이 아니다.

## G07: 실제 두 syscall 번호표와 최소 수정

`syscalls.py`에서 원문·실패 시험으로 확인한 두 문제만 수정했다.

- backslash-newline으로 이어진 native 선언 18개의 누락을 복구했다. 물리 시작 행과 기존 ID는 유지한다.
- ARM64 native의 알려진 미정의 매크로를 구분해 32bit 시간 선언 20개와 sync_file_range2
  대체 선언 1개를 EXCLUDED_BY_CONFIG로 남겼다. CONFIG_COMPAT=y가 native의
  `__SYSCALL_COMPAT`를 정의하는 것은 아니다.

| ABI | 보존한 선언 | 해석된 고유 번호 | 번호 미해결 | COMPAT=y | COMPAT=n | COMPAT 미지정 |
|---|---:|---:|---:|---|---|---|
| ARM64 native | 327 | 326 | 0 | 비제외 306, 제외 21 | 동일 | 동일 |
| AArch32 compat | 448 | 448 | 0 | 비제외 448 | 제외 448 | 448개 모두 활성 여부 미확인 |

native의 번호 84는 두 조건부 선언으로 보존된다. 실제 선택은 sys_sync_file_range다.
native 선언의 구멍은 244~259, 295~402, 415이며 compat는 402, 415, 447이다.
이 구멍을 자동 보충하거나 중복/제외 선언을 삭제하지 않았다. `__NR_syscalls=451`을
레코드 수의 정답으로 쓰지 않는다. 과거 syscall 매크로 544/루트 570과도 다른 단위다.

독립적으로 선언 위치 전체를 열거했고, 실제 헤더의 Clang 17.0.2 전처리 4회에서
선택된 번호·handler의 출현 개수까지 일치했다(native y/n 각각 306, compat y 448/n 0).
이는 작은 헤더 전처리이며 실제 커널 TU AST나 빌드가 아니다.
sys_ni_syscall은 native 비제외 1개, compat y에서 49개다.

compat 미지정은 기존 state를 유지하면서 reason에 `ABI/config guard unresolved`를 추가했다.
비제외를 곧바로 활성으로 읽으면 안 된다. 새 enum/공용 JSON 필드는 추가하지 않았다.
11파일의 함수 후보가 비어 있으면 부분 입력 내 미확인이며, weak alias·최종 링크·실행 성공을
부정하거나 확정하지 않는다. 숫자식 미해결/null 보존은 작은 회귀 시험에서도 확인했다.
이 수정은 고정 ARM64 헤더 문맥용이며 일반 CPP/매크로 재정의 전체 해석기가 아니다.

## G08: 동적 대입 한 쌍

`loop.c:2064`의 `disk->fops=&lo_fops`는 같은 초기화 함수의 add_disk에서 lo_fops로
해석된다. `net/socket.c:1865`의 `newsock->ops=sock->ops`는 런타임 객체에서 복사하며,
sock_alloc_file에 전달하는 newsock의 구체 proto_ops 대상은 해석되지 않는다.
후자의 alloc_file_pseudo/socket_file_ops 생성 근거는 별도의 관계다.

두 대입 모두 raw assignment는 추출된다. 대입 전용 analyzer reason은 없으므로
보조표의 reviewer_reason과 분석기 출력을 분리했다. 범용 points-to나 analysis.py의
최종 등록 그래프를 고치지 않았다. 사유별 저장 자료 조회 명령과 출력도 로컬에 보존했다.

## 검증과 재현

새 syscall 시험 4개 중 수정 전 3개 메서드에서 assertion/subtest 실패 6개를 재현했다.
수정 후 4개 통과, 새 실제 계열 시험 5개도 통과했다. 안정된 코드에서 전체 unittest를
한 번 실행해 **101 PASS / FAIL 0 / ERROR 0 / SKIP 0**을 확인했다.
기존 실제 common 14개와 작은 Clang fixture 2개가 포함된다.
CLI 데모 16회도 새 폴더에서 통과했고 세 설정의 후보 전체 필드·summary가 이전과 같았다.
저장 검증 정상 종료 0, 메모리의 lo_ioctl binding을 NULL로 바꾸면 ID/필드를 지목하며 종료 1이다.

WSL 프로젝트 루트에서 자신의 경로를 지정한다. 아래는 관련 시험 재현이며 전체 색인이 아니다.

```bash
PYTHON='/absolute/path/to/venv/bin/python'
COMMON='/absolute/path/to/readme-common-6612ef9d0b09'
CLANG='/absolute/path/to/clang'
test -d "$COMMON" && test -x "$CLANG" || exit 2
env PYTHONPATH="$PWD/src" PYTHONDONTWRITEBYTECODE=1 \
  GKI_COMMON_ROOT="$COMMON" GKI_TEST_CLANG="$CLANG" \
  "$PYTHON" -B -m unittest discover -s tests -p 'test_*.py' -v
```

Python 3.12.3, tree-sitter 0.25.2, tree-sitter-c 0.24.1, ijson 3.4.0.post0을 사용했다.
입력이 없어서 skip한 시험을 성공으로 합산하지 않는다. [기존 데모 안내](sky-demo.md)는 그대로 쓸 수 있다.

원시 결과·명령·환경·CSV·검증기는 로컬 `codex_cli/batch_s4_remaining/`에 보존했다.
저장소에는 이 문서·작은 요약·코드·시험만 준비했다. 팀 수신·업로드 완료는 아니다.
G02~G08은 근거 연결·자체 검증 상태이며 독립 승인은 다음 검수에서 판단한다.
G01 최신 전체 색인·최종 집계와 G09 최종 인계는 남는다. touch의 동일 입력 빌드/compdb/
실제 TU·전체 AST는 별도 담당이다. 커널 빌드·전체 색인·커밋·push는 이번에 하지 않았다.

## F01/F02 검수 보완 — 독립 재검수 대기

독립 검수는 기준 입력·101개 시험·계열 실험을 재현했지만, 실제 헤더 복사본의 합법적인
형식 변형에서 두 오류를 찾았다. 기존 S4 제출과 검수 원시 JSON은 그대로 보존했다.

- F01: WANT 정의 뒤의 주석 때문에 정의를 인식하지 못하고 native 79/80을 제외했다.
  논리 행에서 주석을 처리하고 `defined(NAME)`의 정의 여부를 숫자 값 해석과 분리했다.
  비숫자 치환식이나 미확인 조건을 정의 부재의 증거로 쓰지 않는다.
- F02: 줄 연결에 새 공백을 삽입해 `sys_ioctl`을 `sys_io ctl`로 만들었다.
  backslash-newline을 먼저 제거하고 원래 공백만 보존한다. 논리 행의 물리 시작 행을
  유지하므로 같은 입력의 ID·원문 위치는 바뀌지 않는다.

새 시험 4개를 추가했다. 수정 전 관련 8개 중 새 4개 메서드에서 assertion/subtest
실패 11개, 수정 후 8개 모두 통과했다. 기존 전체 101개와 새 4개를 합한 전체 시험은
105 PASS, FAIL/ERROR/SKIP 0이다. 실제 common 및 기존 작은 Clang 시험을 켰다.

검수와 바이트가 같은 정상 대조/주석 두 형식/식별자 줄 연결 LF·CRLF의 5개 헤더 묶음을
별도 복사해 분석하고 Clang으로 대조했다. 모두 native 번호·handler 출현 수 306개가
동일했다. 기준 common의 COMPAT y/n/미지정은 선언 775개와 구현 후보를 포함한 모든
필드가 이전 제출/독립 검수 결과와 동일했다. native 327, compat 448, 복구 18개,
native 제외 21개와 미지정 compat reason도 유지된다. 실제 헤더 전처리 4회 및
기존 부분 색인을 소비한 CLI analyze의 syscall/인터페이스/summary도 대조했다.

[이번 보완의 작은 근거](evidence/s4-fix-20261027.json)에 현재 코드 해시와 시험 수를 기록했다.
세부 결과·원시 로그·시작 스냅샷·재현 명령은 로컬 `codex_cli/batch_s4_remaining_fix/`에 있다.
기존 [S4 근거](evidence/s4-remaining-20261027.json)는 최초 제출 버전의 기록이다.
계열 20개 실험·부분 파싱·주간 데모·전체 색인을 다시 만들지 않았고 관련 파일과 결과의
해시를 확인했다. 생산 코드의 Clang 호출·새 의존성·상태값·공용 JSON·등록 그래프 변경은 없다.
일반 CPP/매크로 재정의 전체 모델은 아니며 지원하지 않는 변경은 보수적으로 미확인으로 남긴다.
S5 전체 색인은 이번 독립 재검수 이후 별도 작업이다. 커밋·push는 하지 않았다.

## 최신 승인과 S5 연결 (2026-10-27)

F01/F02는 [독립 검수 PASS](evidence/s4-fix-review-20261027.txt)로 닫혔다.
이 문서 앞부분의 대기 문구는 제출 당시 이력이다. G02~G08의 계획 범위는 승인됐으며
미지원 모델/다른 담당 경계는 그대로다. S5 전체 색인·ABI 구현 후보 확장·공유 환경 결과는
[최종 인계](sky-final-handoff.md)에 있고 독립 검수 대기다. 전체 GKI 완료 의미는 아니다.
