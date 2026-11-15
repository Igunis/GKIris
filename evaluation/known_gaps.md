# 독립 검토에서 확인한 분석 누락

## `random_fops`와 `memory_open`의 간접 연결

2026-11-06: 아래에서 기록한 지정 배열 원소와 지역 별칭 경로를 구현했다. `source.py`는 `[8]` 같은 배열 designator와 원소별 설정 조건을 보존하며, `array_flow.py`와 `analysis.py`는 `dev = &devlist[minor]` 후 `filp->f_op = dev->fops`를 연결한다. 근거에 배열 인덱스·선택 행·대입 행을 남기고 minor 일치, 장치 노드 존재와 open 성공 조건을 유지한다.

새 회귀 시험은 지정·암묵 인덱스, 위치·지정 필드 초기화, 설정 제외, 별칭 사슬, 무조건/조건부 덮어쓰기, 미확인 값으로의 덮어쓰기, 사용 이후 대입, 중복 슬롯 초기화를 대조한다. 사용자 커널의 원본 `mem.c`·`random.c`로 `random_fops.unlocked_ioctl`의 조건부 등록 경로와 제외된 `mem_fops`의 비활성 경로를 확인했다. 함께 발견한 `__maybe_unused`/`__always_unused` 객체 이름 오독도 수정했다. 이후 저장 방식·대규모 탐색·산출물 목록 보완을 포함한 전체 시험은 `tests` 344개, `baselines` 9개, `evaluation` 21개, 합계 374개가 통과했다. 실행 로그는 `output/implementation-20261106-LQn0x3/{tests-final,baselines-final,evaluation-final}.log`에 있다.

이 지원은 원본에 나타난 배열 원소와 함수 내 단순 별칭·멤버 대입의 구조적 후보 연결이다. 임의 포인터 산술, 루프의 값 변화, 객체 수명이나 runtime points-to를 증명하지 않는다. 조건부 원소 뒤의 암묵 인덱스가 확정되지 않으면 인덱스를 추정하지 않는다. 독립 holdout으로 재분류하지 않고 개발용 `PILOT-CHAR-001`을 유지한다.

### 최초 발견 당시 기록

고정한 GKI 소스의 `drivers/char/mem.c`에서는 `devlist[8]`이 `random_fops`를
참조한다(715행). `memory_open`은 `dev = &devlist[minor]`(731행)로 항목을
선택하고 `filp->f_op = dev->fops`(735행)로 연산 구조체를 교체한다.
`memory_fops.open = memory_open`(744–745행)이며 `chr_dev_init`의
`register_chrdev` 및 `fs_initcall`에서 이 열기 경로가 출발한다(762, 787행).

최초 분석기의 파일 부분집합 시험에서 `random_fops.unlocked_ioctl` 후보와
`random_ioctl` 연결은 발견되지만 등록 경로는 `UNKNOWN`이다. 원인은
`dev`라는 지역 별칭을 `devlist[minor]`의 개별 원소까지 전파하지 못하는
구조적 경계로 보인다. 색인에는 `devlist` 전체의 참조 목록이 있으나 각
원소의 설정 분기·인덱스가 분리되지 않았다. 전체 배열에서 참조한 모든
fops를 무조건 연결하면 `CONFIG_DEVMEM`, `CONFIG_DEVPORT`, `CONFIG_PRINTK`
등으로 제외된 항목까지 잘못 연결할 수 있으므로 그렇게 보정하지 않는다.

이때 후속 통합 요구사항은 **배열 원소별 인덱스·전처리 조건 → 별칭 선택 → fops 대입**을
근거로 연결하고, 선택된 minor와 장치 노드 생성·열기 조건을 남기는 것이었다.
경로 미발견을 등록 불가능으로 표현하지 않는 원칙은 유지한다.
