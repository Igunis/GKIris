# 독립 검토에서 확인한 분석 누락

## `random_fops`와 `memory_open`의 간접 연결

고정한 GKI 소스의 `drivers/char/mem.c`에서는 `devlist[8]`이 `random_fops`를
참조한다(715행). `memory_open`은 `dev = &devlist[minor]`(731행)로 항목을
선택하고 `filp->f_op = dev->fops`(735행)로 연산 구조체를 교체한다.
`memory_fops.open = memory_open`(744–745행)이며 `chr_dev_init`의
`register_chrdev` 및 `fs_initcall`에서 이 열기 경로가 출발한다(762, 787행).

현재 분석기의 파일 부분집합 시험에서 `random_fops.unlocked_ioctl` 후보와
`random_ioctl` 연결은 발견되지만 등록 경로는 `UNKNOWN`이다. 원인은
`dev`라는 지역 별칭을 `devlist[minor]`의 개별 원소까지 전파하지 못하는
구조적 경계로 보인다. 색인에는 `devlist` 전체의 참조 목록이 있으나 각
원소의 설정 분기·인덱스가 분리되지 않았다. 전체 배열에서 참조한 모든
fops를 무조건 연결하면 `CONFIG_DEVMEM`, `CONFIG_DEVPORT`, `CONFIG_PRINTK`
등으로 제외된 항목까지 잘못 연결할 수 있으므로 그렇게 보정하지 않는다.

후속 통합에서는 **배열 원소별 인덱스·전처리 조건 → 별칭 선택 → fops 대입**을
근거로 연결하고, 선택된 minor와 장치 노드 생성·열기 조건을 남겨야 한다.
분석기가 이 패턴을 지원하기 전까지 경로 미발견을 등록 불가능으로 표현하지
않는다. 이 사례는 개발용 `PILOT-CHAR-001`이며 독립 보류 표본이 아니다.
