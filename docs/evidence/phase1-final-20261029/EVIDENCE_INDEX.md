# 제출본에 포함한 검수 근거

처음 읽는 분은 [쉬운 제출 요약](../../sky-submission.md)만 먼저 읽으면 됩니다.
아래 파일은 2026-10-29 검수 당시 자료의 원본 사본입니다. 과거의 “검수 대기”나 로컬 절대 경로는 당시 기록으로 보존했습니다.

| 파일 | 확인할 내용 |
|---|---|
| [REVIEW.txt](REVIEW.txt) | 개인 완료 기준·문서 정리의 독립 검수 결론과 한계 |
| [REVIEW_RESULT.json](REVIEW_RESULT.json) | 충족 27·필수 보완 0, 후속 2·담당 밖 1의 기계 판독 결과 |
| [CRITERIA.json](CRITERIA.json) | 기존 30개 요구사항, 실제 사례, 기대·관측 결과의 대응 |
| [SOURCE_EXAMPLES.json](SOURCE_EXAMPLES.json) | 대표 후보 29개의 ID·원문·설정·판정 근거 |
| [INDEPENDENT_CHECK.json](INDEPENDENT_CHECK.json) | 검수자가 현재 소스·캐시·조건식과 다시 대조한 결과 |
| [METRICS.json](METRICS.json) | 전체 조사 집계와 수치의 단위 |
| [INPUT.json](INPUT.json) | 검수 당시 커널 상태와 대표 입력 해시 |
| [PROVENANCE.json](PROVENANCE.json) | 사본의 원래 위치와 SHA256 |

이 파일들은 코드·시험·실행 안내와 함께 제출할 수 있는 요약 증거입니다.
커널 소스, 수 GB의 전체 색인·SQLite 캐시, 모든 과거 원시 로그는 이 제출본에 포함하지 않습니다.
JSON 안의 원래 로컬 경로는 출처 기록이며 받는 사람의 PC에서 그대로 열리는 경로가 아닙니다.
필요한 전체 산출물의 원래 위치와 해시는 [기술 인계](../../sky-final-handoff.md)에 있습니다.
실제 소스를 이용한 재현은 별도 common 입력을 준비하고 [실행 안내](../../sky-demo.md)를 따릅니다.
