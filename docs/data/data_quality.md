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

**판단**

순서가 뒤바뀌거나 시각이 빠진 원인은 데이터에 없다. `canceled` 주문에 남은 배송 시각은 인계나 배송이 끝난 뒤 취소된 주문일 수 있지만 확인할 수 없다.

**처리 방침**

- 시각을 고치거나 주문을 지우지 않는다.
- 위반 여부를 `silver.v_order_quality`에 주문별로 표시한다.
