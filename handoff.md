# 핸드오프 (2026-12-25)

진행 상태와 다음 할 일만 둔다. 무엇을 어디에 두는지는 `.claude/rules/docs.md`에 있다.

## 지금 상태

- #47~#62를 모두 병합했고 브랜치와 임시 폴더를 정리했다. 셸 hook의 남은 빈틈은 #52 본문에 있다.
- 코드 리뷰를 마쳤다(2026-12-25). 지적은 `_workspace/findings/code_review/2026-12-25-src.md`와 `2026-12-25-tests.md`, 돌려 확인한 결과는 `2026-12-25-verified.md`에 있다. 사용자가 PR 셋을 순서대로 하도록 승인했다.
  1. 테스트와 hook: #53을 병합했다.
  2. IR과 컴파일러: #54를 병합했다. `READ_BY` 코드 리뷰(`_workspace/findings/code_review/2026-12-25-read-by.md`)의 수정도 들었다. 공용 모듈 둘이 import될 때 같은 파일을 열고 하나만 `READ_BY`에 있는 경우는 해당하는 코드가 없어 두었다.
  3. 기간 비교의 빈 값과 `divide` 확장: #55를 병합했다. 빈 값의 수는 조건에 맞는 전체에서 센다(사용자 결정). src 지적 9는 원천 금액 컬럼에 빈 값이 없어 고치지 않는다.
- src 지적 5(LLM에 돌려줄 오류 문구)는 4단계를 시작할 때 한다. 테스트와 hook 지적 8, 14, 16, 19는 고치지 않는다.
- 평가셋에 막힌 문항이 없다. T60(판매자 짝)은 사용자 확인을 기다린다(#50 본문). 다시 쓴 SQL과 결과가 같다.
- 평가 전의 전체 검사는 커밋한 뒤 `node .claude/harness/scripts/record.mjs checks` 한 번만 돌린다(`tests/CLAUDE.md`).
- 평가셋 jsonl에 빈 줄이나 공백을 넣으면 읽기가 깨진다. `_workspace`에 `*_test.py`나 `test_*.py` 이름을 쓰면 전체 pytest가 모아 실행한다.

## 다음 할 일

1. 주문 상태의 뜻과 기준 표시는 PR #57로 병합됐다. "두 번 이상 주문한 고객"도 배송 완료로 센다(사용자 확인 2026-12-25).
2. 클라우드 전환: 시험을 마쳤고 막는 문제가 없었다(DB 준비, 전체 검사, hook, `records` push, `open_pr.py`). 내장 GitHub 도구가 없는 세션이라 `create_pull_request` matcher만 확인하지 못했다. 로컬은 노트북 작업과 예비용으로 둔다.
3. 테스트용 정답 SQL의 비교(`_workspace/findings/eval_answers/2026-12-25-test.md`), T37 수정, 커넥터 차단을 #58로 병합했다.
4. 3단계를 닫는 작업을 #59로 병합했다. 월과 카테고리처럼 함께 나누면 데이터가 하나도 없는 기간만 한 행으로 낸다(사용자 결정).
   - 점검 질문 `order-and-time`의 W06은 2016년의 빈 주가 0으로 더 나와 그때의 정답 SQL과 다르다. 그때의 기록이라 고치지 않았다.
5. 다음은 4단계다. `docs/plan.md`의 4단계와 "4단계에서 할 일"을 보고, 시작할 때 범위를 사용자와 정한다.
   - 1번(LLM 연결)은 https://github.com/buzziru/text-to-sql/pull/60 으로 병합됐다. 모델은 Gemma 4 31B(OpenRouter의 PrimeIntellect)로 정했다(사용자 결정). Claude는 재지 않는다.
   - Gemma 4 31B는 이 클라우드 환경에서 부를 수 있다. Doppler의 `OPENROUTER_API`를 `api.doppler.com`에서 받아 그 명령에만 넘긴다(Doppler 토큰은 환경의 Network secrets, `openrouter.ai`는 허용 도메인). 키 값은 출력하지 않는다.
   - 2번(평가 실행기)은 https://github.com/buzziru/text-to-sql/pull/61 로 병합됐다. 최종 측정 때 함께 잴 첫 측정의 코드는 커밋 `86b4fb8`이다.
   - 3번(개선): 첫 개선은 #62로 병합됐다. 그 뒤 작업은 브랜치 `claude/optimistic-faraday-mmlhfk`에 있고 PR은 아직 열지 않았다. 마지막 커밋은 `62211b0`이고 전체 검사는 `5fa0b38`에서 통과했다(그 뒤에는 문서와 하네스만 바꿈. 키 스크립트와 `resume_branch.py`는 해당 테스트만 돌렸다). **재측정만 남았다.** 아래 "다음 세션이 할 일"을 따른다.
   - 사용자 결정: 최종 측정 전에 역량 질문으로 빈틈을 찾아 개선한다. 순서는 질문 모으기, 판정, 두 평가셋에 나눠 고정, 넓힐 것 정하기, 개발용만 보고 개선이다. 개발용과 테스트용에 `hidden`이 필요한 질문과 미뤄 둔 질문도 더한다. 재측정은 모두 마친 뒤 사용자가 직접 지시할 때만 하고 임의로 시작하지 않는다.
   - 온톨로지의 사용 목적은 `docs/plan.md`의 목표 절에, 질문을 넣는 기준은 `extend-ontology-ir` 스킬에 적었다. 판정(`docs/question_checks/business-goals/`)은 26개다: 적힘 15, IR 부족 11.
   - 사용자 결정: 추천할 카테고리 질문(B11)은 알고리즘이나 기준이 필요해 뺀다. 두 번째 구매는 다른 날짜에 산 것으로 답하고, 결과 안내에 같은 날 다시 산 것은 세지 않았다고 적는다(`src/text_to_sql/notes.py`에 구현할 것).
   - 평가셋에 26개를 더해 고정했다. 개발용 D43~D55, 테스트용 T61~T73이다. 모두 정답 IR이 있다. 테스트용 문항은 LLM에 돌리지 않는다.
   - 재측정 때(사용자가 지시할 때만): 먼저 A와 B를 새 13문항만 잰다(`scripts/evaluate.py --methods schema sql --only-new --baseline <86b4fb8 파일>`). 그다음 IR 방식을 `--baseline`에 두 파일을 모두 넣어 세 번 잰다. 기존 40문항과 새 13문항의 점수가 따로 나온다.
   - 구매를 정의했다(사용자 승인): 한 고객이 같은 날 한 배송 완료 주문 전체. `fact_orders.purchase_number`가 차수다. `first_order_*` 두 속성은 첫 구매 전체를 보는 `first_purchase_*`가 됐다. 읽은 결과에는 `SAME_DAY_NOTE` 안내가 붙는다.
   - IR을 네 묶음으로 넓혔다(`48e55a5`, `ed264a8`). 문항마다 정답 SQL과 결과가 같다.
     1. 개체마다 구한 값을 거르기, 나누기, 집계에서 같은 모양으로 적기: D49, D54, D55, T69, T70
     2. 백분위수: D53
     3. 결과 행끼리 계산(앞 행으로 나누기, 순위 값, 누적한 값 나누기): D48, T66, T67
     4. 상위 몇 개의 몫(누적 비중 등급, 묶음 안 상위 n개의 비중): D51, T71
   - 남은 오답(`f70bbed`): D26(판매자의 주와 고객의 주를 함께 쓴 나눗셈)은 세 번 모두, D20(환불을 취소로 바꿔 답함)은 두 번, D04, D12, D13, D27은 한 번씩 틀린다. D20은 IR을 고치기 전에는 세 번 다 맞았다.
   - D20과 D26에 맞춰 주문 상태 설명과 지시문을 고쳤다(`80797b2`). 전체 비율에서 분자에만 `split_by`를 `null`로 적으면 한 번 되짚는다. 효과는 재측정 때 본다.
   - 평가 r17(must 5, should 4)과 PR 전 검토 1라운드(ready, should 9)를 `8b8d702`에서 받아 모두 반영했다(`5e19087`, `7563df3`, `9235b7d`). 2라운드는 받지 않았다. IR 설명의 예시 넷(T45, T56, T66, T71)이 테스트용과 같은 계산이라 바꿨다.
   - 검토가 남긴 확인 거리: 테스트용 T64, T68~T72는 에이전트가 쓴 `purchase-quantity` 질문에서 왔다. 평가셋을 나누는 안은 사용자가 동의했다. PR의 "꼭 볼 것"에 적는다.
   - PR의 "꼭 볼 것"에 함께 적을 것: 문항이 둘 이상인 IR 형태만 두 평가셋에 두게 한 규칙(`eval/CLAUDE.md`, 메인이 정함), 구매의 정의.
   - `src/text_to_sql/ir.py`를 나누는 일을 다시 볼 조건(`docs/ideas.md`)이 찼다. 할지는 사용자에게 묻는다.
   - 사용자 결정: pre-commit에 pyright를 넣지 않는다(커밋마다 13초라 무겁다). 메인이 검사와 커밋을 `&&`로 잇는다.
   - 사용자 결정: IR 방식은 세 번씩 잰다. 기준선은 테이블 구조만 받는 SQL(`--methods schema`)이다. 평가 문장을 고친 `86b4fb8` 뒤의 측정으로 기준선과 정의까지 준 SQL(`sql`)을 고정하고 다시 재지 않는다. IR이나 온톨로지를 고치면 IR 방식만 재고 `--baseline`에 그 결과 파일을 준다.
   - 평가 문장은 D10, D13, D26, D28, D30과 T34, T45, T52를 사용자 확인을 받아 고쳤다. 정답은 그대로다.
   - 사용자 결정: 테스트용은 마지막 측정 때 IR 방식, 기준선, 정의까지 준 SQL을 모두 잰다.
   - `hidden`까지 넣고 다시 잰 기록은 `eval/runs/`의 `f70bbed` 파일 둘이다(#62로 병합).

## 다음 세션이 할 일

1. 개발용은 사용자가 재라고 하면 검토 없이 바로 잰다. 다시 잴지 정하는 기준은 `run-evaluation` 스킬에 있다(사용자 결정, 2026-12-25).
2. 사용자가 재라고 하면 잰다. 코드가 커밋돼 있어야 파일을 쓴다. 키는 `scripts/with_llm_keys.sh`가 Doppler에서 받아 그 명령에만 넘긴다.
   - A와 B, 새 13문항만 세 번: `scripts/with_llm_keys.sh uv run python scripts/evaluate.py --model google/gemma-4-31b-it --methods schema sql --only-new --baseline eval/runs/dev-gemma-4-31b-it-86b4fb8.jsonl`. 나온 파일로 고정한다.
   - IR 방식, 개발용 53문항 세 번: `scripts/with_llm_keys.sh uv run python scripts/evaluate.py --model google/gemma-4-31b-it --baseline eval/runs/dev-gemma-4-31b-it-86b4fb8.jsonl <새로 나온 파일>`. 기존 40문항과 새 13문항의 점수가 따로 나온다.
   - 오역 문항, IR 방식: 같은 명령에 `--set misread`를 붙이고 `--baseline`은 뺀다.
   - 견줄 값(기존 40문항, `f70bbed`): 평균 37.0, 첫 응답 33.0, 오역 10/10. 고정값은 기준선 6.3, 정의까지 준 SQL 33.3이다.
   - 오류 없이 틀린 답(기존 40문항, 120번 가운데): IR 방식 `86b4fb8` 8, `f70bbed` 6, 정의까지 준 SQL 18, 기준선 100. 새 측정의 보고에도 방식마다 적는다(사용자 지시). 요약에 함께 나온다.
   - 테스트용은 재지 않는다.
3. 측정 결과를 보고한 뒤 평가 r18과 PR 전 검토 2라운드를 병렬로 받는다. `record.mjs checks`, `review_diffs.py make`(기준은 `8b8d702`) 순서다. 지적을 반영했으면 스킬의 표로 다시 잴지 정하고 PR을 연다.
4. IR을 더 넓히거나 프롬프트를 고치기 전에 이슈 [#63](https://github.com/buzziru/text-to-sql/issues/63)을 확인한다. LLM의 부담을 줄이는 방법 넷과 우선순위를 정리했고, 우선순위는 아직 사용자가 확정하지 않았다.

## 다음 작업 PR에 함께 넣을 것

- Databricks 방언을 확인할 때 경과 기간의 `month`를 본다. DuckDB의 `DATE_DIFF`는 달의 경계를 세는데, Databricks의 `DATEDIFF(MONTH, ...)`는 꽉 찬 달을 세는 것으로 안다(문서로 확인하지 않음).
- 이미 막힌 답에서 난 양쪽 수정을 세션을 시작할 때 알릴지 사용자가 정한다(#56 남은 지적 3).
- 안내를 조건으로 짐작하지 않고 결과에 나온 주마다 판정하는 방안을 4단계에서 함께 할지 사용자에게 묻는다(#50 첫 댓글).
- `month_of_year`를 `time_grains`에 더할 때, 1년 단위 `change`에서 다른 시각의 `month_of_year`를 받을지 정한다. 지금은 거절한다.
- `copies_in`은 이름이 바뀐 `dim_customers.first_purchase_review_score`를 이제 평균으로 계산한 값으로 볼 것이다(확인하지 않음). 고객에서 주문으로 가는 조인이 fan-out이라 지금은 쓰이지 않는다.

## 규칙이 없는 것

- `is_null`이 이어진 행이 없는 주문을 빈 값으로 볼지.

## 하네스에서 볼 것

- 하네스 후보 `#R2`, `#new`, `#R4`, `#R5`는 관찰을 유지한다(사용자 결정).
- 원천이나 정의를 옮길 때 옮긴 컬럼과 옛 경로를 저장소 전체에서 찾지 않아 두 번 빠뜨렸다(#36, #39). 관찰로 기록했다. 한 번 더 나오면 `stale_terms.py`를 넓힐지 정한다.
- `tests/test_joins_db.py`의 느린 테스트 둘(`test_dimensions_with_null_values_have_null_label`, `test_fan_out_judgment_matches_row_counts`, 4 프로세스에서 14초와 12초)은 지표와 차원의 모든 조합을 훑는 질의 비용이다. 질의를 묶어 보내면 더 느렸다. 더 줄이려면 보는 범위를 좁혀야 해서 두었다.
