# 작업 요약과 인계 상태

> 이 문서는 초기 팀 환경의 역사 기록이다. 아래 로컬 수정13개·58시험·output 경로를 현재 sky 입력/수치로 읽지 않는다.
> 현재 다운로드한 GKI의 빌드·전체 소스 색인·AST 진행과 남은 완료 조건은 [로컬 검증](local-verification-20261117.md) 및 [구현 완료 추적](IMPLEMENTATION_STATUS.md)을 따른다.
> 현재 sky는 README clean 원본(팀13 미반영)을 사용했고145시험은 최신 독립 검수에서 통과했다.
> [현재 인계](sky-final-handoff.md) · [개인 1차 기준 대조](sky-phase1-acceptance.md). 개인 기준 대조는 [독립 검수](evidence/phase1-final-20261029/REVIEW.txt) 통과. [쉬운 제출 요약](sky-submission.md).

## 목표

GKI `common` 소스 전체의 사용자 공간 인터페이스 후보를 보존하고, 선택한 `.config`에서 파일 포함 여부, 연산 구조체와 핸들러 연결, 등록·생성 경로, 남은 실행 조건을 **별도 상태**로 설명한다. 정적 경로 발견은 실제 기기의 등록 성공이나 앱의 접근 성공을 뜻하지 않는다.

## 구현한 내용

- `source.py`: Tree-sitter C 색인, 비활성 전처리 분기의 후보·조건, 구조체 초기화·대입·호출·매크로, 파일별 해시 및 재시작 가능한 SQLite 캐시.
- `config.py`, `kbuild.py`: `CONFIG=y/m/n`, `IS_ENABLED`, `IS_REACHABLE` 및 지원 가능한 Kbuild 선택식의 평가. 해석하지 못한 Make 조건은 미확인으로 남김.
- `rules.py`, `syscalls.py`: fops/ioctl, 익명 FD, 블록 장치, 소켓, procfs·debugfs·seq, sysfs·configfs, sysctl, Netlink, ARM64/AArch32 syscall 테이블의 후보와 등록 규약.
- `build.py`, `semantic.py`: 최종 설정·컴파일 명령·산출물·Git 변경 상태의 수집, Clang AST를 이용한 타입·필드 연결과 제한된 스텁 확인.
- `analysis.py`, `report.py`, `cli.py`: 빌드/핸들러/등록/스텁의 개별 판정, 근거 조회와 요약 JSON·Markdown 출력. 명령은 `index`, `build-import`, `ast`, `analyze`, `explain`, `summary`, `report`.
- `tests/`: 작은 테스트 소스와 실제 GKI의 Binder, eventfd, procfs, sysctl, Netlink, 블록 장치, 소켓, configfs 등 수동으로 확인한 연결 사례.

이는 계열별 **초기 모델 구현**이다. 모든 커널 관용구, 동적 함수 포인터 연결, 최종 바이너리 생존을 완전히 증명하는 구현은 아니다.

## 실제 수행·검증 현황

| 항목 | 현재 확인한 결과 |
|---|---|
| 소스 기준 | `android14-6.1` `common`, HEAD `6612ef9d0b09420469e261578372ab3cc9aa9cf1` |
| 로컬 소스 상태 | 이미 수정 표시가 있던 커널 파일 13개 보존. 입력 기록에 diff와 파일 해시 포함 |
| 전체 소스 색인 | `output/phase1/source-index.json` 생성 완료(967,759,015바이트). 생성 파일은 Git 추적 제외 |
| 설정 입력 | `output/phase1/build-unverified.json` 생성. 최종 설정 기록은 있으나 컴파일 명령 0개, `BUILD_NOT_VERIFIED` |
| 기준 빌드 | 첫 시도는 `bpf/resolve_btfids` 생성 단계에서 실패. 후속 시도의 성공을 증명하는 compilation database는 현재 없음 |
| 회귀 시험 | 디렉터리 이동 후 58개 시험 통과. 제공된 Clang을 지정한 실행에서는 건너뛴 시험 없이 통과 |
| 전체 최종 분석 | `analysis.json`·독립 검토 결과는 아직 없음 |

첫 빌드 실패 원인은 확정하지 않았다. Windows 드라이브의 대소문자 비구분 문제는 가능성 중 하나일 뿐이다. 다른 호스트나 파일시스템에서 동일 증상이 재현되는지 확인해야 한다.

## 해석 시 주의

- `source-index.json`은 소스 후보 목록이지, 빌드된 바이너리의 인터페이스 전체 목록이 아니다.
- `BUILD_NOT_VERIFIED`에서 `.config`만 근거로 파일·함수의 실제 컴파일 또는 링크를 단정하면 안 된다.
- 현재 모델의 `PATH_FOUND`·`CONDITIONAL`은 코드상 경로이며, 모듈 로드·장치 매칭·probe·마운트 성공 여부는 별도 조건이다.
- 등록 경로를 못 찾았다는 이유만으로 인터페이스 부재를 증명하지 않는다.
- 분석기 출력의 알려진 한계와 재현 명령은 [phase1-analyzer.md](phase1-analyzer.md)를 기준으로 한다.

## 다음 단계

[TODO.md](../TODO.md)에 touch의 기준 빌드·AST 작업과 sky의 소스 후보·설정 분석 작업을 독립적으로 분리했다. 등록 경로 통합과 최종 평가는 이 두 산출물을 받은 뒤 진행할 후속 작업이다.
