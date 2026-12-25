# 이커머스·마켓플레이스 대표 KPI와 Olist 데이터 계산 가능 여부

- 판단 근거: `_workspace/gap/brief.md:3-14`(있는 데이터), `_workspace/gap/brief.md:16-18`(없는 데이터). 시스템(IR)으로 되는지는 판단하지 않았다.
- 대부분의 출처는 주문 상태 필터를 정하지 않는다. Metabase 예시 SQL만 결제된 주문(`financial_status='paid'`)으로 한정한다[S20].
- "먼저 묶기"는 계산식 구조에서 내가 적은 것이다. "나눔·비교" 칸은 출처에 나온 것만 적었고, 없으면 `-`다.
- [S#]는 4절 출처 번호다.

## 1. 계산할 수 있는 KPI

| 번호 | 이름 | 다른 이름 | 계산식(조건) / 먼저 묶기 | 나눔·기간 | 비교 | 출처 |
|---|---|---|---|---|---|---|
| K01 | 총거래액 GMV | gross bookings | 기간에 거래된 상품 판매액 합. 배송비 포함 여부는 출처가 다름(5절) | 기간 | - | S13,S16,S17 |
| K02 | 총매출 Gross sales | - | 할인·반품 차감 전 매출. 상품 가격 합 | 기간 | 이전 기간·전년 | S1,S4 |
| K03 | 주문 수 Orders | Number of transactions | 접수된 주문 수 | 시·일·주·월·분기·연 | 이전 기간 | S1,S8 |
| K04 | 평균 주문 금액 AOV | Average order size | (gross sales - 할인) / 주문 수. 단순형은 매출 / 주문 수. 주문별 합 먼저. 할인 데이터는 없음 | 시·일·주·월·분기·연·요일·시간대 | 이전 기간 | S2,S7,S8,S16 |
| K05 | 주문당 상품 수 UPT | Average basket size, units per transaction | 판매 수량 / 거래 수. 주문별 상품 행 수 먼저 | - | - | S9 |
| K06 | 전년 대비 성장률 YoY growth | - | (올해 매출 - 작년 매출) / 작년 매출 ×100 | 연(2017·2018 겹치는 달) | 월간 대비(MoM)와 함께 | S10 |
| K07 | 상품·카테고리별 매출 Sales by product | - | 상품별 매출 합, 배송비 제외 | 상품, 상품 유형 | - | S2 |
| K08 | 지역별 매출 Sales by billing location | - | 청구지 국가·지역별 매출. 여기서는 고객 주(state)로 대신 | 지역 | - | S2 |
| K09 | 상품별 판매 수량·매출 순위 | Top-performing products | 상품별 수량, 매출 후 상위 N | 상품 | 상위 N | S19 |
| K10 | ABC 등급 | Pareto 분석 | 상품을 매출 순 누적해 80%=A, 다음 15%=B, 마지막 5%=C | 최근 28일 | 누적 비중 | S6 |
| K11 | 구매 고객 수 Customers | Purchasers | 주문한 고객 수(고객 중복 제거) | 기간 | - | S1 |
| K12 | 신규 고객 수 New customers | First-time purchasers | 처음 주문한 고객 수. 고객별 첫 주문일 먼저 | 기간 | - | S1,S29 |
| K13 | 재방문 고객 수 Returning customers | - | 이전 주문 이력이 있는 주문 고객 수 | 기간 | - | S1,S5 |
| K14 | 재방문 고객 비율 Returning customer rate | Repeat purchase rate | 재방문(2회 이상 주문) 고객 / 전체 주문 고객. 고객별 주문 수 먼저 | 첫 구매 월 코호트 | 목표 대비[S20] | S1,S7,S8,S20 |
| K15 | 기간 내 재구매율 Repurchase rate | - | 기간 안에 2회 이상 산 고객 / 기간 고객 | 기간 | - | S7 |
| K16 | 재구매 거래 비중 | Sharetribe의 repeat purchase rate(K14와 다름) | 재구매 거래 수 / 전체 거래 수 | - | - | S17 |
| K17 | 재구매 고객 매출 비중 Repeat buyer volume | New vs returning revenue | 재구매 고객 매출 / 전체 매출. 판매자에도 같은 식 | 기간 | 신규 대비 | S17,S20 |
| K18 | 신규 고객 매출 비중 New customer share | - | 첫 구매 고객 매출 / 전체 매출 ×100 | 기간 | - | S7 |
| K19 | 고객당 매출 Revenue per customer | Amount spent per customer, ARPU | 총매출 / 기간 구매 고객 수 | 코호트, 가입 후 30·60·90·365일[S19] | 코호트 간 | S1,S7,S19 |
| K20 | 구매 빈도 Purchase frequency | - | 총주문 수 / 기간 주문 고객 수 | 기간 | - | S7 |
| K21 | 누적 고객 가치 Historic CLV | - | 고객별 과거 주문 금액 합 | 고객 | 상위 고객[S19] | S18,S19 |
| K22 | 평균 주문 간격 Time between orders | Median days between orders | 한 고객의 연속 주문 사이 일수의 평균 또는 중앙값. 고객별 간격 먼저 | - | - | S18,S19,S20 |
| K23 | 두 번째 주문까지 걸린 시간 Time to second order | - | 고객별 첫·둘째 주문 간격의 분포(이름만 제시) | 첫 구매 상품·카테고리 | - | S20 |
| K24 | 고객별 주문 횟수 분포 Orders per customer | One-time customers | 주문 횟수별 고객 수 | - | - | S5,S19,S20 |
| K25 | 재주문 확률 Repeat order probability | - | (x+1회 이상 고객) / (x회 이상 고객) | 주문 차수 x | 차수 간 | S19 |
| K26 | 코호트 유지율 Cohort retention | Retention rate | 첫 구매 코호트 중 이후 기간에 다시 산 비율. 출처에 수식 없음 | 첫 구매 월 | 최신·과거 코호트 비교 | S13,S5 |
| K27 | GMV 유지율 GMV retention | Dollar retention | 코호트의 n번째 달 지출 / 첫 달 지출. 수요·공급 각각 | 코호트×경과 월 | 코호트 간, 유사 업체, m12 | S15 |
| K28 | RFM | - | 최근성·빈도·금액으로 고객 점수화(Shopify는 11개 군). 점수 기준 미제시 | 고객 | - | S5 |
| K29 | 판매자·구매자 집중도 Concentration | Top X share | 상위 X 판매자(구매자)의 GMV / 전체 GMV. 판매자별 합 먼저 | 판매자, 구매자 | 상위 N | S13,S14 |
| K30 | 구매자 대 판매자 비율 Buyer-to-seller ratio | - | 구매자 수 / 판매자 수 | - | - | S17 |
| K31 | 정시 배송률 On-time delivery OTD | OTDR | 예정일 이내 배송 건 / 전체 배송 건 ×100(수령 시각이 있는 주문). Amazon은 추적 가능 배송이 분모 | 기간 | 목표 97% 초과[S24] | S12,S24 |
| K32 | 주문-배송 소요 시간 Order cycle time | Order fulfilment speed, delivery speed | 수령 시각 - 주문 시각의 평균 | 기간 | 이전 기간 | S11,S12,S16,S3 |
| K33 | 평균 운송 시간 Average delivery time | Shipping speed와 비슷(Shopify는 정의 없음) | 출고(인계)~도착 일수 합 / 배송 완료 주문 수 | - | - | S12 |
| K34 | 평균 평점 Average rating | - | 리뷰 점수 평균 | 기간, 상품 | - | S27 |
| K35 | 만족 비율 CSAT | - | 4·5점 응답 / 전체 응답 ×100. 리뷰 점수를 설문 응답으로 보는 것은 내 해석 | 기간 | - | S26 |
| K36 | 리뷰 작성률 Review rate | - | 수집 리뷰 수 / 주문 수 ×100 | 기간 | - | S28 |
| K37 | 리뷰 수 Collected reviews | - | 기간에 모인 리뷰 수 | 날짜 범위 | - | S27 |
| K38 | 결제 수단별 결제액 Payments by method | Payment mix | 수단별 결제 금액 합(환불 없어 gross만) | 결제 수단, 기간 | - | S30 |

공통 비교: Shopify는 모든 대시보드 지표에 이전 기간 대비 증감률을 붙일 수 있고[S3], 보고서에서 이전 기간·전년을 고른다[S4].

## 2. 일부만 계산할 수 있는 KPI

| 번호 | 이름 | 원 정의 | 대신 쓸 것과 빠지는 것 | 출처 |
|---|---|---|---|---|
| P01 | 순매출 Net sales | gross - 할인 - 반품 | 취소를 뺀 상품 매출. 할인·반품 없음 | S1,S7 |
| P02 | 총결제 매출 Total sales | 순매출 + 수수료 + 배송비 + 세금 | 가격 + 배송비 또는 결제액. 세금 구분 없음 | S1 |
| P03 | 판매자 취소율 Cancellation rate | 판매자 취소 주문 / 전체 주문(7일) | 전체 주문 취소 비율. 취소 주체 없음 | S22 |
| P04 | 출고 지연율 Late shipment rate | 출고 예정일 이후 출고 확인 / 전체 주문(10·30일). Walmart는 인계 기준 | 승인→인계 시간. 출고 예정일이 A에 없음 | S22,S24,S25 |
| P05 | 주문 결함률 Order defect rate | 결함 주문 / 주문 수. 결함은 A-to-z 클레임, 차지백, 부정 피드백 | 저평점 주문 비율. 클레임·차지백 없음 | S23,S24 |
| P06 | 완벽 주문율 Perfect order rate | 정시·완전·무손상·정확 주문 / 전체 | 정시 배송률. 손상·누락 없음 | S11,S12 |
| P07 | 주문 이행률 Fill rate | 출고 주문 / 접수 주문 ×100(품절·분할 없이) | 인계 시각 있는 주문 비율. 품절·분할 없음 | S8,S12 |
| P08 | 주문당 배송비 Shipping cost per order | 청구받은 라벨 비용 / 출고 주문 수. 주문 금액 대비 비율도 | 고객에게 매긴 배송비. 실제 비용 없음. 비교: 주문 금액 구간별, 중앙값·p95 병기 | S21 |
| P09 | 고객 생애 가치 LTV/CLV | AOV × 구매 빈도 × 평균 고객 수명(Sharetribe는 ×take rate, Stripe는 순이익) | K21. 수명 정의, 이익, 수수료 없음 | S7,S17,S16,S18 |
| P10 | 이탈률 Churn rate | 기간 중 잃은 고객 / 기초 고객 ×100 | 일정 기간 무구매를 이탈로 직접 정해야 함. 해지 기록 없음 | S8,S17 |
| P11 | 활성 판매자·사용자 Active users | 기간 안에 플랫폼을 이용한 사용자 | 기간 안에 판매(구매)가 있는 판매자(고객). 접속·등록 상품 없음 | S16 |

## 3. 계산할 수 없는 KPI

| 이름 | 없는 데이터 |
|---|---|
| 전환율, 이탈(bounce)률, 장바구니 담기·이탈률, 결제 도달률, 방문당 매출, 세션 | 방문·세션·장바구니 |
| CAC, 판매자 획득 비용, ROAS, CPA, CPC, LTV:CAC | 광고·마케팅 비용 |
| 매출총이익, 이익률, 공헌 이익, GMROI, 공급망 비용 비율 | 원가·비용 |
| Take rate, 순수익 Net revenue | 플랫폼 수수료 |
| 반품률, 환불 | 반품·환불 |
| Sell-through, 재고 회전율, 재고 일수 | 재고 |
| 할인율 | 할인 내역 |
| NPS | 추천 의향 설문 |
| Match rate, search-to-fill, time to sell | 검색·등록 시각 |
| Valid tracking rate | 운송장·배송업체 |
| 고객 응대 지표(FCR, 최초 응답 시간) | 문의 기록 |

## 4. 출처 (확인일 모두 2026-12-23, 괄호는 페이지 날짜)

원문은 WebFetch가 뽑아 준 인용이다.

- S1 Shopify Analytics fields. https://help.shopify.com/en/manual/reports-and-analytics/shopify-reports/report-types/analytics-fields : "returning customers / customers." (앞 10만 자만 읽음)
- S2 Shopify Sales reports. https://help.shopify.com/en/manual/reports-and-analytics/shopify-reports/report-types/default-reports/sales-report : "Equates to gross sales (excluding adjustments) - discounts (excluding adjustments) / number of orders."
- S3 Shopify Overview dashboard. https://help.shopify.com/en/manual/reports-and-analytics/shopify-reports/overview-dashboard/using-the-overview-dashboard.md : "For all metrics, the percentage change from the previous date range can be displayed."
- S4 Shopify Time ranges. https://help.shopify.com/en/manual/reports-and-analytics/shopify-reports/report-types/custom-reports/time-ranges : "Select a predefined date or time range in the sidebar, such as Previous period or Previous year."
- S5 Shopify Customers reports. https://help.shopify.com/en/manual/reports-and-analytics/shopify-reports/report-types/default-reports/customers-reports : "a customer who placed an order, and whose order history already includes at least one order."
- S6 Shopify Inventory reports. https://help.shopify.com/en/manual/reports-and-analytics/shopify-reports/report-types/default-reports/inventory-reports : "Your top selling products that collectively account for 80% of your revenue."
- S7 Shopify blog, basic metrics (2026-12-01). https://www.shopify.com/blog/basic-ecommerce-metrics : "measures what share of your customers bought more than once within a defined period."
- S8 Shopify blog, Ecommerce KPIs (2026-08-15). https://www.shopify.com/blog/7365564-32-key-performance-indicators-kpis-for-ecommerce : "The share of customers who buy from you more than once."
- S9 Shopify Basket size (2026-11-06). https://www.shopify.com/blog/basket-size : "Average basket size = total number of units sold / total number of transactions"
- S10 Shopify Retail metrics (2026-11-06). https://www.shopify.com/blog/retail-metrics : "To calculate YoY growth: [(Current year's sales – Previous year's sales) / Previous year's sales] x 100"
- S11 Shopify Supply chain KPI (2026-12-01). https://www.shopify.com/blog/supply-chain-kpi : "Customer order cycle time measures the duration from when an order is placed to when it is received."
- S12 ShipBob (2026-04-27). https://shipbob.com/blog/supply-chain-metrics : "On-time delivery rate is the percentage of orders delivered on or before the original estimated delivery date."
- S13 a16z 13 metrics (2020-02-21). https://a16z.com/13-metrics-for-marketplace-companies/ : "the % of GMV the top X sellers or buyers account for"
- S14 a16z Glossary. https://a16z.com/the-marketplace-glossary/ : "Take rate is the percentage of the gross merchandise value (GMV) captured by the marketplace."
- S15 a16z GMV retention (2022-04-28). https://a16z.com/gmv-retention-the-marketplace-metric-most-ignore/ : "Your m1 GMV retention is 75%! ($7,500 / $10,000)."
- S16 Stripe (2023-09-26). https://stripe.com/ie/resources/more/14-key-marketplace-metrics : "refers to the total value of all goods or services sold through the marketplace over a specified period of time."
- S17 Sharetribe (2026-12-17 갱신). https://www.sharetribe.com/academy/measure-your-success-key-marketplace-metrics/ : "the share of total transactions that come from returning users."
- S18 Klaviyo (2026-10-29). https://help.klaviyo.com/hc/en-us/articles/360020919731.md : "The average number of days between each of a customer's orders."
- S19 Adobe Commerce 대시보드. https://experienceleague.adobe.com/en/docs/commerce-business-intelligence/mbi/build/dashboards/ootb-dashboards : 도구가 옮겨 쓴 설명만 받음(직접 인용 없음).
- S20 Metabase Repeat purchase. https://www.metabase.com/dashboards/repeat-purchase : "Repeat purchase rate by first-order month (acquisition cohort)."
- S21 Metabase Shipping cost. https://www.metabase.com/metrics/shipping-cost-per-order : "Shipping cost per order = sum of billed label cost / orders shipped"
- S22 Amazon Seller Forums. https://sellercentral.amazon.com/seller-forums/discussions/t/f4a247c2-430d-49c6-9ab7-a10efa0c7953 : "is all seller-cancelled orders as a percentage of total orders during a given seven-day time period"
- S23 Amazon Pay help. https://pay.amazon.com/help/201212270 : "The Order Defect Rate is the number of orders with a defect divided by the number of orders over the period of interest."
- S24 GoDaddy, Amazon seller metrics(제3자, 2022-08-01). https://www.godaddy.com/resources/skills/amazon-seller-metrics : "a percentage of your total tracked shipments that have been delivered by their estimated delivery date."
- S25 Walmart Marketplace (2026-08-17). https://marketplacelearn.walmart.com/guides/performance-dashboard-late-shipment-rate : "tracks the percentage of your self-fulfilled orders not handed off to the carrier by the Expected Ship Date"
- S26 IBM CSAT. https://www.ibm.com/think/topics/csat-customer-satisfaction-score : "divide them by the total number of responses collected, then multiply by 100."
- S27 Shopify Shop review metrics. https://help.shopify.com/en/manual/online-sales-channels/shop/product-reviews/metrics : "The average rating for all of your reviewed products in Shop."
- S28 Okendo (2024-03-21). https://support.okendo.io/en/articles/9069711-reviews-metrics-optimizations : "Review Rate = (Reviews Collected/Orders Placed) x 100"
- S29 GA4 ecommerce purchases(검색 요약만, 페이지 안 엶). https://developers.google.com/analytics/devguides/reporting/data/v1/api-schema : 직접 인용 없음.
- S30 Shopify Finance reports(검색 요약만, 페이지 안 엶). https://help.shopify.com/en/manual/reports-and-analytics/shopify-reports/report-types/default-reports/finances-report : 직접 인용 없음. K38의 근거가 약하다.

## 5. 확인하지 못한 것

- 열지 못함: Amazon Seller Central 공식 도움말(로그인·메뉴만 나옴), Amazon 정책 PDF(압축), Amazon Supply Chain 안내(500), NetSuite·Triple Whale(403). Amazon 정의는 포럼 글, Amazon Pay, GoDaddy로 대신했다.
- 정의가 엇갈림
  - GMV: a16z는 거래된 상품의 판매액, Sharetribe는 고객이 낸 총액. 배송비·취소 처리를 정한 출처 없음.
  - AOV: Shopify는 (gross - 할인) / 주문, Stripe·Shopify 32 KPI 글은 매출 / 주문.
  - 재구매율: Shopify·Metabase는 고객 기준(K14), Sharetribe는 거래 기준(K16).
  - ODR 기간: GoDaddy는 60일, 검색에서 본 다른 안내 글은 30일(안 엶).
- 근거 문장을 찾지 못함(KPI로 넣지 않음): 평균 할부 횟수·할부 주문 비중, 전체(주체 무관) 주문 취소율, 승인→인계 처리 시간, 리뷰 답변 소요 시간, 저평점 비율, 카테고리별 매출 비중(상품별 분해만 확인), 이동 평균·이동 합계(이커머스 대시보드 출처에서 못 찾음), 전체 평균 대비 비교.
- K31의 97%는 Amazon 판매자 기준이며 일반 목표가 아니다.
