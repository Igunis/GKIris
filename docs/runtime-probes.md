# 기기 직접 열기 시험 절차

`probe-build`는 패키지의 제한된 C 실행기를 지정한 컴파일러로 빌드한다. `probe-run`은
`collect` 결과와 [probe catalog 예시](../examples/probes-shell-smoke.json)를 읽고 실제 ADB
shell 자식 프로세스에서 명시한 `openat` 또는 `getpid` 한 건씩 실행한다.

## 실행 절차

1. [수집 도구](runtime-collector.md)로 대상 기기의 ABI·커널 정보와 `/sys/kernel/notes`의 GNU build ID를 포함한 새 snapshot을 만든다. 제공된 `build.json`에 기록된 `vmlinux` 해시와 실행 바이너리의 build ID가 같으면 `MATCHED`, 다르면 `MISMATCH`, 자료가 부족하면 `UNKNOWN`이다. 예시 catalog의 소스 위치와 정상 사용 근거, 각 장치의 상태를 해당 빌드에 맞춰 검토한다.
2. 기기의 ABI에 맞는 Android NDK 컴파일러로 C 실행기를 빌드한다. 아래 컴파일러 경로는 예시이며 실제 NDK 경로로 바꾼다. 배포 명령은 ELF ABI와 동적 로더 경로를 확인해 일반 호스트 `cc`의 glibc 실행 파일을 거부한다.
3. probe 실행 전에 `probe-predict`로 예측을 별도 파일에 고정한다. 예시 catalog의 각 사전 조건을 확인한 뒤 해당 ID를 명시해 실행한다. 빌드 대응이 아직 증명되지 않았다면 `--allow-unverified-build`가 필요하며 결과의 `build_match`는 계속 `UNKNOWN`이다.
4. `probe-report`로 catalog·snapshot·예측·관측의 해시 일치를 확인하고 JSON·CSV·정적 HTML을 만든다. 정적 분석 결과의 ID와 연결할 때는 명세에 `target_id`를 넣고 `--analysis`를 지정한다. 동일 빌드의 정적 바이너리 근거가 있다면 `--build`, `--vmlinux`와 `--linkage` 또는 `--syscall-link`를 함께 지정한다. ID 없이 자동으로 임의의 소스 후보를 연결하지 않는다.
5. `analysis-enrich`는 보고서에 기록된 입력 파일을 다시 읽어 보고서를 재생성한다. 재생성한 내용이 저장된 `report.json`과 다르면 관측을 정적 후보에 귀속하지 않고 오류로 종료한다.

```sh
export NDK_TARGET_CLANG=/actual/path/to/android-target-clang
PYTHONPATH=src python -m gki_surface.cli probe-build \
  --cc "$NDK_TARGET_CLANG" \
  --output output/probe/android-arm64/gki-probe

PYTHONPATH=src python -m gki_surface.cli probe-predict \
  --snapshot output/device-avd-001/snapshot.json \
  --catalog examples/probes-shell-smoke.json \
  --output output/probe/prediction-001.json

PYTHONPATH=src python -m gki_surface.cli probe-run \
  --snapshot output/device-avd-001/snapshot.json \
  --catalog examples/probes-shell-smoke.json \
  --prediction output/probe/prediction-001.json \
  --runner output/probe/android-arm64/gki-probe \
  --serial emulator-5554 \
  --output-dir output/probe/run-001 \
  --allow-unverified-build \
  --confirm-precondition null-open \
  --confirm-precondition zero-open \
  --confirm-precondition urandom-open \
  --confirm-precondition getpid

PYTHONPATH=src python -m gki_surface.cli probe-report \
  --snapshot output/device-avd-001/snapshot.json \
  --catalog examples/probes-shell-smoke.json \
  --prediction output/probe/prediction-001.json \
  --run output/probe/run-001/run.json \
  --output-dir output/probe/report-001
```

`--build /actual/build.json --vmlinux /actual/vmlinux`를 함께 주면 기록된 SHA-256과 두 GNU build ID를 대조한다. `MATCHED`일 때는 `--allow-unverified-build`가 필요 없다. 확인된 `MISMATCH`는 이 옵션으로도 우회되지 않는다. `--allow-unverified-build`는 `UNKNOWN` 상태에서 실행한 사실을 남기는 선택이며 다른 빌드와의 대응을 주장하지 않는다. build ID 일치는 실행 이미지의 대응 근거지만 `build.json`에 적힌 소스·설정의 출처 검증까지 자동으로 해결하지 않는다. `--confirm-precondition`은 명세에 적힌 사람이 확인해야 할 조건을 실행자가 확인했다는 기록이다. 상태 변경이 명세된 probe는 `--accept-state-change ID`도 필요하다. 지원 주체는 현재 ADB shell이며 System·Radio 명세는 실제 `service_name`을 요구하지만 실행 어댑터가 없어 `NO_TEST_CONTEXT`로 건너뛴다. 한 건이라도 건너뛴 run은 `PARTIAL`이다.

## 기록과 판정

`run.json`은 catalog·snapshot·실행기 SHA-256, ABI, 부팅 ID 대조, 각 probe의 실제 자격·반환값·errno·정리 상태를 저장한다. `commands.jsonl`과 `raw/`에는 ADB 배포, 실행, 삭제 명령과 원시 stdout/stderr를 남긴다. 명령 제한 시간 후 프로세스 종료를 2초 안에 확인하지 못하면 `reap_status=UNCONFIRMED`가 기록된다. 실행기는 `/data/local/tmp`의 무작위 이름으로 배포하고 실행 뒤 삭제를 시도한다. 삭제 실패는 진단으로 기록한다.

`prediction-001.json`은 수집기 자격 표본과 직접 열기의 경로 탐색·파일 mode 비트, SELinux enforcement, seccomp mode를 관측 전에 평가한다. POSIX ACL, SELinux allow 규칙, seccomp 필터 본문이 수집되지 않으면 관련 조건은 `UNKNOWN`이다. 현재 Android SELinux가 `Enforcing`이면 정책 digest만으로 허용을 추정하지 않는다. 명확한 소유자 mode 차단처럼 지원 조건이 입증된 경우에만 `DENY_IN_MODEL`을 기록한다. `ALLOW_IN_MODEL`도 모델 범위의 허용이며 드라이버 내부 검사나 실제 open 성공을 보장하지 않는다.

`report-001/`에는 `report.json`, `report.csv`, `report.html`이 생성된다. 정적 소스 연결, 대상 바이너리 포함, 기기 노드 존재, 예측, 관측을 분리해 표시한다. 정적 후보의 컴파일 근거만 있으면 바이너리 포함은 `UNKNOWN`이다. 선택적 바이너리 입력을 주면 보고서는 run에 기록된 기기·`vmlinux` GNU build ID 일치를 다시 검증하고 분석·빌드·`System.map` 해시, 빌드 실행 기록의 `.config`·컴파일 DB·산출물 계약을 확인한다. run이 `COMPLETE`이고 상태 변경 진단이 없을 때, 빌트인 핸들러의 유일한 심볼 또는 실행 ABI의 syscall ELF 슬롯이 확인된 대상에만 해당 근거를 표시한다. 핸들러 심볼은 연산 필드의 최종 재배치를 증명하지 않는다. 보고서는 실행 명령 ID·키와 원시 stdout/stderr 경로·크기·SHA-256을 `run.json`과 대조한다. 파일이 없거나 바뀌면 `raw_evidence` 상태를 표시하고 그 관측은 접근제어 예측과 비교하지 않는다. 이 검사는 함께 편집된 run 기록의 진위를 증명하지 않는다. `EACCES`·`EPERM`만으로 거부 원인을 정하지 않으며, 예측·관측 불일치는 독립 검토 대상으로 표시한다. 다른 errno의 실패와 부팅 상태가 바뀐 run도 접근제어 모델과의 일치·불일치를 판정하지 않는다.

실행기 출력은 `gki-probe/1` 문맥·결과 두 JSON 줄이다. 문맥에는 같은 실행 프로세스의 UID/GID 네 값, supplementary groups, CapEff, SELinux context, seccomp mode, namespace와 PID가 들어간다. 수집기의 전후 자격 표본과 비교해 `MATCHED`·`MISMATCH`·`UNKNOWN`을 별도 기록한다. 이는 실제 System·Radio 서비스의 문맥 검증을 대신하지 않는다.

`SUCCESS`는 지정한 경로·flag·시점의 `openat` 또는 `getpid` 반환을 뜻한다. `FAILURE`에는 실제 errno를 남긴다. `TIMEOUT`, `SKIPPED`, `TOOL_ERROR`는 대상 연산의 접근 거부와 구분한다. `EACCES`나 `EPERM`만으로 DAC 또는 SELinux 원인을 확정하지 않는다. host 측 타임아웃은 원격 프로세스 종료를 확증하지 못하며 실행기 자체의 alarm과 원격 삭제 결과를 함께 검토한다.

실행기는 텍스트상 `/dev` 하위 경로와 snapshot에서 확인된 문자·블록 장치만 대상으로 한다. 경로의 각 중간 요소를 `O_PATH|O_DIRECTORY|O_NOFOLLOW`로 열고 마지막 요소에도 `O_NOFOLLOW`를 적용해 symlink 경유를 거부한다. 최종 열기에는 `O_CLOEXEC`·`O_NOCTTY`와 선택적 `O_NONBLOCK`을 사용한다. `read`, `write`, `read_write`는 **열기 flag**이고 파일에 데이터를 읽거나 쓰지 않는다. 임의 ioctl·syscall 번호·인자는 실행하지 않는다. 현재 GKI의 `null_fops`, `zero_fops`, `urandom_fops`에는 직접 `.open` 콜백이 없으므로 이 예시의 `openat`만으로 해당 fops의 `read` 콜백이 실행됐다고 연결하지 않는다. 예시의 `/dev/null`, `/dev/zero`, `/dev/urandom`과 `getpid`는 배선 점검용이며 특정 AVD·빌드의 3개 인터페이스와 1개 syscall 통합 시연 완료 증거가 아니다.

## 검증 범위

자동 시험은 호스트 실행기의 성공·실패·타임아웃, 경로 이탈 거부, 모의 ADB의 배포 실패,
부팅 변화, 자격 불일치, 보고서 입력 해시와 HTML escape를 확인한다. 실제 Android 기기에서
얻은 관측은 저장소에 포함하지 않는다. System·Radio 실행 문맥과 SELinux 정책 규칙의
허용 여부는 현재 실행 어댑터의 지원 범위가 아니다.
