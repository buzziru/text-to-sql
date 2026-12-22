# 온톨로지 YAML 규약

- 키와 형식의 정본은 `src/text_to_sql/ontology.py`의 모델이다. 모델에 없는 키, 빠진 필수 키, 값이 빈 키, 없는 이름을 가리키는 참조가 있으면 `load_ontology`가 실패한다. 새 키는 모델에 먼저 더한다. 이 문서에는 키의 뜻과 쓰는 규칙만 적는다.
- 원천은 `source.table`(`<스키마>.<테이블>`)과 `source.column`으로 적는다. 어느 스키마를 원천으로 삼는지는 `docs/plan.md`의 데이터 절을 따른다.
- 설명과 별칭은 한국어로 쓴다.
- 별칭은 그 항목의 값 하나를 가리킨다. 시간 차원의 별칭이 grain을 정하는 말(첫 구매월, 주문일)이면 문자열 대신 `{text: <별칭>, grain: <grain>}`으로 적어 그 grain을 함께 둔다. grain은 그 차원의 `time_grains` 가운데 하나다. grain을 정하지 않는 말(구매 시점)은 문자열로 둔다.
- 다른 개념의 같은 종류 항목과 겹칠 수 있는 말은 주체나 대상을 붙여 쓴다(`고객 도시`, `리뷰 점수`).
- 일상에서 여러 뜻으로 읽히는 말은 통상 쓰는 뜻이 있으면 그 항목의 별칭으로 두고, 없으면 별칭에 넣지 않고 `glossary.yaml`의 되물을 말로 둔다.
- 설명(`description`)은 그 항목의 뜻을 사람과 에이전트가 읽는 말로 적는다. 한 뜻은 그 뜻을 가진 항목에만 적는다. 규칙과 제약의 설명은 그 항목이 어느 행을 해당이나 위반으로 가리는지를 업무 정의로 적고, 그 판정 기준(비교 단위, 경계, 허용 오차)을 함께 적는다. 기록이 없어 판정하지 않는 행의 처리는 설명에 적지 않는다. 지표와 차원은 `default_filters`의 규칙, 분자·분모 지표, 원천 속성이 가진 뜻을 다시 적지 않는다.
- `id`는 snake_case(`order_customer`)다. 관계와 규칙은 파일 이름이 아니라 이 `id`로 서로를 가리킨다.

| 폴더 | 내용 | 주요 키 |
| --- | --- | --- |
| `concepts/` | 개념(엔티티) | `id`, `aliases`, `identity.attribute`, `attributes[].source`, `data_type` |
| `relationships/` | 개념 사이 관계. 파일 하나에 관계 하나 | `source`, `target`, `type`(`one_to_many` 등), `mapping` |
| `metrics/` | 지표 | `aggregation`, `grain`, `source`(`table`, `column`, `operation`), `default_filters`. 비율 지표는 `aggregation: RATIO`, `numerator`, `denominator` |
| `dimensions/` | 차원(IR의 `dimensions`가 가리키는 값) | `source.concept`, `source.attribute`, `time_grains`, `group_with`, `null_label`, `result_notes`. 규칙의 판정을 값으로 쓰는 차원은 `source.rule`을 쓴다. 이 차원과 `boolean` 속성을 원천으로 쓰는 차원에는 `labels`(`true`, `false`)를 둔다 |
| `business_rules/` | 업무 규칙 | `condition`, `scope.concept`, `scope.table`, `applies_when.rule`(이 규칙을 적용하기 전에 걸러 둘 규칙), `unknown_when`(판정이 NULL이 되는 경우. NULL이 나오는 규칙에만 적는다). |
| `constraints/` | 데이터 품질 제약 | `constraints[]`, `conditions`(`left`, `operator`, `right`나 `value`, 조건을 적용할 행을 고르는 `when`), `attributes`, `applies_when.rule`, `required_relationships`, `severity`, `check` |
| `domain_knowledges/` | 도메인 사실(브라질 CEP 등) | `facts[]` |
| `glossary.yaml` | 여러 뜻으로 읽혀 별칭에 넣지 않고 되물을 말. `metric`이 없는 선택지는 아직 지표가 없는 뜻 | `ambiguous_terms[]` |
| `ontology.yaml` | 분석에 쓰는 날짜. 다른 파일의 설명에는 날짜 대신 이 `id`를 적는다 | `reference_dates[]`의 `id`, `value` |

관계의 `mapping`은 두 형태다. 직접 조인은 `mapping.source`와 `mapping.target`에 테이블과 컬럼을 적는다. 다른 관계를 거치는 관계는 `mapping.via`에 관계 `id` 목록을 적는다. `via` 관계는 사람과 LLM이 개념 사이의 뜻을 읽는 설명이고 조인에는 쓰지 않는다. 조인은 직접 관계만 따라가므로 `via` 관계를 더하거나 지워도 SQL은 같다. `type`에는 거치는 관계들을 이은 결과를 적는다.

`constraints/`는 데이터 품질을 관리하는 용도다. 검증기와 컴파일러는 읽지 않으며, 위반이 있어도 질의를 막거나 행을 거르지 않는다. `severity`는 둘이다.

- `error`: 위반이 있으면 빌드를 막는다. `check`에 `sql/checks/`의 파일 이름(확장자 없이)을 적는다.
- `warning`: 위반이 있어도 빌드를 막지 않고 데이터를 그대로 둔다.

지표와 차원은 아래처럼 적는다.

- `grain`은 지표의 원천 한 행이 나타내는 단위다. 결과 표의 단위는 질문이 고른 차원이 정한다. 지표는 `grain`의 개념에서 시작해 중복 없이 이어지는 차원으로 나눈다. 이어질 때 행이 늘어나는(fan-out) 차원(주문 단위 지표와 상품 카테고리)으로는 합계(`SUM`)와 행 수(`COUNT`) 지표를 나누지 못한다. 중복 없이 세는 지표(`COUNT_DISTINCT`), 평균, 중앙값은 `grain`의 한 건을 차원 값마다 한 번만 반영해 나눈다. 개수 지표에는 차원별 합이 전체보다 클 수 있다고 `result_notes`에 적는다.
- fan-out 되는 필터는 `EXISTS`로 건다. 다만 결과를 나누는 차원도 같은 fan-out 관계를 거치면, 조인한 행에 조건을 걸어 필터와 차원이 같은 행을 보게 한다. 같은 fan-out 관계를 거치는 필터가 여럿이면 한 행이 모두 만족해야 한다.
- fan-out 되는 부정 필터는 해당하는 행이 하나도 없다는 뜻이다. 같은 fan-out 관계를 거치는 차원이나 긍정 필터가 있으면 같은 행에 건다. 부정 필터끼리는 각각 해당하는 행이 하나도 없어야 한다.
- 지표의 `grain` 한 건에 주문이 여러 건 이어질 수 있으면(고객 단위 지표), 조인에는 배송 완료 주문(`valid_order`)에 속한 행만 쓴다.
- `grain`이 다른 지표를 함께 쓰면 지표마다 따로 집계한 뒤 결과를 나눈 차원으로 결합한다.
- 지표를 결합할 때 한쪽에만 있는 차원값도 남긴다. 값이 없는 지표는 비워 두고, 개수 지표만 0으로 채운다.
- fan-out은 관계의 `type`으로 판정한다. 판정과 처리는 `src/text_to_sql/joins.py`의 `plan_joins`가 정하고, 검증기와 컴파일러는 그 결과를 쓴다.
- 지표의 값은 `source`의 컬럼을 `aggregation`으로 집계한 것이다. SQL 식은 적지 않는다. 컴파일러와 Power BI가 같은 정의에서 각자의 식을 만든다. 컬럼 둘을 계산한 값을 집계하면 `source.column`을 목록으로 적고 `source.operation`에 계산을 적는다. `add`는 두 컬럼의 합, `days_between`은 첫 컬럼의 날짜부터 둘째 컬럼의 날짜까지의 일수(시각은 버린다)다.
- 지표의 원천 테이블은 `grain.attribute`와 이름이 같은 컬럼으로 그 개념에 조인한다.
- 비율 지표의 `numerator`와 `denominator`에는 지표 `id`를 적는다. 분자와 분모를 각각 집계한 뒤 나누며, 둘 다 나눌 수 있는 차원으로만 나눈다.
- 지표는 다른 언급이 없으면 배송 완료 주문만 센다.
- `default_filters`에는 조건을 다시 쓰지 않고 업무 규칙의 `id`를 `rule`로 적는다. 원천 테이블이 이미 그 조건으로 걸러져 있으면 비워 둔다.
- 규칙의 `condition`은 `scope.table`의 한 행에 거는 SQL 조건이다. 날짜는 `{analysis_start_date}`처럼 `reference_dates`의 `id`를 중괄호로 감싸 적고, 컴파일러가 값으로 바꾼다.
- `group_with`에는 늘 함께 나눠야 하는 차원의 `id`를 적는다. 이 차원은 컴파일러가 붙이고, IR에는 질문이 말한 차원만 적는다.
- 값이나 판정이 NULL이면 SQL은 조건을 참도 거짓도 아닌 모름으로 본다. 그대로 두면, 특히 부정할 때 남아야 할 것이 빠지거나 빠져야 할 것이 남아 질문의 뜻과 다른 결과가 나온다. 이를 막기 위해 NULL의 뜻을 아래처럼 정한다.
  - 차원값이 NULL이면 `null_label`을 값으로 본다. 결과를 나눌 때, 지표를 결합할 때, 부정 필터(`!=`, `not_in`)에 모두 적용하고, 크기 비교에서는 뺀다.
  - 규칙의 판정이 NULL이면 판정할 수 없다는 뜻이다. 그 행은 규칙에 해당한다고도, 해당하지 않는다고도 보지 않는다. 그래서 해당하는 행이 하나도 없어야 하는 조건은 판정할 수 없는 행이 섞이면 만족하지 않은 것으로 본다. 판정할 수 있는데 값이 없는 경우는 규칙이 거짓을 내게 쓴다.
- `result_notes`는 그 차원으로 해당 지표를 나눌 때 결과와 함께 보여 줄 안내 문구다.
