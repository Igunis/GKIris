# Documentation

English | [한국어](#한국어)

Start with the [main README](../README.md) for installation and a first analysis run. The
documents in this directory describe the analyzer internals, evidence model, and optional runtime
observation tools in more detail.

| Document | Description |
| --- | --- |
| [Architecture](../ARCHITECTURE.md) | Directory layout, module responsibilities, analysis flow, and output files |
| [Analyzer guide](phase1-analyzer.md) | Source indexing, configuration handling, build and ELF evidence, and result states |
| [Runtime collector](runtime-collector.md) | Metadata collection for `/dev` nodes and the process running the collector |
| [Runtime probes](runtime-probes.md) | Direct `openat` probes and observation reports |
| [Evaluation](../evaluation/README.md) | Case selection, manual labels, validation results, and reproduction commands |
| [Independent baselines](../baselines/README.md) | Lexical search and limited configuration-filter comparisons |

---

<a id="한국어"></a>

# 문서 안내

[English](#documentation) | 한국어

설치와 첫 분석 실행은 [기본 README](../README.ko.md)를 먼저 참고해 주세요. 이 디렉터리의
문서에서는 분석기 내부 구조, 근거 판정 방식, 선택적으로 사용할 수 있는 런타임 관측 도구를
더 자세히 설명합니다.

| 문서 | 설명 |
| --- | --- |
| [소스 구조](../ARCHITECTURE.md) | 디렉터리 구성, 모듈 역할, 분석 흐름, 결과 파일을 설명합니다. |
| [분석기 사용법](phase1-analyzer.md) | 소스 색인, 설정 처리, 빌드·ELF 근거, 결과 상태를 설명합니다. |
| [런타임 수집기](runtime-collector.md) | `/dev` 노드와 수집기를 실행하는 프로세스의 메타데이터를 수집하는 방법을 설명합니다. |
| [런타임 프로브](runtime-probes.md) | 직접 `openat` 프로브를 실행하고 관측 보고서를 확인하는 방법을 설명합니다. |
| [평가 자료](../evaluation/README.md) | 사례 선정, 수작업 라벨, 검증 결과, 재실행 명령을 제공합니다. |
| [독립 기준선](../baselines/README.md) | 문자열 검색과 제한된 설정 필터의 비교 방법을 설명합니다. |
