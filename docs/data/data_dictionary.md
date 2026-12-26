# 데이터 사전

쿼리할 때 보는 silver와 gold의 테이블·컬럼 요약이다. 데이터를 빠르게 파악하려고 만든 사본이라 정본이 아니며, 다른 곳과 어긋나면 다른 곳을 따른다. 검증 결과와 수치는 `data_quality.md`에 있다.

## 한눈에 보기

| 테이블 | 한 행 | 키 | 조인 |
| --- | --- | --- | --- |
| [`silver.orders`](#silverorders) | 주문 | `order_id` | `customer_id` → customers |
| [`silver.order_items`](#silverorder_items) | 주문 안의 상품 항목 | `order_id`, `order_item_id` | `order_id` → orders, `product_id` → products, `seller_id` → sellers |
| [`silver.order_payments`](#silverorder_payments) | 주문의 결제 한 건 | `order_id`, `payment_sequential` | `order_id` → orders |
| [`silver.order_reviews`](#silverorder_reviews) | 주문에 달린 리뷰 | `review_id`, `order_id` | `order_id` → orders |
| [`silver.customers`](#silvercustomers) | 주문마다 새로 만든 고객 레코드 | `customer_id` | |
| [`silver.products`](#silverproducts) | 상품 | `product_id` | `product_category_name` → product_category_name_translation_all |
| [`silver.sellers`](#silversellers) | 판매자 | `seller_id` | |
| [`silver.product_category_name_translation_all`](#카테고리-번역) | 상품 카테고리 | `product_category_name` | |
| [`silver.geolocation`](#silvergeolocation) | 우편번호 앞자리의 좌표 하나 | 없음 | 우편번호 앞자리. 바로 조인하면 행이 늘어난다 |
| [`silver.city_corrections`](#silvercity_corrections) | 도시명 교정 규칙 | `state`, `zip_code_prefix`, `original_city` | |
| [`silver.v_order_quality`](#silverv_order_quality) | 주문(뷰) | `order_id` | `order_id` → orders |
| [`gold.fact_orders`](#goldfact_orders) | 모든 상태의 주문 | `order_id` | `order_id` → orders |
| [`gold.fact_order_items`](#goldfact_order_items) | 모든 상태의 주문에 든 상품 | `order_id`, `order_item_id` | `order_id` → fact_orders, `product_id` → dim_products, `seller_id` → dim_sellers |
| [`gold.fact_payments`](#goldfact_payments) | 모든 상태의 주문에 딸린 결제 한 건 | `order_id`, `payment_sequential` | `order_id` → fact_orders |
| [`gold.fact_reviews`](#goldfact_reviews) | 모든 상태의 주문에 달린 리뷰 | `review_id`, `order_id` | `order_id` → fact_orders |
| [`gold.dim_customers`](#golddim_customers) | 모든 고객 | `customer_unique_id` | `customer_unique_id` → fact_orders |
| [`gold.customer_rfm`](#goldcustomer_rfm) | 2017년 이후 첫 구매한 고객의 RFM 점수와 세그먼트 | `customer_unique_id` | `customer_unique_id` → dim_customers |
| [`gold.dim_sellers`](#golddim_sellers) | 판매자 | `seller_id` | `seller_id` → fact_order_items |
| [`gold.dim_products`](#golddim_products) | 상품 | `product_id` | `product_id` → fact_order_items |
| [`gold.dim_locations`](#golddim_locations) | 우편번호 앞자리 | `zip_code_prefix` | `zip_code_prefix` → customers의 `customer_zip_code_prefix`, sellers의 `seller_zip_code_prefix` |

쿼리할 때 틀리기 쉬운 점:

- 고객 수와 재구매는 `customer_unique_id`로 센다. `customer_id`는 주문마다 다르다.
- `order_items`와 `order_payments`를 `orders`에 함께 조인하면 금액이 중복된다. 주문별로 먼저 합친 뒤 조인한다.
- `order_item_id`는 순번이다. 상품 수량은 `SUM`이 아니라 `COUNT(*)`로 센다.
- 상품 항목, 결제, 리뷰가 없는 주문이 있다. 모든 주문을 남기려면 `LEFT JOIN`을 쓴다.
- 금액 단위는 브라질 헤알(BRL)이다.

## 기본 테이블

NULL 칸에 "있음"이 없으면 지금 데이터에 NULL이 없다.

### silver.orders

| 컬럼 | 타입 | NULL | 의미 |
| --- | --- | --- | --- |
| `order_id` | VARCHAR | | 주문 식별자 |
| `customer_id` | VARCHAR | | 이 주문의 고객 레코드 식별자 |
| `order_status` | VARCHAR | | 주문의 현재 상태. `delivered`, `shipped`, `canceled`, `unavailable`, `invoiced`, `processing`, `created`, `approved`. `canceled`는 주문 취소이고 환불과 반품 기록은 없다 |
| `purchased_at` | TIMESTAMP | | 주문한 시각 |
| `approved_at` | TIMESTAMP | 있음 | 결제가 승인된 시각 |
| `handed_to_carrier_at` | TIMESTAMP | 있음 | 배송업체에 넘긴 시각 |
| `delivered_at` | TIMESTAMP | 있음 | 고객에게 배송을 마친 시각. 판매자가 여럿인 주문은 먼저 도착한 상품의 시각일 수 있다 |
| `estimated_delivery_date` | DATE | | 주문할 때 안내한 배송 예정일 |

### silver.order_items

| 컬럼 | 타입 | NULL | 의미 |
| --- | --- | --- | --- |
| `order_id` | VARCHAR | | 주문 식별자 |
| `order_item_id` | TINYINT | | 주문 안의 항목 순번. 주문마다 1부터 시작한다 |
| `product_id` | VARCHAR | | 상품 식별자 |
| `seller_id` | VARCHAR | | 판매자 식별자 |
| `shipping_limit_at` | TIMESTAMP | | 판매자가 배송업체에 넘겨야 하는 기한 |
| `price` | DECIMAL(12,2) | | 항목의 판매 가격 |
| `freight_value` | DECIMAL(12,2) | | 항목의 배송비 |

### silver.order_payments

| 컬럼 | 타입 | NULL | 의미 |
| --- | --- | --- | --- |
| `order_id` | VARCHAR | | 주문 식별자 |
| `payment_sequential` | TINYINT | | 주문 안의 결제 순번. 여러 수단으로 나눠 내면 늘어난다 |
| `payment_type` | VARCHAR | | 결제 수단. `credit_card`, `boleto`(은행 납부용 결제 문서), `voucher`, `debit_card`, `not_defined` |
| `payment_installments` | BIGINT | | 할부 횟수. 1은 일시불 |
| `payment_value` | DECIMAL(12,2) | | 결제 금액 |

### silver.order_reviews

| 컬럼 | 타입 | NULL | 의미 |
| --- | --- | --- | --- |
| `review_id` | VARCHAR | | 리뷰 식별자. 여러 주문에 나타날 수 있어 단독으로는 고유하지 않다 |
| `order_id` | VARCHAR | | 주문 식별자 |
| `review_score` | INTEGER | | 평점(1\~5) |
| `review_comment_title` | VARCHAR | 있음 | 리뷰 제목 |
| `review_comment_message` | VARCHAR | 있음 | 리뷰 내용 |
| `review_created_date` | DATE | | 리뷰가 만들어진 날 |
| `review_answered_at` | TIMESTAMP | | 리뷰에 답변한 시각 |

### silver.customers

| 컬럼 | 타입 | NULL | 의미 |
| --- | --- | --- | --- |
| `customer_id` | VARCHAR | | 고객 레코드 식별자. 주문과 잇는 키 |
| `customer_unique_id` | VARCHAR | | 실제 고객 식별자 |
| `customer_zip_code_prefix` | VARCHAR | | 배송지 우편번호 앞 5자리 |
| `customer_state` | VARCHAR | | 배송지 주(`SP` 같은 두 글자) |
| `customer_city` | VARCHAR | | 배송지 도시(소문자로, 악센트 없이 정규화하고 교정한 이름) |

### silver.products

| 컬럼 | 타입 | NULL | 의미 |
| --- | --- | --- | --- |
| `product_id` | VARCHAR | | 상품 식별자 |
| `product_category_name` | VARCHAR | 있음 | 카테고리의 포르투갈어 이름 |
| `product_name_length` | BIGINT | 있음 | 상품명의 글자 수 |
| `product_description_length` | BIGINT | 있음 | 상품 설명의 글자 수 |
| `product_photos_qty` | BIGINT | 있음 | 상품 사진 수 |
| `product_weight_g` | BIGINT | 있음 | 무게(g) |
| `product_length_cm` | BIGINT | 있음 | 길이(cm) |
| `product_height_cm` | BIGINT | 있음 | 높이(cm) |
| `product_width_cm` | BIGINT | 있음 | 너비(cm) |

### silver.sellers

| 컬럼 | 타입 | NULL | 의미 |
| --- | --- | --- | --- |
| `seller_id` | VARCHAR | | 판매자 식별자 |
| `seller_zip_code_prefix` | VARCHAR | | 사업장 우편번호 앞 5자리 |
| `seller_city` | VARCHAR | | 사업장 도시(소문자로, 악센트 없이 정규화하고 교정한 이름) |
| `seller_state` | VARCHAR | | 사업장 주 |

### 카테고리 번역

원본 번역표에 빠진 카테고리를 따로 보완했다. 쿼리에는 둘을 합친 `product_category_name_translation_all`을 쓴다.

| 이름 | 종류 | 내용 |
| --- | --- | --- |
| `silver.product_category_name_translation` | 테이블 | 원본 번역표 |
| `silver.product_category_name_translation_corrections` | 테이블 | 직접 더한 번역. `note`에 이유, `created_at`에 더한 날짜가 있다 |
| `silver.product_category_name_translation_all` | 뷰 | 위 둘을 합친 것 |

`product_category_name_translation_all`의 컬럼:

| 컬럼 | 타입 | NULL | 의미 |
| --- | --- | --- | --- |
| `product_category_name` | VARCHAR | | 카테고리의 포르투갈어 이름 |
| `product_category_name_english` | VARCHAR | | 카테고리의 영어 이름 |
| `source` | VARCHAR | | 번역의 출처. `original`(원본 번역표) 또는 `manual`(직접 더한 것) |

## 정제와 검증용 테이블

### silver.geolocation

우편번호 앞자리 하나에 좌표가 여러 개 있고, 도시나 주가 둘 이상인 경우도 있다.

| 컬럼 | 타입 | NULL | 의미 |
| --- | --- | --- | --- |
| `geolocation_zip_code_prefix` | VARCHAR | | 우편번호 앞 5자리 |
| `geolocation_lat` | DOUBLE | | 위도 |
| `geolocation_lng` | DOUBLE | | 경도 |
| `geolocation_city` | VARCHAR | | 원본 도시명 |
| `geolocation_state` | VARCHAR | | 주 |
| `normalized_city` | VARCHAR | | 소문자로 바꾸고 악센트와 하이픈 같은 표기 차이를 없앤 도시명 |
| `canonical_city` | VARCHAR | | `normalized_city`에 `city_corrections`를 적용한 도시명. 도시로 묶을 때 쓴다 |

### silver.city_corrections

| 컬럼 | 타입 | NULL | 의미 |
| --- | --- | --- | --- |
| `state` | VARCHAR | | 교정할 주 |
| `zip_code_prefix` | VARCHAR | | 교정할 우편번호 앞 5자리 |
| `original_city` | VARCHAR | | 교정 전 도시명(정규화한 이름) |
| `canonical_city` | VARCHAR | | 교정한 도시명 |
| `validation_status` | VARCHAR | | 검증 상태 |
| `correction_reason` | VARCHAR | | 교정한 근거 |

### silver.v_order_quality

주문마다 품질 검사 결과를 참·거짓으로 적은 뷰다. 참이면 문제가 있는 주문이다.

| 컬럼 | 타입 | NULL | 참인 경우 |
| --- | --- | --- | --- |
| `order_id` | VARCHAR | | (주문 식별자) |
| `order_status` | VARCHAR | | (주문 상태) |
| `invalid_purchase_approval` | BOOLEAN | 있음 | 주문 시각이 승인 시각보다 늦다 |
| `invalid_approval_carrier` | BOOLEAN | 있음 | 승인 시각이 배송업체 인계 시각보다 늦다 |
| `invalid_carrier_customer` | BOOLEAN | 있음 | 배송업체 인계 시각이 배송 완료 시각보다 늦다 |
| `delivered_without_customer_date` | BOOLEAN | | 배송 완료 주문인데 배송 완료 시각이 없다 |
| `delivered_without_approved_date` | BOOLEAN | | 배송 완료 주문인데 승인 시각이 없다 |
| `delivered_without_carrier_date` | BOOLEAN | | 배송 완료 주문인데 배송업체 인계 시각이 없다 |
| `delivered_without_payment` | BOOLEAN | | 배송 완료 주문인데 결제가 없다 |
| `delivered_without_order_items` | BOOLEAN | | 배송 완료 주문인데 상품 항목이 없다 |
| `payment_amount_mismatch` | BOOLEAN | 있음 | 주문 금액과 결제 금액의 차이가 0.01을 넘는다 |
| `payment_amount_exceeds_order` | BOOLEAN | 있음 | 결제 금액이 주문 금액보다 0.01 넘게 크다 |
| `payment_amount_below_order` | BOOLEAN | 있음 | 결제 금액이 주문 금액보다 0.01 넘게 작다 |
| `invalid_payment_installments` | BOOLEAN | 있음 | 할부 횟수가 1보다 작은 결제가 있다 |
| `payment_sequence_incomplete` | BOOLEAN | 있음 | 결제 순번이 1번부터 빈 번호 없이 이어지지 않는다 |

NULL은 비교할 값이 없다는 뜻이다. 시각 비교는 한쪽 시각이 없을 때, 금액 비교는 배송 완료가 아니거나 결제 또는 상품 항목이 없을 때, 할부 횟수와 결제 순번 검사는 결제가 없을 때 NULL이다.

## gold

### gold.fact_orders

모든 상태의 주문이 있다. 배송 완료 주문만 보려면 `order_status = 'delivered'`를 건다. 상품이 기록되지 않은 주문은 금액이 NULL이다.

| 컬럼 | 타입 | NULL | 의미 |
| --- | --- | --- | --- |
| `order_id` | VARCHAR | | 주문 식별자 |
| `customer_id` | VARCHAR | | 고객 레코드 식별자 |
| `order_status` | VARCHAR | | 주문 상태 |
| `customer_unique_id` | VARCHAR | | 실제 고객 식별자 |
| `customer_state` | VARCHAR | | 배송지 주 |
| `customer_city` | VARCHAR | | 배송지 도시(소문자로, 악센트 없이 정규화하고 교정한 이름) |
| `purchased_at` | TIMESTAMP | | 주문한 시각 |
| `approved_at` | TIMESTAMP | 있음 | 결제가 승인된 시각 |
| `handed_to_carrier_at` | TIMESTAMP | 있음 | 배송업체에 넘긴 시각. 승인보다 빠른 주문이 있다 |
| `delivered_at` | TIMESTAMP | 있음 | 고객에게 배송된 시각. 판매자가 여럿인 주문은 먼저 도착한 상품의 시각일 수 있다. 배송 완료인데 값이 없는 주문이 8건 있다 |
| `estimated_delivery_date` | DATE | | 배송 예정일 |
| `product_amount` | DECIMAL(38,2) | 있음 | 상품 가격의 합 |
| `freight_amount` | DECIMAL(38,2) | 있음 | 배송비의 합 |
| `order_total_amount` | DECIMAL(38,2) | 있음 | 상품 가격과 배송비의 합. 결제 금액과 다를 수 있다 |
| `review_score` | DOUBLE | 있음 | 리뷰 점수. 리뷰가 둘 이상이면 평균이라 정수가 아닐 수 있다 |
| `purchase_number` | BIGINT | 있음 | 고객의 몇 번째 구매인지. 같은 날의 배송 완료 주문은 한 번의 구매로 묶는다. 배송 완료가 아니면 NULL |

### gold.fact_order_items

모든 상태의 주문에 든 상품이 있다. 배송 완료 주문만 보려면 `order_status = 'delivered'`를 건다.

| 컬럼 | 타입 | NULL | 의미 |
| --- | --- | --- | --- |
| `order_id` | VARCHAR | | 주문 식별자 |
| `order_item_id` | TINYINT | | 주문 안의 상품 순번 |
| `order_status` | VARCHAR | | 주문 상태 |
| `purchased_at` | TIMESTAMP | | 주문한 시각 |
| `customer_id` | VARCHAR | | 주문마다 새로 만든 고객 식별자 |
| `customer_unique_id` | VARCHAR | | 실제 고객 식별자 |
| `customer_state` | VARCHAR | | 배송지 주 |
| `product_id` | VARCHAR | | 상품 식별자 |
| `seller_id` | VARCHAR | | 판매자 식별자 |
| `shipping_limit_at` | TIMESTAMP | | 판매자가 배송업체에 넘겨야 하는 기한 |
| `price` | DECIMAL(12,2) | | 상품 가격 |
| `freight_value` | DECIMAL(12,2) | | 배송비 |
| `distance_km` | DOUBLE | 있음 | 고객과 판매자의 우편번호 대표 좌표 사이 지표면 최단 거리(km). 좌표가 없으면 NULL |
| `shipped_within_state` | BOOLEAN | | 고객의 배송지 주와 판매자의 주가 같은지 |

### gold.fact_payments

모든 상태의 주문에 딸린 결제가 있다. 배송 완료 주문만 보려면 `order_status = 'delivered'`를 건다.

| 컬럼 | 타입 | NULL | 의미 |
| --- | --- | --- | --- |
| `order_id` | VARCHAR | | 주문 식별자 |
| `payment_sequential` | TINYINT | | 주문 안의 결제 순번 |
| `order_status` | VARCHAR | | 주문 상태 |
| `purchased_at` | TIMESTAMP | | 주문한 시각 |
| `customer_id` | VARCHAR | | 주문마다 새로 만든 고객 식별자 |
| `customer_unique_id` | VARCHAR | | 실제 고객 식별자 |
| `customer_state` | VARCHAR | | 배송지 주 |
| `payment_type` | VARCHAR | | 결제 수단 |
| `payment_installments` | BIGINT | | 할부 횟수. 1은 일시불 |
| `payment_value` | DECIMAL(12,2) | | 결제 금액 |

### gold.fact_reviews

모든 상태의 주문에 달린 리뷰가 있다. 배송 완료 주문만 보려면 `order_status = 'delivered'`를 건다. 리뷰 글은 `silver.order_reviews`에만 있다.

| 컬럼 | 타입 | NULL | 의미 |
| --- | --- | --- | --- |
| `review_id` | VARCHAR | | 리뷰 식별자. 여러 주문에 나타날 수 있어 단독으로는 고유하지 않다 |
| `order_id` | VARCHAR | | 주문 식별자 |
| `order_status` | VARCHAR | | 주문 상태 |
| `purchased_at` | TIMESTAMP | | 주문한 시각 |
| `customer_id` | VARCHAR | | 주문마다 새로 만든 고객 식별자 |
| `customer_unique_id` | VARCHAR | | 실제 고객 식별자 |
| `customer_state` | VARCHAR | | 배송지 주 |
| `review_score` | INTEGER | | 평점(1\~5) |
| `review_created_date` | DATE | | 리뷰가 만들어진 날 |
| `review_answered_at` | TIMESTAMP | | 리뷰에 답변한 시각 |

### gold.dim_customers

`gold.fact_orders`를 `customer_unique_id`로 묶은 표다. 모든 고객이 들어 있고, 아래 구매 컬럼은 배송 완료 주문으로만 계산한다. 배송 완료 주문이 없는 고객은 `purchase_date_count`가 0이고 나머지는 NULL이다.

| 컬럼 | 타입 | NULL | 의미 |
| --- | --- | --- | --- |
| `customer_unique_id` | VARCHAR | | 실제 고객 식별자 |
| `first_purchase_at` | TIMESTAMP | 있음 | 첫 구매의 시각 |
| `last_purchase_at` | TIMESTAMP | 있음 | 마지막 주문 시각 |
| `recency_days` | BIGINT | 있음 | 마지막 구매일부터 기준일(2018-09-01)까지의 일수 |
| `purchase_date_count` | BIGINT | | 주문한 날짜 수. 같은 날 여러 주문은 하루로 센다 |
| `second_purchase_at` | TIMESTAMP | 있음 | 두 번째 구매의 시각. 첫 구매와 다른 날짜다. 재구매하지 않았으면 NULL |
| `first_purchase_late` | BOOLEAN | 있음 | 첫 구매의 주문 가운데 하나라도 배송 예정일보다 늦게 왔는지 |
| `first_purchase_review_score` | DOUBLE | 있음 | 첫 구매에 든 주문들의 리뷰 점수 평균 |

### gold.customer_rfm

`gold.dim_customers`에서 첫 주문이 2017-01-01 이후인 고객만 골라 최근성(R), 빈도(F), 금액(M)에 점수를 매긴 표다. 배송 완료 주문으로만 계산한다. 기준일은 2018-09-01이고, 점수는 클수록 좋다.

| 컬럼 | 타입 | NULL | 의미 |
| --- | --- | --- | --- |
| `customer_unique_id` | VARCHAR | | 실제 고객 식별자 |
| `recency_days` | BIGINT | | `gold.dim_customers`의 값 |
| `monetary` | DOUBLE | | 주문한 날 하루당 평균 상품 금액 |
| `r_score` | INTEGER | | 최근성 점수. 60일 이하 3, 365일 이하 2, 그보다 길면 1 |
| `f_score` | INTEGER | | 빈도 점수. 주문한 날짜가 2일 이상이면 2, 하루면 1 |
| `m_score` | INTEGER | | 금액 점수. 270 이상 3, 69 초과 270 미만 2, 69 이하 1 |
| `segment` | VARCHAR | | 점수 조합으로 나눈 고객 묶음. 아래 표의 여섯 값 |

| `segment` | R | F | M |
| --- | --- | --- | --- |
| `신규` | 3 | 1 | 전체 |
| `고액` | 2 | 1 | 3 |
| `일반` | 2 | 1 | 1, 2 |
| `핵심` | 2, 3 | 2 | 2, 3 |
| `소액 재구매` | 2, 3 | 2 | 1 |
| `이탈` | 1 | 전체 | 전체 |

### gold.dim_sellers

배송 완료 주문에서 판 적이 없는 판매자도 있다.

| 컬럼 | 타입 | NULL | 의미 |
| --- | --- | --- | --- |
| `seller_id` | VARCHAR | | 판매자 식별자 |
| `seller_city` | VARCHAR | | 판매자 사업장의 도시(소문자로, 악센트 없이 정규화하고 교정한 이름) |
| `seller_state` | VARCHAR | | 판매자 사업장의 주 |
| `first_sale_at` | TIMESTAMP | 있음 | 첫 판매 시각. 배송 완료 주문만 본다. 없으면 NULL |
| `longest_streak_month_count` | BIGINT | 있음 | 2017-01-01 이후 판매 실적이 끊기지 않고 이어진 가장 긴 개월 수. 그 뒤로 배송 완료 주문이 없으면 NULL |

### gold.dim_products

배송 완료 주문에 없는 상품도 있다.

| 컬럼 | 타입 | NULL | 의미 |
| --- | --- | --- | --- |
| `product_id` | VARCHAR | | 상품 식별자 |
| `product_category_name_english` | VARCHAR | 있음 | 카테고리의 영어 이름. 카테고리가 없는 상품은 NULL |
| `product_photos_qty` | BIGINT | 있음 | 상품 사진 수 |
| `product_weight_g` | BIGINT | 있음 | 무게(g) |

### gold.dim_locations

| 컬럼 | 타입 | NULL | 의미 |
| --- | --- | --- | --- |
| `zip_code_prefix` | VARCHAR | | 우편번호 앞 5자리 |
| `city` | VARCHAR | | 우편번호의 대표 도시 |
| `state` | VARCHAR | | 우편번호의 대표 주 |
| `latitude` | DOUBLE | 있음 | 우편번호 구역의 대표 위도. 고객이나 판매자의 주소가 아니다 |
| `longitude` | DOUBLE | 있음 | 우편번호 구역의 대표 경도. 고객이나 판매자의 주소가 아니다 |
