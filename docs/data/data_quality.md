# 데이터 품질 기록

데이터 검증 결과와 정제 이력을 적는다.

## 1. Payment Domain Validation

### 1.1 Undefined Payment Type

**대상 테이블:** `order_payments`  
**대상 컬럼:** `payment_type`

**검증 규칙**

- 허용된 결제 수단 도메인 확인
- 정의되지 않은 결제 수단 식별

**검증 결과**

| payment_type | row_count |
|---|---:|
| credit_card | 76,795 |
| boleto | 19,784 |
| voucher | 5,775 |
| debit_card | 1,529 |
| not_defined | 3 |

**추가 조사 결과**

- `not_defined` 레코드 3건 모두 `order_status = canceled`
- `payment_value = 0`
- `payment_installments = 1`
- 배송 관련 timestamp 모두 NULL

**판단**

취소된 주문에서 발생한 결제 기록으로 추정된다. 결제 수단이 정의되지 않은 원인을 확정할 수 없으므로 원본 값을 유지한다.

**처리 방침**

- 데이터 삭제 및 값 대체 없음
- Silver Layer 원본 값 유지
- 데이터 품질 예외 사례로 기록

### 1.2 할부 0회와 1번이 없는 결제 순번

**대상 테이블:** `order_payments`  
**대상 컬럼:** `payment_installments`, `payment_sequential`  
**확인한 날:** 2026-12-25

**검증 규칙**

- 할부 횟수는 1 이상이다.
- 한 주문의 결제 순번은 1번부터 빈 번호 없이 이어진다.

**검증 결과**

- 할부 횟수가 0인 결제는 2건이다. 둘 다 신용카드 결제이고 배송 완료 주문이다.
- 결제 순번 1번이 없는 주문은 80건이다. 할부 0회인 2건도 여기에 든다. 1번은 있고 중간 번호가 빈 주문은 없다.

**추가 조사 결과**

- 할부 0회인 2건의 결제 금액(129.94, 58.69)은 상품 가격과 배송비의 합과 같다.
- 순번 1번이 없는 주문의 신용카드 결제는 29건이다. 0회인 2건을 뺀 27건 가운데 25건이 2회 이상이고 2건이 1회다.
- 순번 1번이 없는 80건 가운데 주문 금액을 구할 수 있는 79건은 모두 결제 합계가 주문 금액과 같다.

**판단**

할부 0회는 있을 수 없는 값이지만 실제 횟수는 알 수 없다. 기록이 빠진 결제는 대부분 할부라서 1회로 볼 근거가 없다. 순번 1번이 없는 것은 앞 기록이 빠졌다는 징후이고, 금액이 빠진 흔적은 없다.

**처리 방침**

- 데이터 삭제 및 값 대체 없음
- `silver.v_order_quality`의 `invalid_payment_installments`, `payment_sequence_incomplete`에 표시

## 2. Customer Location Profile

**대상 테이블:** `customers`  
**대상 컬럼:** `customer_state`, `customer_city`

**확인 결과**

| 범위 | 배송지 주가 둘 이상인 고객 | 주별 고객 수의 합 | 전체 고객 수 |
|---|---:|---:|---:|
| `delivered` 주문 | 37 | 93,396 | 93,358 |

```sql
WITH c AS (
    SELECT customer_unique_id, COUNT(DISTINCT customer_state) AS states
    FROM gold.fact_orders
    GROUP BY customer_unique_id
)
SELECT COUNT(*) FILTER (WHERE states > 1), SUM(states), COUNT(*) FROM c;
```

**판단**

같은 고객의 배송지가 주문마다 다른 이유는 데이터에 없다. 오류인지 고객 사정에 따른 변경인지 구분할 수 없으므로 값을 고치지 않는다.

## 3. Order Lifecycle Consistency

**대상 테이블:** `orders`  
**대상 컬럼:** `order_status`, `order_purchase_timestamp`, `order_approved_at`, `order_delivered_carrier_date`, `order_delivered_customer_date`  
**확인한 날:** 2026-12-14

**검증 규칙**

- 주문, 승인, 배송업체 인계, 배송 완료 순서로 시각이 이어진다.
- `delivered` 주문에는 세 시각(승인, 인계, 배송 완료)이 모두 있다.

**검증 결과**

| 위반 | 주문 수 |
|---|---:|
| 주문 > 승인 | 0 |
| 승인 > 배송업체 인계 | 1,359 |
| 배송업체 인계 > 배송 완료 | 23 |
| `delivered`인데 승인 시각 없음 | 14 |
| `delivered`인데 인계 시각 없음 | 2 |
| `delivered`인데 배송 완료 시각 없음 | 8 |

```sql
SELECT
    COUNT(*) FILTER (WHERE invalid_purchase_approval),
    COUNT(*) FILTER (WHERE invalid_approval_carrier),
    COUNT(*) FILTER (WHERE invalid_carrier_customer),
    COUNT(*) FILTER (WHERE delivered_without_approved_date),
    COUNT(*) FILTER (WHERE delivered_without_carrier_date),
    COUNT(*) FILTER (WHERE delivered_without_customer_date)
FROM silver.v_order_quality;
```

**추가 조사 결과**

- `canceled` 주문 625건 가운데 75건에 인계 시각이, 6건에 배송 완료 시각이 있다.
- `delivered`가 아닌 주문에 시각이 없는 것은 그 단계까지 가지 않았기 때문일 수 있어 위반으로 세지 않았다.
- 리뷰의 시점(2026-12-24 확인): 작성일이 구매일보다 빠른 리뷰가 64건(`delivered` 주문 6건)이고, 답변 시각이 작성일보다 빠른 리뷰는 없다. 작성일이 배송 완료일보다 빠른 리뷰는 5,127건이고, 그 가운데 4,706건은 예상 배송일이 지난 뒤에 썼다. 받기 전에도 리뷰를 쓸 수 있어 이것은 위반으로 보지 않는다.
- 발송 기한의 시점(2026-12-24 확인, `order_items`와 `orders`): 구매보다 빠른 기한은 없다. 승인보다 빠른 기한은 상품 항목 127건(주문 116건)이고, 모두 승인이 구매보다 이틀 이상 늦다. 예상 배송일보다 늦은 기한은 128건(주문 104건)이다. 인계가 기한보다 늦은 상품 항목 10,423건(주문 8,861건)은 판매자의 발송 지연이라 위반으로 보지 않는다. 기한이 2020년인 상품 항목이 4건(주문 3건) 있고, 원인은 확인할 수 없다.
- 이웃하지 않은 시각(2026-12-24 확인): 인계가 구매보다 빠른 주문이 166건, 배송 완료가 승인보다 빠른 주문이 61건이다. 배송 완료가 구매보다 빠른 주문은 없다.

**판단**

순서가 뒤바뀌거나 시각이 빠진 원인은 데이터에 없다. `canceled` 주문에 남은 배송 시각은 인계나 배송이 끝난 뒤 취소된 주문일 수 있지만 확인할 수 없다.

**처리 방침**

- 시각을 고치거나 주문을 지우지 않는다.
- 위반 여부를 `silver.v_order_quality`에 주문별로 표시한다.

## 4. Key and Referential Integrity

**대상 테이블:** silver의 원본 테이블 8개  
**확인한 날:** 2026-12-14

**검증 규칙**

- 테이블마다 한 행을 고유하게 가리키는 키가 있다.
- 외래 키의 값은 가리키는 테이블에 있다.

**검증 결과**

| 관계 | 가리키는 행이 없는 행 |
|---|---:|
| `orders.customer_id` → `customers` | 0 |
| `order_items.order_id` → `orders` | 0 |
| `order_items.product_id` → `products` | 0 |
| `order_items.seller_id` → `sellers` | 0 |
| `order_payments.order_id` → `orders` | 0 |
| `order_reviews.order_id` → `orders` | 0 |

`products.product_category_name`은 번역표에 없는 값이 있다(6절).

```sql
SELECT COUNT(*)
FROM silver.order_reviews AS r
ANTI JOIN silver.orders AS o USING (order_id);
```

**추가 조사 결과**

- `review_id`는 고유하지 않다. 789개가 둘 이상의 주문에 나타난다. `review_id`와 `order_id`를 묶으면 고유하다.
- 리뷰가 둘 이상인 주문이 547건이다.
- 반대 방향으로 보면 하위 행이 없는 주문이 있다.

| 없는 것 | 주문 수 | 주문 상태 |
|---|---:|---|
| 상품 항목 | 775 | `unavailable` 603, `canceled` 164, `created` 5, `invoiced` 2, `shipped` 1 |
| 결제 | 1 | `delivered` 1 |
| 리뷰 | 768 | |

**처리 방침**

- silver 테이블에 기본 키를 건다. `order_items`, `order_payments`, `order_reviews`는 복합 키다.
- 하위 행이 없는 주문을 지우지 않는다. 결제나 상품 항목이 없는 `delivered` 주문은 `silver.v_order_quality`에 표시한다.

## 5. Missing Values

**대상 테이블:** `orders`, `order_reviews`, `products`  
**확인한 날:** 2026-12-14

**검증 결과**

원본에서 온 나머지 silver 테이블에는 NULL이 없다.

| 테이블 | 컬럼 | NULL 행 |
|---|---|---:|
| `orders` | `order_approved_at` | 160 |
| `orders` | `order_delivered_carrier_date` | 1,783 |
| `orders` | `order_delivered_customer_date` | 2,965 |
| `order_reviews` | `review_comment_title` | 87,656 |
| `order_reviews` | `review_comment_message` | 58,247 |
| `products` | `product_category_name`, `product_name_lenght`, `product_description_lenght`, `product_photos_qty` | 610 |
| `products` | `product_weight_g`, `product_length_cm`, `product_height_cm`, `product_width_cm` | 2 |

```sql
SELECT
    COUNT(*) FILTER (WHERE product_category_name IS NULL),
    COUNT(*) FILTER (WHERE product_weight_g IS NULL)
FROM silver.products;
```

**추가 조사 결과**

- `orders`의 NULL 가운데 `delivered` 주문에 있는 것은 3절에 적었다.
- 리뷰 56,518건은 제목과 내용이 모두 없다. 점수는 모든 리뷰에 있다.
- `products`의 상품 정보 네 컬럼은 같은 610개 상품에서 함께 비어 있다. 이 상품은 주문 1,451건의 항목 1,603개에 나온다. 크기와 무게 네 컬럼도 같은 2개 상품에서 함께 비어 있다.

**판단**

제목과 내용이 모두 없는 리뷰는 점수만 남긴 것이다. 상품 정보가 빠진 원인은 데이터에 없다.

**처리 방침**

- NULL을 다른 값으로 채우거나 행을 지우지 않는다.

## 6. Category Translation Coverage

**대상 테이블:** `products`, `product_category_name_translation`  
**대상 컬럼:** `product_category_name`  
**확인한 날:** 2026-12-14

**검증 규칙**

- 상품의 카테고리 이름은 모두 번역표에 있다.

**검증 결과**

카테고리 73개 가운데 2개가 원본 번역표(71행)에 없다.

| product_category_name | 상품 수 |
|---|---:|
| `portateis_cozinha_e_preparadores_de_alimentos` | 10 |
| `pc_gamer` | 3 |

```sql
SELECT product_category_name, COUNT(*)
FROM silver.products
ANTI JOIN silver.product_category_name_translation USING (product_category_name)
WHERE product_category_name IS NOT NULL
GROUP BY product_category_name;
```

**처리 방침**

- 원본 번역표를 고치지 않고 빠진 번역 2건을 `silver.product_category_name_translation_corrections`에 더했다.
- 둘을 합친 뷰 `silver.product_category_name_translation_all`을 쓴다. 이 뷰에서 번역이 없는 카테고리는 0개다.

## 7. Zero Freight Value

**대상 테이블:** `order_items`  
**대상 컬럼:** `freight_value`  
**확인한 날:** 2026-12-14

**검증 규칙**

- 가격과 배송비는 음수가 아니다.
- 배송비가 0인 항목을 따로 조사한다.

**검증 결과**

| 컬럼 | 최솟값 | 최댓값 | 0인 항목 |
|---|---:|---:|---:|
| `price` | 0.85 | 6,735.00 | 0 |
| `freight_value` | 0.00 | 409.68 | 383 |

```sql
SELECT s.seller_state, COUNT(*), COUNT(DISTINCT seller_id), COUNT(DISTINCT product_id)
FROM silver.order_items
JOIN silver.sellers AS s USING (seller_id)
WHERE freight_value = 0
GROUP BY s.seller_state;
```

**추가 조사 결과**

- 383개 항목은 모두 SP주 판매자 9명이 판 상품 10개에서 나왔다.
- `relogios_presentes` 214개, `moveis_decoracao` 98개, `ferramentas_jardim` 56개로 세 카테고리가 대부분이다.
- 381개는 `delivered`, 2개는 `shipped` 주문이다.

**판단**

일부 판매자가 특정 상품을 무료로 배송한 것으로 추정한다. 무료 배송 여부를 나타내는 컬럼이 없어 확정할 수 없다.

**처리 방침**

- 원본 값을 유지한다.

## 8. Payment Amount Consistency

**대상 테이블:** `order_items`, `order_payments`  
**대상 컬럼:** `price`, `freight_value`, `payment_value`  
**확인한 날:** 2026-12-14

**검증 규칙**

- `delivered` 주문에서 상품 가격과 배송비의 합은 결제 금액의 합과 같다. 0.01까지의 차이는 일치로 본다.

**검증 결과**

결제가 있는 `delivered` 주문 96,477건을 비교했다.

| 구분 | 주문 수 | 차이의 합(BRL) |
|---|---:|---:|
| 0.01을 넘는 차이 | 299 | |
| 결제 금액이 더 큼 | 260 | 3,031.22 |
| 결제 금액이 더 작음 | 39 | -199.08 |

```sql
SELECT
    COUNT(*) FILTER (WHERE payment_amount_mismatch),
    COUNT(*) FILTER (WHERE payment_amount_exceeds_order),
    COUNT(*) FILTER (WHERE payment_amount_below_order)
FROM silver.v_order_quality;
```

**추가 조사 결과**

- 차이가 0이 아닌 주문은 569건이고, 그 가운데 270건은 차이가 정확히 0.01이다.
- 금액 컬럼이 DOUBLE이던 때에는 부동소수점 오차 때문에 0.01 차이인 주문 87건이 `> 0.01` 조건에 걸려 불일치가 386건으로 나왔다.
- 결제 금액이 더 큰 260건 가운데 252건에 신용카드 결제가 들어 있다.

**판단**

할부 이자가 원인일 수 있지만, 이자나 별도 요금을 적은 컬럼이 없어 확정할 수 없다.

**처리 방침**

- `price`, `freight_value`, `payment_value`를 DECIMAL(12,2)로 바꿨다.
- 금액을 고치거나 주문을 지우지 않는다.
- 불일치 여부와 방향을 `silver.v_order_quality`에 주문별로 표시한다.

## 9. City Name Consistency

**대상 테이블:** `geolocation`, `customers`  
**대상 컬럼:** `geolocation_zip_code_prefix`, `geolocation_city`, `geolocation_state`, `customer_city`  
**확인한 날:** 2026-12-14

**검증 규칙**

- 우편번호 앞자리 하나는 주 하나, 도시 하나에 대응한다.
- 같은 도시는 같은 이름으로 적혀 있다.

**검증 결과**

우편번호 앞자리 19,015개 가운데 도시명이나 주가 둘 이상인 것을 셌다.

| 도시명 | 도시명이 둘 이상인 우편번호 | 주와 도시명의 조합 |
|---|---:|---:|
| 원본(`geolocation_city`) | 8,556 | 8,463 |
| 정규화 뒤(`normalized_city`) | 521 | 6,318 |
| 교정 뒤(`canonical_city`) | 518 | 6,317 |

주가 둘 이상인 우편번호는 8개다. 8개 모두 한쪽 주에는 행이 하나뿐이다.

```sql
WITH zips AS (
    SELECT
        COUNT(DISTINCT geolocation_city) AS original_cities,
        COUNT(DISTINCT normalized_city) AS normalized_cities,
        COUNT(DISTINCT canonical_city) AS canonical_cities,
        COUNT(DISTINCT geolocation_state) AS states
    FROM silver.geolocation
    GROUP BY geolocation_zip_code_prefix
)
SELECT
    COUNT(*),
    COUNT(*) FILTER (WHERE original_cities > 1),
    COUNT(*) FILTER (WHERE normalized_cities > 1),
    COUNT(*) FILTER (WHERE canonical_cities > 1),
    COUNT(*) FILTER (WHERE states > 1)
FROM zips;
```

**추가 조사 결과**

- `adamantina`는 멀리 떨어진 두 우편번호에 나온다. `17800`은 좌표와 고객 데이터가 모두 아다만치나와 맞는다. `07097`의 2행은 좌표가 같은 우편번호의 `guarulhos` 166행과 가깝고, 이 우편번호의 고객 레코드 10건도 모두 `guarulhos`다.
- `florinia`와 `florinea`는 같은 우편번호 `19870`에 나온다. 공식 이름은 Florínea다.
- `sao paulo`가 우편번호 `18271`에 1행 있다. 이 행은 좌표가 같은 우편번호의 `tatui` 112행과 가깝고, 이 우편번호의 고객 레코드 15건도 모두 `tatui`다.
- `customers`에도 우편번호 `19870`에 `florinia`로 적힌 고객 레코드가 1건 있다.
- 정규화 뒤에 남은 차이에는 지구와 상위 도시가 섞인 것(`itabatan`과 `mucuri`), 띄어쓰기 차이(`santa barbara doeste`와 `santa barbara d oeste`), 깨진 문자(`florian&oacute;polis`)가 있다.

**판단**

`07097`의 `adamantina`와 `18271`의 `sao paulo`는 도시명을 잘못 적은 것이고, `florinia`는 철자 오류로 추정한다.

**처리 방침**

- 원본 도시명은 `geolocation_city`에 그대로 두고, 악센트와 아포스트로피를 없애고 소문자로 바꾼 뒤 하이픈과 연속 공백을 공백 하나로 합친 이름을 `normalized_city`에 둔다.
- 교정 규칙은 `silver.city_corrections`에 주, 우편번호, 정규화한 도시명으로 적고, 적용한 이름을 `canonical_city`에 둔다.

| 우편번호 | 교정 전 | 교정 뒤 | 행 |
|---|---|---|---:|
| `07097` | `adamantina` | `guarulhos` | 2 |
| `19870` | `florinia` | `florinea` | 16 |
| `18271` | `sao paulo` | `tatui` | 1 |

- 정규화 뒤에 남은 나머지 차이는 교정하지 않았다.
- `silver.customers`에는 같은 교정 규칙을 `customer_city`에 바로 적용했다. `florinia` 1건이 `florinea`로 바뀌었고, 원본 도시명은 `bronze.customers`에 있다.

### 9.1 갈리는 도시명 추가 교정

**대상 테이블:** `geolocation`, `customers`, `sellers`  
**확인한 날:** 2026-12-22

**확인한 내용**

- 정규화 뒤에도 같은 도시가 여러 이름으로 갈렸다. 철자 차이(`paraty`와 `parati`), 옛 이름이나 줄인 이름(`embu`와 `embu das artes`, `buzios`와 `armacao dos buzios`), 띄어쓰기 차이(`santa barbara doeste`와 `santa barbara d oeste`), 뒤에 붙은 주 이름(`sao paulo sp`), 약어(`sbc`), 깨진 문자(`florian&oacute;polis`)가 있었다.
- 공식 지명은 IBGE의 시와 구역 목록(`https://servicodados.ibge.gov.br/api/v1/localidades/municipios`, `.../distritos`)으로 확인했다.
- `quixada`와 `quixaba`(56828), `buritirama`와 `buritirana`(65935), `maracana`와 `maracaja`(88915), `caraiba`와 `carnaiba`(56820)는 다른 지명일 수 있어 좌표를 비교했다. 같은 우편번호 안에서 두 이름의 점 중앙값이 0.88km, 0.37km, 0.22km, 0.17km 떨어져 있고, 해당 주의 공식 목록에는 뒤쪽 이름만 있다.

**처리 방침**

- `customers`와 `sellers`의 도시명도 `geolocation`과 같은 규칙으로 정규화하고 교정표를 적용한다. 원본은 `bronze`에 있다.
- 데이터 안에서 이름이 갈리는 것만 공식 지명으로 합친다. 공식 지명과 달라도 표기가 하나뿐인 이름과 지역 이름(`taguatinga`, `papucaia`, `novo diamantino`)은 그대로 둔다.
- 도시명은 우편번호의 도시와 다르지만 표기가 틀린 것은 아닌 판매자(`sao paulo`로 적은 `osasco` 등)는 교정하지 않는다.
- 도시명이 아닌 값은 남겼다. 판매자의 `bahia`(48602), `minas gerais`(37165), `parana`(87083), `santa catarina`(88135), `sp`(12903, 16021), `centro`(35660), `04482255`(22790), `vendas@creditparts.com.br`(87025)와 `geolocation`의 `* cidade`(81470)다. `gold.dim_locations`의 대표 도시에는 쓰이지 않는다.
- `santa cecilia de umbuzeiro`는 우편번호 58428\~58434에서 좌표가 `campina grande`와 같아 다른 도시를 잘못 적은 것으로 보인다. 이 우편번호의 대표 도시는 모두 `campina grande`라 교정하지 않았다.

| 테이블 | 교정 규칙이 적용된 행 | 도시 이름 수(주별, 앞 → 뒤) |
|---|---:|---|
| `geolocation` | 1,216 | |
| `customers` | 89 | 4,310 → 4,295 |
| `sellers` | 56 | 636 → 585 |

교정 규칙은 189개를 더했다. 위 행 수에는 앞의 규칙 3개가 적용된 행도 들어 있다. 정규화만으로 표기가 바뀐 행은 `customers` 450행, `sellers` 10행이다. `gold.fact_orders`에서는 529개 주문의 도시명이 바뀌었고 다른 컬럼은 그대로다.
