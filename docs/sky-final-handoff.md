# sky 1차 기술 인계

2026-10-29 · 개인 기술 완료 기준 검수 통과 · 최종 제출 자료 준비 · 커밋·push·팀 전달 보류

처음 읽는 분은 [쉬운 제출 요약](sky-submission.md)을 먼저 읽는다.

**넘기는 내용**

- 검수된 분석기 코드와 시험, 작은 CLI 데모.
- [30개 완료 기준과 11개 계열의 실제 사례](sky-phase1-acceptance.md).
- [개인 완료 기준의 독립 검수](evidence/phase1-final-20261029/REVIEW.txt)와 [제출용 증거 사본](evidence/phase1-final-20261029/EVIDENCE_INDEX.md).

개인 기준은 충족27·필수 보완0·후속2·담당 밖1이다. 전체 시험145개는 실패·오류·건너뜀0으로 검수됐다.
61,721파일의 전체 조사, 11계열의 후보·제외·미확인 근거, ABI775선언(native327+compat448)을 정리했다.
시험·전체 색인·ABI의 기존 독립 검수 결과를 재사용했으며 이번 제출 정리에서 전체 분석을 반복하지 않았다.

**입력과 버전**

| 항목 | 값 |
|---|---|
| 분석기 | sky HEAD `5535ba39d570fed05d0d5f7b635108a5f4cdba67` + 검수된 미커밋 코드·시험 + 제출 문서 |
| 커널 | common `6612ef9d0b09420469e261578372ab3cc9aa9cf1`, 검수 당시 Git clean |
| 입력 차이 | README 커밋 원본. 팀 로컬 수정13개 미반영. Pixel7 기기용 빌드 입력과 구별 |
| 대상 | ARM64 및 AArch32 compat |
| 설정 | 작은 시험/fragment 및 ABI y/n/missing. 실제 최종 `.config`는 미확보 |
| 확인 환경 | WSL Ubuntu, Python3.12.3, tree-sitter0.25.2, tree-sitter-c0.24.1, ijson3.4.0.post0 |

**상세 수치와 마지막 수정**

[집계 원본 사본](evidence/phase1-final-20261029/METRICS.json): 객체402,586, 지원 연산 필드22,864, 함수 레코드304,021,
호출2,213,556, 진단169,895. 총4,592,371레코드다. 함수 레코드는 고유 함수 수가 아니다.
syscall 매크로 표현544·root569·ABI 선언775·구현 후보 출현746은 서로 다른 단위다.

마지막 물리 행 수정은 `st.c:4607`의 `dev_attr_defined.show=defined_show` 객체1개·연산1개를 복구하고 기존33개 레코드의 guard만 교정했다.
다른 파일의 기존 레코드와 ABI775선언×3설정의 전체 필드는 보존됐다.
[물리 행 검수](evidence/physical-line-fix-review-20261029.txt)와 [해당 근거](evidence/physical-line-fix-20261029.json)를 참고한다.
직접 지원10종 매크로4,744호출 대응과 별도18개 Clang 입력 확인은 제한된 검증이며 임의 wrapper나 전체 커널 AST 검증은 아니다.

**큰 산출물의 보관 위치**

커널 소스·전체 색인·SQLite 캐시와 모든 과거 원시 로그는 ZIP/Git 제출 대상에서 제외했다.
아래는 sky의 WSL 로컬 위치이며 받는 사람의 PC에서 바로 열리는 링크가 아니다.

```text
소스: /home/sky/android-kernel/readme-common-6612ef9d0b09
산출물: /home/sky/android-kernel/sky-source-physical-line-fix-final-6612ef9d0b09/
  source-index.json
  source-cache.sqlite
  abi_y.json / abi_n.json / abi_missing.json
```

source-index SHA256: `a515d03c00976eb7c9e48587774c30a141ceb23095fbad178291b4fe0d12de89`

cache SHA256: `2238b3b63466a72c5f3e9bffdd27cce07ecce9543858637bfaea7d3c4de0686c`

source_digest: `ad775a4318d24cfe0c23b53f9f9209e39255e143c358b6262bc3fa7bb6fef3e3`

extractor_digest: `3d1f40e943b64eb2a3cf2f2469188ca60ae28b0b5cb219cff7945252bc953d02`

extractor_digest는 모든 코드·시험의 해시가 아니다. 제출 ZIP의 파일별 해시는 ZIP 안의 `PACKAGE_MANIFEST.json`에 별도로 있다.

**재현과 남은 범위**

작은 데모와 실제 common 표본 시험은 [데모 안내](sky-demo.md), 전체 CLI 사용법은 [분석기 안내](phase1-analyzer.md)를 따른다.
데모의 21후보는 시험용 소스의 수치다. 현재의145시험 결과는 실제 common·Clang 조건이 갖춰진 이전 실행의 결과이며, 입력 없이 건너뛴 시험을 동일한 통과로 세면 안 된다.

- E02: 제출 자료를 준비했다. 브랜치 업로드·팀 수신은 아직이다.
- T02: 통합 시 소스 커밋·팀 수정13개·설정·아키텍처·R-B01 버전 계약을 맞춰야 한다.
- T01: 실제 빌드·동일 실행의 최종 `.config`/compdb/산출물·전체 AST 확인은 touch 담당이며 현 sky 결과에서는 미검증이다.

임의 wrapper/전체 CPP, 생성 함수 본문·간접 호출, runtime ops·pointer array/cast NULL 등 지원 밖 경로는 미확인이다.
LF/CRLF는 지원하고 단독CR은 명시적 오류다. `UNKNOWN`을 제외로 바꾸지 않는다.
`SELECTED`/`CONDITIONAL`은 컴파일·등록·실기기 접근 성공이 아니다.
