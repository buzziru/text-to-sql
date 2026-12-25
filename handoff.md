# 핸드오프 (2026-12-25)

진행 상태와 다음 할 일만 둔다. 무엇을 어디에 두는지는 `.claude/rules/docs.md`에 있다.

## 지금 상태

- #47\~#58을 모두 병합했고 브랜치와 임시 폴더를 정리했다. 셸 hook의 남은 빈틈은 #52 본문에 있다.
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
   - 3번(개선)은 작업 브랜치에서 한다. 구현, 오역 문항(`eval/misread.jsonl`), 세 번 재기까지 끝났다. 기록은 `eval/runs/`의 `4e4b137` 파일 둘이다. 남은 것: 정답이 묻지 않은 열을 요구하는 문항의 처리, 평가와 검토, PR. 개발용 첫 문장과 정답 SQL은 `86b4fb8` 때와 같아 기준선을 다시 재지 않는다.
   - 사용자 결정: 최종 측정 전에 역량 질문으로 빈틈을 찾아 개선한다. 순서는 질문 모으기, 판정, 두 평가셋에 나눠 고정, 넓힐 것 정하기, 개발용만 보고 개선이다. 개발용과 테스트용에 `hidden`이 필요한 질문과 미뤄 둔 질문도 더한다. 재측정은 모두 마친 뒤 사용자가 직접 지시할 때만 하고 임의로 시작하지 않는다.
   - 온톨로지의 사용 목적은 `docs/plan.md`의 목표 절에, 질문을 넣는 기준은 `extend-ontology-ir` 스킬에 적었다. 사용자가 27개 모두 판정하라고 했다. 점검은 `docs/question_checks/business-goals/`에 있다. 처음 판정은 적힘 11, 온톨로지 항목 부족 4, IR 부족 12이고, `sql-writer`와 `question-reviewer`의 확인을 거쳐 확정한다. 그다음은 두 평가셋에 나눠 고정하고 넓힐 것을 사용자와 정하는 것이다.
   - 점검에서 찾은 틀리기 쉬운 자리: 전체 비율을 옆에 두려고 분자에만 `split_by`를 `null`로 적으면 분모는 그대로 나뉘어 4,938% 같은 값이 검증을 통과한다. 되짚을지, 검증에서 막을지 개선 때 정한다.
   - 빈틈을 센 결과: 지표 27개 가운데 11개, 차원 44개 가운데 20개가 두 평가셋의 정답 IR 어디에도 없다. `hidden`을 쓰는 문항은 T42 하나다. 구매 수량 점검에서 적지 못한 질문이 29개 남아 있다(그때의 판정).
   - 남은 오답(`f70bbed`): D26(판매자의 주와 고객의 주를 함께 쓴 나눗셈)은 세 번 모두, D20(환불을 취소로 바꿔 답함)은 두 번, D04, D12, D13, D27은 한 번씩 틀린다. D20은 IR을 고치기 전에는 세 번 다 맞았다.
   - 사용자 결정: IR 방식은 세 번씩 잰다. 기준선은 테이블 구조만 받는 SQL(`--methods schema`)이다. 평가 문장을 고친 `86b4fb8` 뒤의 측정으로 기준선과 정의까지 준 SQL(`sql`)을 고정하고 다시 재지 않는다. IR이나 온톨로지를 고치면 IR 방식만 재고 `--baseline`에 그 결과 파일을 준다.
   - 평가 문장은 D10, D13, D26, D28, D30과 T34, T45, T52를 사용자 확인을 받아 고쳤다. 정답은 그대로다.
   - 사용자 결정: 테스트용은 마지막 측정 때 IR 방식, 기준선, 정의까지 준 SQL을 모두 잰다.
   - `hidden`까지 넣고 다시 잰 기록은 `eval/runs/`의 `f70bbed` 파일 둘이다. 평가와 검토를 마치고 https://github.com/buzziru/text-to-sql/pull/62 로 병합됐다. 다음 PR에서 고칠 should: `src/text_to_sql/ir.py`의 `IR` 설명에 숨긴 지표는 `totals: shown`의 제한에서 빠진다고 적기, `extend-ontology-ir` 스킬 5단계의 "지난 파일은 고치지 않는다"를 지우기.

## 다음 작업 PR에 함께 넣을 것

- Databricks 방언을 확인할 때 경과 기간의 `month`를 본다. DuckDB의 `DATE_DIFF`는 달의 경계를 세는데, Databricks의 `DATEDIFF(MONTH, ...)`는 꽉 찬 달을 세는 것으로 안다(문서로 확인하지 않음).
- 이미 막힌 답에서 난 양쪽 수정을 세션을 시작할 때 알릴지 사용자가 정한다(#56 남은 지적 3).
- 안내를 조건으로 짐작하지 않고 결과에 나온 주마다 판정하는 방안을 4단계에서 함께 할지 사용자에게 묻는다(#50 첫 댓글).
- `month_of_year`를 `time_grains`에 더할 때, 1년 단위 `change`에서 다른 시각의 `month_of_year`를 받을지 정한다. 지금은 거절한다.
- `copies_in`은 `dim_customers.first_order_review_score`를 `fact_orders.review_score`의 사본으로 본다. 고객에서 주문으로 가는 조인이 fan-out이라 지금은 쓰이지 않는다.

## 규칙이 없는 것

- `is_null`이 이어진 행이 없는 주문을 빈 값으로 볼지.

## 하네스에서 볼 것

- 하네스 후보 `#R2`, `#new`, `#R4`, `#R5`는 관찰을 유지한다(사용자 결정).
- 원천이나 정의를 옮길 때 옮긴 컬럼과 옛 경로를 저장소 전체에서 찾지 않아 두 번 빠뜨렸다(#36, #39). 관찰로 기록했다. 한 번 더 나오면 `stale_terms.py`를 넓힐지 정한다.
- `tests/test_joins_db.py`의 느린 테스트 둘(`test_dimensions_with_null_values_have_null_label`, `test_fan_out_judgment_matches_row_counts`, 4 프로세스에서 14초와 12초)은 지표와 차원의 모든 조합을 훑는 질의 비용이다. 질의를 묶어 보내면 더 느렸다. 더 줄이려면 보는 범위를 좁혀야 해서 두었다.
