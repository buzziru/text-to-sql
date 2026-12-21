# 용어집

이 프로젝트에서 새로 만든 말과, 일반 뜻으로 읽으면 잘못 읽히는 말만 적는다.

| 용어 | 정의 | 처음 쓴 곳 |
| --- | --- | --- |
| IR (중간 표현) | LLM이 한국어 질문에서 뽑아 내는 JSON. 온톨로지에 정의된 지표, 차원, 필터의 `id`로만 질문을 적으며, 컴파일러가 이것을 SQL로 바꾼다. 컴파일러 용어에서 빌렸지만 온톨로지가 정의한 범위만 표현한다는 점이 다르다. | `docs/plan.md` |
| 거절 | 질문에 필요한 지표·차원·개념이 온톨로지에 없어 IR을 만들지 못한 경우. 답하지 않고 기록하며, 이 기록은 온톨로지를 보강할 후보가 된다. | `docs/plan.md` |
| IR 일치 | 평가 지표. LLM이 낸 IR이 정답 IR과 같은지 본다. 비교하는 요소는 `docs/plan.md`의 평가 절에 있다. | `docs/plan.md` |
| Customer / OrderCustomer | Customer는 `customer_unique_id`로 식별하는 실제 고객이다. OrderCustomer는 주문마다 새로 발급되는 `customer_id` 단위의 고객 레코드다. Olist의 `customer_id`는 고객 식별자로 읽으면 잘못 읽힌다. 그래서 고객 단위 집계(재구매, 코호트)는 `customer_unique_id`로 한다. | `ontology/concepts/OrderCustomer.yaml` |
| `rfm_monetary` (구매일당 상품 금액) | RFM의 금액(M) 값. 흔히 M은 고객의 총 구매 금액이지만, 이 프로젝트에서는 배송비를 뺀 상품 금액 합계를 주문한 날짜 수로 나눈 값이다. `gold.customer_rfm`의 컬럼 이름은 `monetary`다. | `sql/gold/03_customer_rfm.sql` |
