# Gemma 비교 후보 조사 (본 날짜 2026-12-25)

## 근거의 한계
`ai.google.dev`, `docs.vllm.ai`, `openrouter.ai`가 세션 네트워크에서 열리지 않아 원문을 하나도 대조하지 않았다. 아래는 모두 **검색 도구의 요약**이고 따옴표 문장도 그 요약이 옮긴 것이다. 페이지 날짜는 확인하지 못했다.

## 1. 최신 세대와 크기

최신 범용 세대는 Gemma 4다. 30B 안팎 이하는 E2B, E4B, 12B, 26B A4B(MoE), 31B(30.7B)다. 2026-12 중순까지 Gemma 5 발표는 찾지 못했다.

| 모델 | 파라미터 | 컨텍스트 | 가중치 GPU 메모리 BF16 / 8bit / Q4_0 (GB) | MMLU Pro |
| --- | --- | --- | --- | --- |
| 31B dense | 30.7B | 256K | 69.9 / 34.9 / 17.5 | 85.2% |
| 26B A4B | 25.2B, 활성 3.8B | 256K | 57.7 / 28.8 / 14.4 | 82.6% |
| 12B Unified | 11.95B | 256K | 26.7 / 13.4 / 6.7 | 77.2% |
| E4B | 미확인 | 128K | 미확인 | 69.4% |
| E2B | 미확인 | 128K | 미확인 | 60.0% |

- 파라미터, 컨텍스트, MMLU Pro: https://ai.google.dev/gemma/docs/core/model_card_4 . 문장: "The small models feature a 128K context window, while the medium models support 256K."
- 메모리: https://ai.google.dev/gemma/docs/core . 요약: 가중치 적재용 근사치이고 20% 여유를 포함한다. KV 캐시(컨텍스트)·서빙 소프트웨어 몫은 제외.
- 출시: https://ai.google.dev/gemma/docs/releases . 2026-03-31에 E2B, E4B, 31B, 26B A4B, 06-03에 12B(04-02라는 블로그도 있다).
- 라이선스 Apache 2.0: https://blog.google/innovation-and-ai/technology/developers-tools/gemma-4/ . "Gemma 4 is released under a commercially permissive Apache 2.0 license."
- function calling, 구조화 JSON: 같은 블로그. "Native support for function-calling, structured JSON output, and native system instructions"
- thinking: 내장 추론 모드. https://ai.google.dev/gemma/docs/capabilities/thinking

공개 평가
- 구조화 출력: 31B의 스키마 준수율 94.5%로, 텍스트 모델 21개의 중앙값 97.5%보다 낮다. https://arxiv.org/html/2604.25359
- 한국어: 원본의 KMMLU, KoBALT 수치는 찾지 못했다(커뮤니티 파인튜닝의 자체 보고만 있음).
- text-to-SQL: Gemma 4의 수치는 찾지 못했다.

## 2. vLLM의 재귀 `$ref`

공식 문서의 지원 선언은 찾지 못했다. PR 설명으로 보면, 루트 `$defs`를 JSON pointer로 가리키고 종료 가능한(base case가 있는) 재귀는 동작하는 것으로 읽힌다. 실제 스키마로 시험해야 확정된다.

- https://github.com/vllm-project/vllm/pull/63748 (검색 시점 open으로 보임, 병합 여부 미확인). 요약: base case 없는 순환만 400으로 거부한다. "Linked lists, trees and optional self-reference keep working."
- xgrammar는 `$defs`가 루트가 아닌 하위 스키마에 있으면 "Cannot find field $defs"로 실패한다는 보고가 있다(여러 GitHub 이슈의 요약).
- `$anchor`나 중첩 `$id`를 가리키는 `$ref`는 xgrammar가 그 값을 제약 없이 둔다. https://github.com/vllm-project/vllm/pull/70876 , https://github.com/mlc-ai/xgrammar/issues/1131
- `$ref` 옆의 `minimum`, `maxLength` 등은 0.2.9에서 조용히 무시된다. https://github.com/mlc-ai/xgrammar/issues/1230
- guidance(llguidance): 로컬 `$ref`는 지원하고 외부·원격은 지원하지 않는다. 재귀에 대한 명시는 찾지 못했다. https://github.com/guidance-ai/llguidance/blob/main/docs/json_schema.md
- backend 기본값은 `auto`이고 요청 내용을 보고 고른다. https://docs.vllm.ai/en/latest/features/structured_outputs/

outlines 등 다른 backend는 조사하지 않았다.

Gemma 4에 걸린 vLLM 버그 보고(해결 여부 미확인)
- `--reasoning-parser gemma4`에서 `enable_thinking=false`면 구조화 출력이 조용히 꺼진다. https://github.com/vllm-project/vllm/issues/39130
- 31B, 26B A4B가 특히 JSON schema 출력에서 무한 반복에 빠진다. https://github.com/vllm-project/vllm/issues/40080
- thinking 시작 태그 앞의 글이 새어 json_schema 응답이 깨진다. https://github.com/vllm-project/vllm/issues/50938

## 3. API로 시험할 곳

Gemini API(AI Studio)와 OpenRouter에서 26B A4B, 31B를 쓸 수 있다. 더 작은 크기의 API 제공은 확인하지 못했다.

**Gemini API**
- 모델 ID `gemma-4-31b-it`, `gemma-4-26b-a4b-it`. https://ai.google.dev/gemma/docs/core/gemma_on_gemini_api
- thinking은 `minimal`(끔) 또는 `high`, function calling 지원. 같은 문서와 개발자 포럼 요약.
- 요금: free tier 무료, paid tier "Not available". free tier 내용은 Google의 제품 개선에 쓰인다고 표시돼 있다. https://ai.google.dev/gemini-api/docs/pricing
- 한도: 공식 수치를 찾지 못했다. 제3자 GitHub 글들은 30 RPM, 입력 16K TPM, 14,400 RPD라고 하고, 다른 목록은 15 RPM에 TPM 무제한이라고 해 엇갈린다. 16K가 여러 곳에서 반복된다. 예: https://github.com/rohity60/json-ai-studio/pull/15 .
- 내 추론: 프롬프트 약 62,000자(온톨로지+스키마)는 토큰 수를 재지 않았지만 16K를 넘거나 근접할 수 있다. 16K가 맞으면 free tier에서는 시험이 안 되거나 매우 느리다.
- Gemma 4에서 API의 JSON schema(재귀 포함) 구조화 출력 지원 여부는 찾지 못했다.

**OpenRouter**
- `google/gemma-4-31b-it`, `google/gemma-4-26b-a4b-it`과 각 `:free`. 컨텍스트 262K. https://openrouter.ai/google/gemma-4-31b-it , https://openrouter.ai/google/gemma-4-26b-a4b-it:free
- 유료 가격(100만 토큰당 입력/출력): 26B는 $0.042/$0.22. 31B는 페이지에 따라 $0.097/$0.163 또는 $0.10/$0.34.
- free 한도: 20 RPM, 하루 50회(크레딧 10 구매 후 1,000회). 공식이 아닌 https://www.ayautomate.com/free-models/openrouter-google-gemma-4-31b-it-free . 다른 목록은 하루 200회다.
- free 변형의 제공자 수는 판본마다 달랐다. Google AI Studio 하나라면 Google 쪽 한도가 함께 걸리는지는 미확인.
