# AVD·기기 메타데이터 수집

`collect`는 지정한 ADB serial에서 `/dev` 메타데이터와 수집기 프로세스의 자격을 읽어 저장한다. 정적 후보 목록을 입력으로 요구하지 않는다. 현재 구현은 기기에서 probe를 실행하거나 System·Radio의 접근 가능성을 판정하지 않는다.

사용자는 Android Studio의 Pixel 7 계열 AVD를 향후 검증 후보로 제시했다. AVD의 하드웨어 프로필과 시스템 이미지는 별도 구성 요소이므로 이름만으로 실제 Pixel 7 벤더 커널이나 현재 ARM64 GKI 빌드와 대응시키지 않는다. `kernel_machine`, `kernel_release`, Android build fingerprint와 ABI 속성을 함께 확인한다. [Android AVD 구성 설명](https://developer.android.com/studio/run/managing-avds)

## 실행

AVD를 시작하고 ADB 연결을 준비한 뒤 실제 serial을 지정한다. 아래 `emulator-5554`는 예시다.

```sh
adb devices -l
PYTHONPATH=src .venv-local/bin/python -m gki_surface.cli collect \
  --adb /home/igunis/Desktop/tools/platform-tools/adb \
  --serial emulator-5554 --output-dir output/device-avd-001
```

출력 디렉터리는 새 경로여야 한다. `--serial`은 필수이며 자동으로 첫 기기를 선택하지 않는다. `adb root`, remount, 재부팅, 앱 설치·파일 배포를 수행하지 않는다. 명령은 PTY를 끈 `adb shell -T`로 실행해 종료 코드와 stdout/stderr를 구분한다. [ADB 명령 규약](https://android.googlesource.com/platform/packages/modules/adb/+/refs/heads/main/docs/user/adb.1.md)

기본 범위는 `/dev`이며 파일시스템 경계를 넘지 않고 symlink를 따라가지 않는다. 중첩 mount를 조사하려면 `--root /dev --root /dev/pts`처럼 명시한다. 명령별 시간 제한 10초, 전체 300초, 명령 stdout+stderr 합계 1MiB, 객체 2,000개가 기본이다. `--timeout`, `--duration`, `--max-bytes`, `--max-objects`로 조정한다. 제한에 걸린 부분은 결과에서 확인할 수 있다.

## 결과와 해석

- `snapshot.json`: 조사 범위, 시작·종료 시각, 기기 식별, 부팅 ID 전후, 객체 메타데이터, 수집기 자격 표본과 누락·충돌 사유.
- `commands.jsonl`: 명령별 argv, 종료 코드, 실행 시간, 제한, 출력 파일 해시와 `reap_status`. 완료된 명령마다 추가하며 중단된 명령도 정리 후 기록한다. 시간·출력 제한에 걸린 프로세스는 종료를 요청한 뒤 최대 2초만 기다리고, 종료 확인 실패는 `UNCONFIRMED`로 남긴다.
- `raw/`: 명령별 stdout·stderr 원문. 타임아웃이나 출력 제한은 잘린 상태로 표시한다.

객체는 종류, mode, UID/GID, inode, filesystem device, major/minor, SELinux 라벨을 기록한다. 지정한 `/dev` root의 상위 디렉터리도 `path_ancestors`에 별도로 기록해 직접 open의 경로 탐색 검토에 쓴다. 문자·블록 장치의 sysfs 및 driver 경로는 별도 관측이다. 메타데이터 읽기 성공은 `PRESENT`, 실패는 `UNKNOWN`이며 `ENOENT`처럼 보이는 오류 문구만으로 `ABSENT`를 추정하지 않는다. 링크와 장치 노드 존재는 드라이버 기능의 실행 성공을 뜻하지 않는다.

`/proc/modules`에서 읽은 모듈 목록과 원문을 함께 보존한다. 빈 목록, 읽기 실패, 파싱 실패를 구분한다. 내장 드라이버는 이 목록의 누락으로 판단하지 않는다. `/sys/kernel/notes`의 원시 출력과 GNU build ID도 수집해 제공된 `vmlinux`와 별도 대조할 수 있다. 읽기 실패나 build ID 부재는 `UNKNOWN`이다. SELinux enforcement와 읽을 수 있는 정책의 SHA-256도 기록하지만 정책 허용 규칙을 해석하지는 않는다.

수집기 자격 표본은 하나의 shell PID를 기준으로 `/proc/<pid>/status`, SELinux context, namespace 링크를 읽는다. `Uid`·`Gid`에는 real/effective/saved/filesystem ID를 보존하고 groups, capabilities, seccomp mode·filter count, NoNewPrivs를 별도 기록한다. seccomp mode와 filter count만으로 실제 필터 내용을 아는 것은 아니다. 수집 전후 자격·namespace, enforcement, 부팅 세션이 달라지면 진단한다. 순차 수집은 원자적 스냅샷이 아니며 모든 하위 명령의 동일 자격을 증명하지 않는다. 이후 probe는 실제 실행 위치의 자격을 다시 기록해야 한다.

범위 내 수집 완료는 `COLLECTED_WITHIN_SCOPE`, 실패·제한·누락은 `PARTIAL`이다. CLI는 각각 0과 2를 반환한다. 부분 결과도 원시 기록과 함께 저장한다. 후속 [probe 실행 도구](runtime-probes.md)는 별도 명령이며, 실제 기기 실행과 System·Radio 문맥 확보, 정적 빌드 대응 판정, DAC·SELinux 예측은 여전히 미완료다.

## 현재 검증 범위

2026-11-06에 모의 ADB·로컬 프로세스 시험 17개를 통과했다. 명령 실패, 없는 실행 파일, 타임아웃, 출력 제한, 자식 프로세스 정리, 명령 인자 quoting, 실제 shell PID 수집, 잘못된 원문, 수집 상한, 재부팅·자격·enforcement 변경을 포함한다. 기존 시험을 포함한 `tests` 361개, `baselines` 9개, `evaluation` 21개, 총 391개가 통과했다. 실패·오류·건너뜀은 0개이며 `output/runtime-20261106/`에 로그를 보관한다.

없는 ADB 실행 파일을 지정한 CLI 실행은 의도대로 종료 코드 2와 `PARTIAL` 스냅샷을 남겼다. 이는 실제 기기 시험이 아니다. 현재 세션에서 AVD를 생성·시작하거나 실제 ADB에 접속하지 않았다.

패키지는 `output/runtime-20261106/dist/gki_surface-0.1.0-py3-none-any.whl`이며 SHA-256은 `5f505c8ea77394eb8801622f4b4dc183525f5e126ae9b5501f68352e853ea5ba`다. 별도 경로 설치 후 `collect --help`, 없는 실행 파일의 부분 실패 처리, 패키지·작업 트리의 Python 소스 일치를 검증했다.
