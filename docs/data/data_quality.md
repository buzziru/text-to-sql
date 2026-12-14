데이터 검증 결과와 정제 이력

--- 이하 예시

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