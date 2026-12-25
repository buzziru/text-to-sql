# 핸드오프 (2026-12-25)

진행 상태와 다음 할 일만 둔다. 무엇을 어디에 두는지는 `.claude/rules/docs.md`에 있다.

## 지금 상태

- #47\~#55를 모두 병합했고 브랜치와 임시 폴더를 정리했다. 셸 hook의 남은 빈틈은 #52 본문에 있다.
- 코드 리뷰를 마쳤다(2026-12-25). 지적은 `_workspace/findings/code_review/2026-12-25-src.md`와 `2026-12-25-tests.md`, 돌려 확인한 결과는 `2026-12-25-verified.md`에 있다. 사용자가 PR 셋을 순서대로 하도록 승인했다.
  1. 테스트와 hook: #53을 병합했다.
  2. IR과 컴파일러: #54를 병합했다. `READ_BY` 코드 리뷰(`_workspace/findings/code_review/2026-12-25-read-by.md`)의 수정도 들었다. 공용 모듈 둘이 import될 때 같은 파일을 열고 하나만 `READ_BY`에 있는 경우는 해당하는 코드가 없어 두었다.
  3. 기간 비교의 빈 값과 `divide` 확장: #55를 병합했다. 빈 값의 수는 조건에 맞는 전체에서 센다(사용자 결정). src 지적 9는 원천 금액 컬럼에 빈 값이 없어 고치지 않는다.
- src 지적 5(LLM에 돌려줄 오류 문구)는 4단계를 시작할 때 한다. 테스트와 hook 지적 8, 14, 16, 19는 고치지 않는다.
- 평가셋에 막힌 문항이 없다. T60(판매자 짝)은 사용자 확인을 기다린다(#50 본문).
- 평가 전의 전체 검사는 커밋한 뒤 `node .claude/harness/scripts/record.mjs checks` 한 번만 돌린다(`tests/CLAUDE.md`).
- 평가셋 jsonl에 빈 줄이나 공백을 넣으면 읽기가 깨진다. `_workspace`에 `*_test.py`나 `test_*.py` 이름을 쓰면 전체 pytest가 모아 실행한다.

## 다음 할 일

1. 작업 환경을 클라우드로 옮긴다. 준비 PR(`chore/cloud-env`)을 병합한 뒤 사용자가 클라우드 환경을 만들고 시험 세션을 연다. 시험 세션에서 차례로 볼 것:
   - 답을 한 번 마친 뒤 원격 `records` 브랜치의 커밋이 바뀌는지. 클라우드에서 이 브랜치로 push할 수 있는지는 아직 확인하지 못했다. 되지 않으면 화면에 "작업 기록을 원격과 맞추지 못했다"가 나온다.
   - DB가 준비됐는지와 걸린 시간, 전체 검사(`record.mjs checks`)가 걸린 시간.
   - hook이 도는지(`cat`으로 파이썬 파일을 열어 막히는지).
   - `open_pr.py`로 PR이 열리는지. 내장 GitHub 도구의 PR 생성 도구 이름이 `create_pull_request`로 끝나는지(`.claude/settings.json`의 matcher).
   - 문제가 없으면 전환한다. 로컬은 노트북 작업과 예비용으로 둔다.
2. 주문 상태의 뜻을 온톨로지에 넣는다(사용자 결정, 2026-12-25).
   - "팔렸다"와 "판매"는 배송 완료, "주문했다"는 상태와 상관없이 주문한 것이다. "주문 수"만 물으면 배송 완료로 세고 답에 "배송 완료 주문 기준"이라고 적는다. 취소나 전체 주문을 말한 질문은 모든 상태를 센다. "주문 상품 수"는 `order_item_count`의 별칭에서 뺀다. 지금 지표와 평가셋 정답은 그대로 쓴다.
   - 배송 중: 택배사에 넘겼고 아직 배송 완료가 아닌 주문(shipped).
   - 진행 중: 결제가 승인됐고 아직 배송 완료, 취소, 구할 수 없음이 아닌 주문(approved, processing, invoiced, shipped).
   - "평균 배송 기간"은 지금 정의(주문일부터 수령일까지)를 그대로 둔다.
3. 4단계 전에 `sql-writer`로 테스트용 문항의 정답 SQL을 다시 쓰게 해 비교한다(`docs/plan.md`의 "3단계에서 남은 일").

## 다음 작업 PR에 함께 넣을 것

- 준비 PR(`chore/cloud-env`)의 남은 should 넷. 자세한 것은 그 PR 본문의 "남은 지적"에 있다.
  - `.claude/settings.json`의 `pr_path.py` 조건에 `createPullRequest`를 더하고 `tests/test_hook_settings.py`의 `LAUNCHES`에 사례를 더한다. `pr_path.py`의 GraphQL 정규식은 앞에 인자가 와도 맞게 한다.
  - `.claude/rules/docs.md`에 기록의 삭제는 옮기지 않으며 원격에서 없애려면 `records` 브랜치에서 지운다는 것을 적는다.
  - 이미 막힌 답에서 난 양쪽 수정을 세션을 시작할 때 알릴지 정한다.
  - `records.main`의 `start`, `create` 분기 테스트를 더한다.
- `_cut_week_notes`(#50 2라운드 should 둘). `split_by`로 시각을 바꾼 지표가 있으면 결과 행 조건으로 빠진 주를 알린다(차원을 `ref.ref`로 찾고 사례를 더한다). 하루를 뺀 조건(`day`의 `!=`)이면 그 주에 틀린 안내 둘이 붙는다.
- 안내를 조건으로 짐작하지 않고 결과에 나온 주마다 판정하는 방안을 4단계에서 함께 할지 사용자에게 묻는다(#50 첫 댓글).
- `month_of_year`를 `time_grains`에 더할 때, 1년 단위 `change`에서 다른 시각의 `month_of_year`를 받을지 정한다. 지금은 거절한다.
- `copies_in`은 `dim_customers.first_order_review_score`를 `fact_orders.review_score`의 사본으로 본다. 고객에서 주문으로 가는 조인이 fan-out이라 지금은 쓰이지 않는다.

## 규칙이 없는 것

- `is_null`이 이어진 행이 없는 주문을 빈 값으로 볼지.

## 하네스에서 볼 것

- 하네스 후보 `#R2`, `#new`, `#R4`, `#R5`는 관찰을 유지한다(사용자 결정).
- 원천이나 정의를 옮길 때 옮긴 컬럼과 옛 경로를 저장소 전체에서 찾지 않아 두 번 빠뜨렸다(#36, #39). 관찰로 기록했다. 한 번 더 나오면 `stale_terms.py`를 넓힐지 정한다.
- `tests/test_joins_db.py`의 느린 테스트 둘(`test_dimensions_with_null_values_have_null_label`, `test_fan_out_judgment_matches_row_counts`, 4 프로세스에서 14초와 12초)은 지표와 차원의 모든 조합을 훑는 질의 비용이다. 질의를 묶어 보내면 더 느렸다. 더 줄이려면 보는 범위를 좁혀야 해서 두었다.
