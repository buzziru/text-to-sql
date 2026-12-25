# 시맨틱 레이어 질의 대 SQL 직접 작성: 공개 측정 조사 (본 날짜 2026-12-25)

## 근거 수준
- 원문을 하나도 열지 못했다. `arxiv.org`, `docs.getdbt.com`이 세션의 네트워크 허용 목록 밖이라 조회에 실패했고, 그 뒤로 페이지 열기를 멈췄다. 원문 확인에는 두 도메인 허용이 필요하다.
- 아래는 전부 검색 도구가 만든 **요약**만 본 것이다. 따옴표 문장도 원문 대조를 하지 않았다. 검색은 13회(지시한 8회 안팎을 넘겼다).

## 1\~2. 측정과 SQL 직접 작성 쪽이 받은 문맥

| 자료 | 낸 곳(이해관계) | 문항·모델 | 결과 (SQL 직접 → 비교 대상) | SQL 쪽 문맥 |
| --- | --- | --- | --- | --- |
| A. data.world, 2023-11 | 지식 그래프 제품 회사 | 보험 스키마, GPT-4 zero-shot. 문항 수 확인 못 함 | 16.7% → 지식 그래프(SPARQL) 54.2% | DDL. KG 쪽은 OWL 온톨로지와 R2RML 매핑을 받음. **정의 비동등** |
| A'. 후속, 2024-05 | 같음 | 같은 벤치마크 | KG + 온톨로지 검사·수리 72.55%(모름 8% 포함) | SQL 팔 새 측정 확인 못 함 |
| B. dbt Labs, 2026 | dbt Semantic Layer 판매 | ACME 11문항 x 20회, Sonnet 4.6, GPT-5.3 Codex | 모델링한 스키마: 90.0 → 98.2, 84.1 → 100.0 | "entire schema" 문맥. 지표 정의를 받았다는 근거 없음 |
| C. Rumiantsau·Fokeev, 2026-04-28 | Cube가 수행·게시했다는 제3자 설명(소속 원문 미확인) | 소매 100문항, 프런티어 모델 3개, 1회씩 | 스키마만 45.5\~50.5 → 4KB 정의 문서 추가 67.7\~68.7 | 두 팔 모두 **SQL 직접 작성**. 엔진·컴파일러 비교가 아님 |
| D. Yi Ai, 2608.16663 | 단독 저자 preprint. 이해관계 확인 못 함 | ACME 38문항 x 3회 | 전 회차 정답 21/38(55.3%) → 컴파일 37/38(97.4%) | DDL과 질문만. 저자도 의미 지식을 동일하게 두지 않았다고 밝힘 |
| E. GROUND, 2608.26157 | 확인 못 함 | 수치 확인 못 함 | 정의만 준 팔과 전체 시스템을 비교 | 정의를 프롬프트로 준 팔이 있으나 검증·재시도도 함께 달라 컴파일러 효과가 분리되지 않음 |
| F. Snowflake, 2024-08 / 2025-03 | Cortex Analyst 판매 | 내부 150문항 GPT-4o / BIRD, Claude 3.5 Sonnet | GPT-4o 단일 프롬프트 51%, 자사 약 2배 / 57 → 78 | semantic model 없음. 게다가 자사 방식도 LLM이 SQL을 씀 |

- B의 수치는 요약끼리 어긋난다. 원래(모델링 전) 스키마에서는 전체 64.5(SQL) 대 72.7(SL)이라는 값(Atlan 2차 인용)과, Sonnet text-to-SQL 62.5%라는 값이 있다. "범위 안 문항은 두 모델 100%"라는 요약도 98.2%와 맞지 않는다. SL이 11문항을 모두 답하려고 dbt 모델 3개를 새로 만들었다.
- B에서 SL 범위 밖 문항은 SL 0%(거절), SQL 70\~100%라는 2차 인용이 있다.
- C의 모델 목록은 요약마다 다르다(Opus 4.6/4.7, GPT-5.2/5.3/5.4). C가 90.0→98.2라고 한 요약은 B와 섞인 것으로 보인다(내 추론).
- Cube 엔진 자체를 SQL 직접 작성과 비교한 측정은 찾지 못했다.

## 3. 오류·거절 대 조용한 오답

**수치**
- D: 114회 실행 기준. 컴파일 팔은 거절 1, 실행은 됐지만 틀림 0. DDL 직접 팔은 거절 0, 판정된 오답 29(별도로 data-only divergence 7). 요약 하나에는 21이라는 값도 있다. 저자는 0건이 건전성 보장이 아니라고 밝혔다. 비교 팔이 정의를 받지 않았다.
- B, C: 실패 유형을 나눠 센 수치는 찾지 못했다.

**주장**
- B(요약에 인용된 문장): "The Semantic Layer tells you it can't answer. ... Text-to-SQL will cheerfully give you a wrong number."
- C: "semantic-layer failures are typically refusals, while text-to-SQL failures are confident wrong numbers". C는 문맥 문서 형태만 시험했고, 런타임 컴파일러라면 없는 지표 참조가 오류가 되지만 문서 형태에서는 "advisory"라고 적었다고 한다. 즉 이 주장은 C의 실험이 잰 것이 아니다.
- 반례 지적: 2611.41327(Spider 2.0-Lite 시맨틱 레이어 에이전트)은 조인 경로가 없어 컴파일러가 필터를 조용히 버린 사례를 적었다고 한다.

## 주장의 두 부분에 대한 상태
- "같은 정의를 줬을 때 정답률 차이가 크지 않다": 이를 직접 잰 공개 측정은 찾지 못했다. A, B, D는 SQL 쪽이 스키마만 받았고, C는 정의 문서의 효과만 쟀다. C는 정의를 프롬프트로 주는 것만으로 +17\~23%p였다는 간접 근거다.
- "오류 없이 틀린 답이 적다": 컴파일러 대 SQL 직접의 수치는 D뿐이고 정의가 동등하지 않다. 나머지는 벤더·저자의 주장이다.
- 두 부분을 합친 조건(정의 동등 + 조용한 오답 분리 집계)의 측정은 검색 범위에서 찾지 못했다. 없다는 확인은 아니다.

## 읽지 못한 후보 (제목으로만 관련 있어 보임)
- https://arxiv.org/abs/2610.20959 "Same Context, Different Agents" (시맨틱 레이어 행동 연구). 같은 문맥을 고정했을 가능성이 있어 도메인이 열리면 먼저 볼 것.
- https://arxiv.org/pdf/2609.22259 "Which Part of the Context Layer Does the Work?"

## URL
- A https://arxiv.org/abs/2311.07509 , A' https://arxiv.org/html/2405.11706v1
- B https://docs.getdbt.com/blog/semantic-layer-vs-text-to-sql-2026 (일자 확인 못 함). 2차: https://atlan.com/know/ai-agent/semantic-layer/semantic-layer-for-text-to-sql/
- C https://arxiv.org/abs/2604.25149
- D https://arxiv.org/abs/2608.16663 (2026-08, 번호 기준)
- E https://arxiv.org/html/2608.26157 (2026-08, 번호 기준)
- F https://www.snowflake.com/en/blog/engineering/cortex-analyst-text-to-sql-accuracy-bi/ , https://www.snowflake.com/en/blog/engineering/agentic-semantic-model-text-to-sql/
- 반례 https://arxiv.org/pdf/2611.41327
