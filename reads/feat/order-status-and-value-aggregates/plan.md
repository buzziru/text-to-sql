# 2-가 계획 근거 (2026-12-23)

결정: `docs/plan.md:37,39,91-96`. 진행: `handoff.md:8,33,38-40,42`.

## 1. 배송 완료 조건

- gold 직접 필터: `sql/gold/02_fact_order_items.sql:33`, `03_fact_orders.sql:23`. 파생: `04_dim_customers.sql:8,21,29`, `05_customer_rfm.sql:12,22`, `06_dim_sellers.sql:11`. 01, 07에는 없음
- silver.orders는 bronze 전체(`sql/silver/01_orders.sql:1-3`): delivered 96478, shipped 1107, canceled 625, unavailable 609, invoiced 314, processing 301, created 5, approved 2
- `ontology/`: `business_rules/valid_order.yaml:9`, `late_delivery.yaml:18`, `delivery_date_recorded.yaml:16`(applies_when), `constraints/order.yaml:11`, `payment_amount.yaml:11`, `concepts/Customer.yaml:7,88,108,117`, `ontology.yaml:12`
- 규약 `ontology/CLAUDE.md:4`(gold 세 테이블은 배송 완료만), `:36`(고객 지표 조인), `:43`(지표 기본)
- default_filters의 valid_order는 `metrics/payment_amount.yaml:25-26`(원천 silver, `:22`)뿐. 나머지는 gold 원천에 기댄다(`ontology/metrics/`, `table:` 줄)
  - fact_orders: customer_count:18, order_count:18, review:19, repeat_customer:18, late_delivery:19,41,63,89
  - fact_order_items: product_revenue:21, freight_amount:20, order_item_count:21, order_total_amount:26, distance:21, seller:20,43
  - dim_customers: repeat_customer:40, repeat_within:18,39
- 코드: `src/text_to_sql/joins.py:24,144-145,177-179`(fan-out 조인에 VALID_ORDER 자동 추가)

## 2. IR과 검증기 (`src/text_to_sql/`)

`ir.py`에서 지표 id를 문자열로 받는 모델
- MetricRef `:582-604`(id, calc, name) / Measure `:446-478`(params, filters, split_by, each)
- Minus `:537-551`, Divide `:554-567`, MetricFilter `:248-278`, Subtrahend `:237-245`, EntityDimension `:380-422`, Having `:607-624`. IR `:680-743`
- 필터: DimensionFilter `:177-190`, TimeRangeFilter `:200-220`, SegmentFilter `:223-234`. 차원: DimensionRef `:141-174`, Elapsed `:127-138`. 기간별 stat은 Each `:428-443`

지표 id를 온톨로지에서 찾는 줄
- `joins.py`: base_metrics `:96`, plan_joins(`:102`) `:116`. 이어서 grain `:117`, aggregation `:129`, source `:132`, default_filters `:142`, grain.attribute `:153`
- `validate.py`: referenced_ids `:39,57,59,72,78,86`, missing_ids `:96`, ir_params_problems `:107,119`, shown 합계 `:146`
- `ontology.py:354` metric_parameters. 지표 모델 `:122-139`

Divide의 조건
- 분자는 MetricRef.filters, 분모는 Divide.filters이고 서로 옮겨 걸리지 않는다(`ir.py:541,557`). IR.filters는 양쪽에 걸린다(`:449-450,763`). SegmentFilter 설명 `:227-228`
- `_check_calc`(`:823-859`)는 같은 지표·같은 조건만 거절(`:838-847`). 양쪽 조건이 같아야 한다는 검사는 없다
- default_filters는 지표마다 따로 붙는다(`joins.py:138-146`)

## 3. 막힌 질문

- (나), (다), (라)가 없어 "적지 못한다"고 한 질문은 `ir_questions.md`, `ideas.md`(`:41-56` 표 포함)에서 찾지 못했다
- `needs`에 걸린 것(`docs/ir_questions.md`)
  - Q32 "주문부터 배송 완료까지 10일 넘게 걸린 주문은 몇 건인가?": dimension delivered_date (`:45,469`)
  - Q75 "2018년 8월 31일 기준으로 배송업체에 넘긴 지 30일이 지났는데 받은 기록이 없는 주문은?": dimension order, handover_date(+day grain), delivered_date, order_status, metric placed_order_count (`:85,1052-1067`)
- eval(괄호는 jsonl 줄)
  - 승인·인계일: D07(dev:7, needs approved_date, carrier_date)
  - 수령일: D11(dev:10), T07(test:7, needs delivered_date), T16(:16), T32(:32), T44(:44)
  - 수령·예정일: D23(dev:21), T21(test:21), T30(:30)
  - 배송 완료 아닌 상태를 거는 정답 SQL, 취소·상태별을 묻는 문장: 찾지 못함
  - ir 빈 문항: D20(dev:18), T27\~T29(test:27-29)는 reject, D33(dev:31)만 ir_pending(같은 주문의 상품 짝)

## 4. 평균 지표

- `freight_per_item`, `average_item_price`, `average_payment_amount`는 `ontology/`, `sql/`, `src/`에 없다. 남은 곳: `eval/dev.jsonl:12`, `eval/test.jsonl:15,22,36`, `docs/plan.md:94`, `handoff.md:8`

| 문항 | needs | 정답 IR 지표 |
| --- | --- | --- |
| D13 | dimension payment_type, payment_installments; metric payment_count, average_payment_amount | payment_count, average_payment_amount |
| T15 | metric freight_per_item; dimension product_weight | freight_per_item |
| T22 | dimension payment_installments; metric payment_count, average_payment_amount | payment_count, average_payment_amount |
| T36 | metric average_item_price | average_item_price, order_item_count |

- `needs`의 뜻: `eval/CLAUDE.md:24,40`, `docs/ir_questions.md:6`
- 지금 average 지표: average_order_value(`ratios.yaml:2`, RATIO), average_distance_km(`distance.yaml:2`), average_delay_days(`late_delivery.yaml:47`), average_delivery_days(`:72`), average_review_score(`review.yaml:2`)
- 지표로 두는 기준: `ontology/CLAUDE.md:69-77`

## 5. divide를 쓰는 IR

dev·test의 ir과 `ir_questions.md` 예시를 파싱해 지표 filters와 divide filters를 비교(공통인 IR.filters 제외). 32개: 같음 25, 다름 7.
- eval 13: D14, D26, T05, T06, T26(2), T34(2), T42(2), T45, T46, T52
- 예시 19: Q03, Q07(3), Q08, Q22(2), Q24, Q25, Q31, Q33, Q34, Q45, Q65, Q70(2), Q72(3)
- 다름(분자/분모 조건 수): T42 2개(1/0), T52(1/0), Q65(1/0), Q72 3개(2/1)
- D26은 filters는 같고 divide에만 split_by가 있다
- Q75 placed_order_count: `docs/ir_questions.md:1057,1058,1062`

## 6. 날짜 (DB 읽기 전용)

NULL 수는 silver.orders 전체 99441 / delivered 96478. 속성 줄은 `ontology/concepts/Order.yaml`(order_status `:28`)

| 컬럼 | NULL | 속성 |
| --- | --- | --- |
| order_approved_at | 160 / 14 | approved_at `:49` |
| order_delivered_carrier_date | 1783 / 2 | delivered_carrier_date `:60` |
| order_delivered_customer_date | 2965 / 8 | delivered_customer_date `:70` |
| order_estimated_delivery_date | 0 / 0 | estimated_delivery_date `:80` |

| 뒤바뀜(시각 비교, 괄호는 날짜 비교) | 전체 | delivered |
| --- | --- | --- |
| 승인<구매 | 0 (0) | 0 (0) |
| 인계<승인 | 1359 (680) | 1350 (674) |
| 수령<인계 | 23 (20) | 23 (20) |
| 수령<구매 | 0 (0) | 0 (0) |
| 인계<구매(참고) | 166 (2) | 165 (2) |

- 비배송 상태의 값 있는 행: 승인 canceled 484/625, shipped 1107/1107. 인계 canceled 75, shipped 1107. 수령 canceled 6뿐
- gold.fact_orders의 날짜는 구매, 수령, 예정뿐. 승인, 인계, order_status 없음
- `ontology/constraints/temporal.yaml:2-21` 구매<=승인(error, `sql/checks/purchase_after_approval.sql`), `:23-46` 승인<=인계<=수령(warning, check 없음)
- 행별 판정 열: `sql/silver/11_v_order_quality.sql:21-41`

## 확인하지 못한 것, 범위 밖

- grep에 `tests/`, `.claude/harness/`가 섞였다: `.claude/harness/check_irs.py:24`, `tests/test_ir.py:78`이 missing_ids를 부른다(내용은 안 읽음)
- 테스트는 실행하지 않았다
