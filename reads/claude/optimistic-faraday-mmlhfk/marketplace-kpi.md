# 마켓플레이스 KPI 조사 (본 날짜 2026-12-25, UTC)

## 근거 수준
- 전부 [검색 요약만]이다. 원문과 페이지 날짜 미확인. 근거 문장은 검색 도구가 옮긴 것이고 "(풀)"은 풀어 쓴 문장이다.
- WebFetch가 Amazon, Mercado Livre, a16z, Lenny's 도메인에서 ENOTFOUND(세션 허용 도메인 밖)로 실패했다. 원문 확인은 허용 필요.
- "계산"은 내 추론이며 주문 상태·시각, 택배사 인계일, 배송 완료일, 예상 배송일이 있다고 가정했다.

## 1. 시장 개척

운영사 공식 문서는 못 찾았다. VC·업체 글이라 근거가 가장 약하다.

| KPI | 정의 | 담당자가 정하는 것 | 근거 문장 / URL |
| --- | --- | --- | --- |
| 판매자 집중도 | 상위 X 판매자의 GMV ÷ 전체 GMV. 지역·카테고리별 | 판매자를 더 모을 카테고리·지역 | "concentration by the % of GMV the top X sellers or buyers account for" (풀) https://a16z.com/13-metrics-for-marketplace-companies/ |
| 판매자 활성화 | 30일 안에 첫 등록과 첫 거래를 마친 판매자 ÷ 가입 판매자 | 온보딩 개선 | "complete their first listing and first successful transaction within 30 days" URL 미특정, 후보 https://origami-marketplace.com/en-gb/multi-vendor-marketplace-kpis/ |
| 판매자 유지 | 가입 1개월·1년 뒤에도 활성인 판매자 비율. 다른 정의: 90일 비활성 판매자 ÷ 활성 판매자(이탈률) | 유지 대상 지역·카테고리 | 근거 문장, URL 모두 미특정 |
| 지역·카테고리별 유동성(수급) | 정해진 계산식 없음. 업체 글은 지역·카테고리별 수요/판매자 비를 말함 | 어느 지역·카테고리에 공급을 더할지 | "per-category and per-city liquidity matter more" (풀). URL 미특정 |

계산: 가입일이 없어 "가입 대비 활성화율"은 불가, 첫 판매 기준 유지율만 된다. match rate는 검색 기록이 없어 뺐다.

## 2. 판매자 관리와 배송

| KPI | 정의 | 담당자가 정하는 것 | 근거 문장 / URL |
| --- | --- | --- | --- |
| Late shipment rate (Amazon) | 예상 발송일 뒤에 발송 확인한 판매자 직접 배송 주문 ÷ 판매자 직접 배송 주문(10일·30일). 목표 4% 미만 | 판매 자격 정지, 판매자 경고 | "when there is no shipment confirmation by the expected ship date." (블로그의 재인용) https://sellercentral.amazon.com/gp/help/external/200285190 |
| Delayed handling time (Mercado Libre) | 발송이 늦은 판매 ÷ me2로 발송한 판매. 평판 등급 상한 녹 10%, 황 15%, 주황 22% | 판매자 평판 등급 | "delayed handling time should not exceed 10% of total orders" 출처 페이지 미특정, 후보 https://developers.mercadolivre.com.br/en_us/sellers-reputation |
| On-time delivery rate (Amazon) | 약속일까지 배송된 추적 가능 판매자 직접 배송 수량 ÷ 그 전체. 90% 이상 | 직접 배송 판매 자격, 배송 개선 | "Amazon expects sellers to maintain 90% or higher OTDR" (풀) 후보 https://m.media-amazon.com/images/G/03/B2B/MFN/Changes_to_Order_Performance_Program_Policy_-_DE.pdf |
| Order defect rate (Amazon) | 결함 주문(부정 피드백, A-to-z 클레임, 카드 지급 거절) ÷ 전체 주문. 1% 미만 | 판매 권한 제한 | "An ODR above 1% may restrict your selling privileges" (풀) https://sellercentral.amazon.com/gp/help/external/G200285170 |

출처 차이
- ODR: 부정 피드백 포함 여부가 요약마다 다르고, 기간은 60일 또는 60\~90일.
- OTDR 기간은 30일/14일, Mercado Libre 녹색 상한은 10%/12%로 갈린다.

계산
- 늦은 발송: 택배사 인계일 > 발송 기한.
- 정시 배송: 배송 완료일 ≤ 예상 배송일(주문 단위).
- ODR: 클레임이 없어 불가. 낮은 리뷰 점수 비율은 대용치일 뿐이다.
- 취소율은 판매자 귀책을 가릴 수 없어 뺐다.

## 3. 재구매와 매출

| KPI | 정의 | 담당자가 정하는 것 | 근거 문장 / URL |
| --- | --- | --- | --- |
| Time between purchases | (Peel) 최근 365일의 두 구매 사이 평균 일수 | 재구매 유도 시점 | "average number of days a customer takes between making two purchases" https://www.peelinsights.com/ecommerce-analytics-explained/time-between-purchases |
| n→n+1 차 평균 간격 | (Klar) n차와 n+1차 주문 간격 합 ÷ n+1차 주문 수. 두 번째 구매까지는 n=1 | 차수별 캠페인 시점 | "SUM(DATEDIF(...)) / Gross Orders WHERE Customer Order Count = n+1" (줄임) https://help.getklar.com/en/articles/6124165-order-time-lag |
| 차수별 재주문 확률 | n+1회 이상 구매 고객 ÷ n회 이상 구매 고객 | 어느 차수 전환에 투자할지 | "customers with ≥ n+1 orders ÷ customers with ≥ n orders" URL 미특정, 후보 https://newsletter.retentionx.com/p/repeat-purchase-rate |
| Returning customer rate | 재구매 고객 ÷ 전체 고객 | 유지와 신규 획득의 비중 | "returning customers divided by total customers" https://help.shopify.com/en/manual/reports-and-analytics/shopify-reports/report-types/default-reports/customers-reports |
| ABC 분석 | 매출 비중으로 A(약 80%), B(15%), C(5%). Shopify는 variant 단위, 최근 28일, 할인 제외, 원가 미반영 | 집중 관리할 상품 | "account for around 80% of your revenue" https://help.shopify.com/en/manual/products/inventory/abc-analysis |

출처 차이
- 간격: Peel 용어집은 365 ÷ (365일 주문 수 ÷ 고객 수)라는 다른 식도 쓴다(https://www.peelinsights.com/glossary/time-between-purchases). RetentionX는 차수별 중앙값을 권한다.
- 재주문 확률: Adobe의 "repeat order probability"는 재주문 수 ÷ 전체 주문 수로, 위의 고객 기준 n→n+1과 다르다(https://experienceleague.adobe.com/docs/commerce-business-intelligence/mbi/analyze/customers/repurchase-behavior.html).
- ABC 비율은 관행 기준(https://www.shopify.com/blog/abc-analysis).
