# sky 개인 1차 완료 기준 대조

2026-10-29. **sky 개인 기술 완료 기준은 [독립 검수](evidence/phase1-final-20261029/REVIEW.txt)를 통과했다.**
간단한 설명은 [제출 요약](sky-submission.md)을 먼저 읽는다. 커밋·push·팀 전달은 보류 중이다.
기존 30개 요구 ID를 그대로 대조했다. 충족 **27**, 증거 보완 필요 **0**, 후속 단계 **2**(E02/T02), 담당 범위 밖 **1**(T01).
이는 145시험을 145개 기준으로 센 결과가 아니다. 11계열의 실제 소스 후보와 제외/미확인 사례를 확인했다.

[물리 행 수정 검수 원문](evidence/physical-line-fix-review-20261029.txt)은 `PASS_FOR_PHYSICAL_LINE_FIX_SCOPE`다.
개인 기준 대조는 `PASS_FOR_SKY_PHASE1_CRITERIA_AND_DOCUMENTATION_SCOPE`로 승인됐다.
[상세 기준표](evidence/phase1-final-20261029/CRITERIA.json)와 [검수 근거 안내](evidence/phase1-final-20261029/EVIDENCE_INDEX.md)를 제출본에 함께 담았다.
근거 사본의 과거 대기 상태·원래 로컬 경로는 당시 기록이다. 자료 준비는 실제 업로드·팀 수신 확인과 구별한다.

## 입력과 근거 적용성

common `6612ef9d0b09420469e261578372ab3cc9aa9cf1`, clean, README 원본이며 **팀장님의 로컬 수정13개는 미반영**.
ARM64 + AArch32 compat. sky HEAD `5535ba39d570fed05d0d5f7b635108a5f4cdba67` + 검수된 미커밋 코드/시험.
시작 project62파일은 최신 승인 snapshot과 같고, 이번에는 문서만 수정했다. 전체 코드 SHA와 digest는 별개이며
[최신 인계](sky-final-handoff.md)에 source/extractor digest, index/cache 경로·SHA를 적었다.
설정 사례는 mini/fragment 또는 ABI y/n/missing이며 최종 커널 .config가 아니다.

이번 새 확인은 저장 근거 읽기·해시·경로, 현재 소스/cache/필드ID 및 guard/Kbuild 대표29사례, 동적대입2개,
저장 파일목록 조회와 문서 링크 검사다. 등록 분석을 새로 실행하지 않았다.
145PASS(FAIL/ERROR/SKIP0), 별도18 Clang 입력, 21후보×3설정 데모, 전체색인/직접호출audit/ABI775×3 비교는
독립 검수된 기존 실행을 재사용했다. 새 전체 시험·색인·빌드·AST 실행은 없다.
이전 S4 결과는 승인된20설정 전체필드 비교/11원문 해시·파싱 연결, 후속 argument 색인 동일,
physical st.c만 변경 및 현재 실제소스 회귀145PASS로 적용성을 연결했다.

## 기존 30기준의 대응

상세표에는 원래 기준·담당·소스 행/해시·설정·후보ID·기대/관측·검수·재사용 여부·한계가 있다.

| ID | 판정 | 실제 근거 요약 |
|---|---|---|
| A01 | 충족 | Git 추적79,048개 중 조사61,721개. TARGET46,547, 기타 아키텍처11,088, host/docs/sample4,086. 조사 밖17,327. 현재 소스·코드가 승인 기준과 동일. |
| A02 | 충족 | source/extractor digest, current source/tests29개 및 project62개가 최신 승인 snapshot과 일치. cache hash 직접 확인; index hash는 승인 manifest와 독립 검수 근거를 재사용. |
| A03 | 충족 | 객체402,586/지원 연산 필드22,864/함수 레코드304,021/진단169,895. PARSE_ERROR0과 C_SYNTAX_UNRESOLVED99,250은 다른 단위. |
| B01 | 충족 | nvram-n: 파일EXCLUDED, bindingSOURCE_CANDIDATE. block-n: 파일SELECTED, compat_ioctl만EXCLUDED_BY_CONFIG. 실제 저장 결과와 현재 guard/Kbuild 조회 일치. |
| B02 | 충족 | loop y/m SELECTED, n EXCLUDED, 미지정 UNKNOWN; uinput-m module true/MODULE_LOAD, 미지정 UNKNOWN. 최신145에 실제 S4 회귀 포함. |
| B03 | 충족 | block/fops.c:778 동일ID. y SOURCE_CANDIDATE, n EXCLUDED_BY_CONFIG, 미지정 SOURCE_CANDIDATE+GUARD_UNRESOLVED. |
| B04 | 충족 | FEATURE=m에서 DEMO=y/m: ENABLED 양쪽 활성, REACHABLE 제외→활성. build.module false→true/MODULE_LOAD. S1 2후보 보존 및 현행 test_config_kbuild 회귀 승인. |
| B05 | 충족 | 최신 독립145PASS 중 물리 행11개. 18 Clang 입력 별도. st.c:4607 객체/show 복구, 기존33 레코드 guard만 수정. LF/CRLF 지원. |
| B06 | 충족 | include/-include/sinclude의 추가/제거/module 영향은 UNKNOWN/module null, KBUILD_UNRESOLVED_INCLUDE. 후보를 임의 삭제하지 않음. |
| C01 | 충족 | nvram_misc_fops.unlocked_ioctl=nvram_misc_ioctl: NVRAM=y SELECTED/CONDITIONAL, n EXCLUDED/INTERFACE_EXCLUDED; binding/ID 유지. |
| C02 | 충족 | lo_fops.ioctl=lo_ioctl: BLK_DEV_LOOP y SELECTED, n EXCLUDED. m MODULE_LOAD, missing UNKNOWN은 기존 S4 승인 회귀. |
| C03 | 충족 | inet_stream_ops.connect, tcp_prot.sendmsg 후보 보존; INET=n도 UNKNOWN. COMPAT=n은 inet_stream_ops.compat_ioctl만 제외. |
| C04 | 충족 | fs/proc/cmdline.c:16 proc_create_single→cmdline_proc_show 연결; cpuinfo_op.show=c_show(:244)는 SOURCE_CANDIDATE/registration UNKNOWN. |
| C05 | 충족 | cma_debugfs_fops.read=debugfs_attr_read(:32), SOURCE_CANDIDATE/CONDITIONAL, HANDLER_TARGET_UNRESOLVED. CMA_DEBUGFS=n도 파일UNKNOWN으로 보존. |
| C06 | 충족 | v9fs_attr_cache.show=caches_show(:579), 9p-builtin-on 활성/CONDITIONAL, 9p-module-off EXCLUDED_BY_CONFIG. 기존 객체의 show 연결을 보완한 사례. |
| C07 | 충족 | gadgets_ops.make_group=gadgets_make(:1908), USB_LIBCOMPOSITE y SELECTED, n EXCLUDED. raw &gadgets_make는 analysis.py에서 & 제거. |
| C08 | 충족 | kern_table[0].proc_handler=sysctl_numa_balancing(:1642), 파일SELECTED; NUMA_BALANCING=n은 binding만 제외. 기본 등록UNKNOWN. |
| C09 | 충족 | genl_ctrl_ops[0].doit=ctrl_getfamily(:1388): 기본 SELECTED/CONDITIONAL; NET=n은 UNKNOWN/CONDITIONAL. 후보·ID 유지. |
| C10 | 충족 | native 29 ioctl/63 read는 IMPLEMENTATION_UNVERIFIED. 84 sync_file_range2 분기는 EXCLUDED_BY_CONFIG, 대체 sync_file_range 분기는 보존. native327선언,326번호,설정상 비제외 선언306개. |
| C11 | 충족 | compat 3 read: y IMPLEMENTATION_UNVERIFIED, n EXCLUDED_BY_CONFIG, missing guard unresolved 문구. 222 sys_ni_syscall은 y UNIMPLEMENTED_ENTRY. compat448선언. |
| D01 | 충족 | 현재 cache block/bfq-iosched.c:7527~7536 BFQ_ATTR 10건 UNMODELED_INTERFACE_MACRO를 조회. 전체 해당 진단10,606건/863파일 공개. |
| D02 | 충족 | loop.c:2064 disk->fops=&lo_fops→2071 add_disk 지원; net/socket.c:1865 newsock->ops=sock->ops는 대상미확인. 현재 cache의 raw assignment와 저장 row 동일. |
| D03 | 충족 | 저장 files_summary61,721개에서 OTHER_ARCHITECTURE11,088/UNSUPPORTED_LANGUAGE118/NO_MODELED_INTERFACE_PATTERN29,670을 기계 조회. |
| D04 | 충족 | 초기 주석/문자열 오탐1,027레코드 제거는242파일 원문 검수. 인수 수정 최종 색인은 직전과 digest 외 동일. 물리 행은 st.c 한 파일+1객체/+1연산,33guard 교정. ABI775×3 전체필드 보존 승인. |
| E01 | 충족 | 기존 명령·원시 로그·환경·hash·데모와 승인 근거 존재. 최신 docs/sky-final-handoff 및 본 기준표 연결. |
| E02 | 후속 단계 | 로컬 자료는 준비됨. 최신 미커밋 결과의 업로드·수신 근거 없음. 이번 작업도 전송하지 않음. |
| T01 | 담당 범위 밖 | 최종 .config/compdb/동일 실행 산출물·실제 전체 TU 검증은 touch 범위. 현 sky 입력에서는 미확보/미검증. |
| T02 | 후속 단계 | sky README clean commit과 팀13수정 입력을 구별해 공개. 공동 통합의 동일 수정상태/설정/R-B01 버전 계약은 남음. |
| S0-BASE | 충족 | 원본29 보존, 원본 분석기28=main/sky376665...; 현재 sky5535...+검수된 미커밋 코드. README clean6612...이며 Pixel7 소스를 사용하지 않음. |
| S1-PAIR | 충족 | DISABLED n/y 후보21,비대상20 동일; EXTRA n/y 후보21,비대상19 동일; module 후보2. 저장 정상 exit0,메모리변조 exit1 확인. 현행145 및 최신 demo 재검수 연결. |

## 11계열의 실제 소스 연결

| ID | 원문·콜백 | 제외/미확인과 해석 한계 |
|---|---|---|
| C01 | drivers/char/nvram.c:495 `nvram_misc_fops.unlocked_ioctl=nvram_misc_ioctl` | NVRAM fragment는 ARM64 최종 유효 설정을 주장하지 않음. |
| C02 | drivers/block/loop.c:1762 `lo_fops.ioctl=lo_ioctl` | block/fops.c의 file_operations로 블록 장치 근거를 대체하지 않음. |
| C03 | net/ipv4/af_inet.c:1049 `inet_stream_ops.connect=inet_stream_connect`; net/ipv4/af_inet.c:1073 `inet_stream_ops.compat_ioctl=inet_compat_ioctl`; net/ipv4/tcp_ipv4.c:3085 `tcp_prot.sendmsg=tcp_sendmsg` | 상위 Kbuild 미해석 경로 때문에 UNKNOWN; INET=n을 EXCLUDED로 쓰지 않음. tcp_sendmsg target 미해결도 보존. |
| C04 | fs/proc/cmdline.c:16 `proc_create_single → cmdline_proc_show`; arch/arm64/kernel/cpuinfo.c:244 `cpuinfo_op.show=c_show` | REGISTRATION_PATH_NOT_FOUND_NOT_PROOF_OF_ABSENCE는 미등록 증명이 아님. |
| C05 | mm/cma_debug.c:32 `cma_debugfs_fops.read=debugfs_attr_read` | get=cma_debugfs_get과 read=debugfs_attr_read는 별개. 생성 open 함수 본문 및 get/set 간접 호출 미확인. |
| C06 | fs/9p/v9fs.c:579 `v9fs_attr_cache.show=caches_show` | 이 두 대표 설정은 9P_FS/9P_FSCACHE 둘 다 다름; 한 설정 변경 실험으로 표현하지 않음. |
| C07 | drivers/usb/gadget/configfs.c:1908 `gadgets_ops.make_group=&gadgets_make` | USB_CONFIGFS/CONFIGFS_FS만 변경한 fragment의 후보 유지와 직접 Kbuild 게이트를 구별. |
| C08 | kernel/sysctl.c:1642 `kern_table[0].proc_handler=sysctl_numa_balancing` | HANDLER_TARGET_UNRESOLVED 및 등록 경로 미발견을 실제 부재로 바꾸지 않음. |
| C09 | net/netlink/genetlink.c:1388 `genl_ctrl_ops[0].doit=ctrl_getfamily` | 상위 미해석 Kbuild 경로 때문에 UNKNOWN. 등록 가능성/실제 접근 성공 아님. |
| C10 | include/uapi/asm-generic/unistd.h:110/206/265/269 (native29/63/84) | 선언/매크로/root/구현 출현은 별개. weak alias·최종 링크 및 호출 성공 미확인. |
| C11 | arch/arm64/include/asm/unistd32.h:20/458 (compat3/222) | 미구현 엔트리와 소스 구현 후보 미확인을 구별. 최종 ABI 호출 성공 아님. |

## 조사 수치와 단위

Git 추적79,048파일 중 조사61,721파일. TARGET46,547(그 중 C/H42,882), 다른 아키텍처 분류11,088, host/docs/sample4,086.
총4,592,371레코드; 객체402,586, 지원 연산 필드22,864, 함수 레코드304,021, 호출2,213,556, 진단169,895.
구조체/계열별 수치는 객체·연산 필드다. 함수 레코드는 고유 함수 수가 아니며 진단은 누락/취약점 수가 아니다.

| 모델 계열 | 객체 레코드 | 지원 연산 필드 |
|---|---:|---:|
| UNMODELED_STRUCT | 391,128 | 0 |
| block | 51 | 134 |
| configfs | 543 | 763 |
| file | 2,580 | 9,322 |
| filesystem | 118 | 222 |
| netlink | 654 | 919 |
| procfs | 118 | 514 |
| seq | 1,197 | 2,147 |
| socket | 82 | 1,163 |
| socket_family | 41 | 41 |
| socket_protocol | 83 | 187 |
| sysctl | 1,091 | 832 |
| sysfs | 4,900 | 6,620 |

debugfs는 별도 family enum이 아니며 주로 file 연산에 포함된다. 11검토 계열과 집계 enum 개수는 다르다.
파일 상태: PARSED2,704, PARSED_WITH_ERRORS10,508, NO_MODELED_INTERFACE_PATTERN29,670,
BUILD_OR_ABI_METADATA3,547, OUT_OF_SCOPE15,174, UNSUPPORTED_LANGUAGE118, PARSE_ERROR0, READ_ERROR0.
PARSED도 전역 layout 후처리 진단을 가질 수 있다. C_SYNTAX_UNRESOLVED는99,250진단/10,430파일,
POSITIONAL_LAYOUT_UNRESOLVED60,023/3,390, UNMODELED_INTERFACE_MACRO10,606/863,
UNMODELED_REGISTRATION_API16/16이다. 관련 파일 수는 reason/API별이고 서로 중복될 수 있다.
NO_MODELED_INTERFACE_PATTERN은 지원 패턴 미발견이지 인터페이스 부재 증명이 아니다.
직접 지원10종 매크로 audit은1,096파일4,744호출 모두 대응했다. 임의 wrapper/전체 CPP 완전성 증명이 아니다.

syscall 매크로 표현544, syscall root569, ABI 선언775(native327+compat448),
매칭 함수 레코드489, 구현 후보 출현746은 서로 다른 단위이며 합산하지 않는다.
native21제외/306비제외 및 compat의 y/n/missing 상태를 실제 선언과 연결했다.
최종 링크·weak alias·호출 성공은 미확인이다.

## 남은 범위

필수 증거 부족0은 위 sky 개인 기술 기준에 대해 독립 검수로 확인한 결과다. 일반 CPP/임의wrapper, 생성함수 본문/get·set 간접호출,
runtime ops, pointer array/cast NULL, 최종 .config 전체 분석은 남는다. LF/CRLF 지원, 단독CR은 명시적 오류다.
UNKNOWN은 미확인 근거가 있다는 뜻이며 EXCLUDED로 바꾸지 않았다. SELECTED/CONDITIONAL은 컴파일·등록·접근 성공이 아니다.
E02 실제 팀 공유/수신과 T02 공동 입력·버전(R-B01) 계약은 후속; T01 빌드/전체AST는 touch 범위다.
팀13수정 반영을 sky 개인 완료의 선행조건으로 추가하지 않았다. TODO의 sky 체크는 독립 검수 근거를 반영했고 공통/touch 항목은 그대로다.
최종 제출 묶음과 제출 파일 목록을 별도로 준비했다. 커밋·push·PR·merge·팀 전송은 하지 않았다.
