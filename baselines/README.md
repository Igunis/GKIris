# 독립적인 텍스트 검색 기준선

`lexical.py`는 `gki_surface`를 import하지 않는다. C 파일에서 지정된 `.field = handler` 텍스트를 찾아 근처 구조체 선언을 객체 이름으로 **추측**하는 B0 기준선이다. 이 결과는 인터페이스가 빌드·등록되거나 사용자 공간에서 접근 가능하다는 판정이 아니다.

```sh
cd /mnt/d/ssa_android_kernel/gki-surface-analyzer
python3 -m unittest baselines.test_lexical -v
python3 -m baselines.lexical --source ../environ/android-kernel-gki/common \
  --file fs/signalfd.c --file fs/proc/version.c \
  --file drivers/char/random.c --file drivers/char/mem.c \
  --output output/phase1/lexical-pilot.json
```

예상되는 한계: 비활성 `#if`도 읽고, Kbuild·설정·등록 경로를 평가하지 않는다. 매크로로 만들어지는 procfs 항목이나 함수 간 위임은 놓칠 수 있다. `object_guess`는 최근 구조체 선언을 기반으로 한 추측이며 정확한 객체 연결의 근거가 아니다. 따라서 비교 시 **지원 범위와 판단 불가량**을 함께 보고한다. BigMAC이나 Doom의 재구현이 아니라 이 프로젝트 내부의 단순 기준선이다.

첫 시험에서는 위 C 파일 4개에서 필드/핸들러 텍스트 연결 29건을 찾았다. 개발용 사례 중 `signalfd_fops.read`와 `random_fops.unlocked_ioctl`은 찾았고, `proc_create_single("version", ...)` 방식의 procfs 사례는 찾지 못했다. 이는 기준선의 동작 확인이지 정확도 평가가 아니다. 또한 앞의 두 건도 객체 생성·등록을 증명한 것은 아니다.

추후 B1 기준선에서 검증된 최종 `.config`의 명백한 전처리 조건만 제한적으로 필터링한다. B0와 B1의 입력·지원 범위를 동일하게 기록한 다음, 고정된 독립 사례집과 비교한다.
