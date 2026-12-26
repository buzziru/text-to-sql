# IR이 다룰 질문 형태

IR 스키마 초안(`src/text_to_sql/ir.py`)을 만들며 정리한 질문 목록이다. 노트북의 분석 주제(고객 분포, 금액 차이, 주(state)별 고객, 재구매, 코호트, 매출 추이, 카테고리, 배송)와 RFM에서 나올 질문, 그리고 실사용에서 나올 질문을 모았다. 처음 계획한 IR 형태(`{metrics, dimensions, filters, time_grain, order_by, limit}`)로 적을 수 있는지 점검하고, 적지 못하는 형태를 스키마에 더했다.

- 평가셋이 아니다. 평가셋은 이 목록을 참고해 따로 만들고 정답 SQL을 붙인다.
- `needs`는 그 질문에 답하려면 온톨로지에 더할 항목이다. `time_grain:<차원>/<grain>`은 그 차원의 `time_grains`에 더할 값이다.

## 1. 질문 목록과 점검 결과

출처의 N01~N07은 `notebooks/customer_analysis/`의 노트북 번호이고, 거시는 `notebooks/01_Macro.ipynb`다. 난이도는 `eval/CLAUDE.md`의 구분이다. "기존 형태"는 처음 계획한 IR 형태로 적을 수 있는지다.

| id | 질문 | 출처 | 난이도 | 기존 형태 | 더한 IR 요소 |
| --- | --- | --- | --- | --- | --- |
| Q01 | 전체 고객 수는? | N01 | 단일 테이블 | O | |
| Q02 | 배송 완료된 주문 수와 총매출은? | N01 | 조인 | O | |
| Q03 | 주문당 평균 매출과 고객당 평균 매출은? | N01 | 지표·그레인 | X | 지표 나누기 |
| Q04 | 주(state)별 고객 수를 많은 순으로 보여 줘 | N01 | 단일 테이블 | O | |
| Q05 | 고객이 가장 많은 도시 10곳은? | N01 | 단일 테이블 | O | |
| Q06 | 주(state)별 상품 매출, 배송비, 고객 지출은? | N03 | 조인 | O | |
| Q07 | 주(state)별 고객당 평균 매출, 고객당 주문 수, 주문당 평균 배송비는? | N03 | 지표·그레인 | X | 지표 나누기 |
| Q08 | 상품가 대비 배송비 비율이 가장 높은 주 5곳은? | N03 | 지표·그레인 | X | 지표 나누기 |
| Q09 | 매출 상위 10개 카테고리는? | 실사용 | 조인 | O | |
| Q10 | 결제 수단별 결제 금액은? | N02 | 단일 테이블 | O | |
| Q11 | 2018년 월별 매출은? | 실사용 | 시간 조건 | O | 시간 범위 |
| Q12 | 요일별 주문 수는? | 실사용 | 시간 조건 | X | 날짜에서 뽑은 grain |
| Q13 | 2017년 11월 일별 주문 수는? | 실사용 | 시간 조건 | O | 시간 범위 |
| Q14 | 최근 3개월 주(state)별 매출은? | 실사용 | 시간 조건 | X | 최근 기간 |
| Q15 | 해마다 1~8월 매출을 연도별로 비교해 줘 | 실사용 | 시간 조건 | X | 날짜에서 뽑은 grain |
| Q16 | 주(state)별 고객 수와 전체 대비 비중을 합계 행과 함께 보여 줘 | N01 | 지표·그레인 | X | 비중, 합계 행 |
| Q17 | 주(state)별 상품 매출 구성비와 배송비 구성비는? | N03 | 지표·그레인 | X | 비중 |
| Q18 | 2018년 월별 누적 매출은? | 실사용 | 시간 조건 | X | 누적 |
| Q19 | 재구매 고객은 몇 명인가? | N04 | 지표·그레인 | X | 집단 조건 |
| Q20 | 재구매율은? | N04 | 지표·그레인 | O | |
| Q21 | 재구매 고객과 1회 구매 고객의 매출 비중은? | N04 | 지표·그레인 | X | 비중 |
| Q22 | 재구매 고객과 1회 구매 고객의 고객당 주문 수, 고객당 평균 매출, 주문당 평균 매출은? | N04 | 지표·그레인 | X | 지표 나누기 |
| Q23 | 구매 횟수별 고객 수는? | N04 | 지표·그레인 | O | |
| Q24 | 구매 횟수 1회, 2회, 3~4회, 5회 이상 구간별 고객 수와 고객당 평균 매출은? | N04 | 지표·그레인 | X | 구간, 지표 나누기 |
| Q25 | 주문을 두 번 이상 한 고객의 고객당 평균 주문 수는? | N01 | 지표·그레인 | X | 개체별 지표 조건, 지표 나누기 |
| Q26 | 2017년 이후 첫 구매월별 고객 수는? | N05, 유형 1 | 시간 조건 | O | |
| Q27 | 첫 구매월 코호트별, 경과 개월별 활동 고객 수는? | N05, 유형 1 | 시간 조건 | X | 차원별 grain, 경과 기간 |
| Q28 | 첫 구매월 코호트별 경과 개월 리텐션은? | N05, 유형 1 | 시간 조건 | X | 차원별 grain, 경과 기간, 비중 |
| Q29 | 첫 구매 후 90일 안에 다시 구매한 고객은 몇 명인가? | 유형 2 | 시간 조건 | X | 경과 기간 |
| Q30 | 고객들이 첫 구매 후 30일 동안 낸 매출은? | 유형 2 | 시간 조건 | X | 경과 기간 |
| Q31 | 첫 구매월 코호트별로 첫 6개월 동안의 고객당 평균 매출은? | N05, 유형 1·2 | 시간 조건 | X | 경과 기간, 지표 나누기 |
| Q32 | 주문부터 배송 완료까지 10일 넘게 걸린 주문은 몇 건인가? | 실사용 | 시간 조건 | X | 경과 기간 |
| Q33 | 고객이 1,000명 이상인 주(state)의 고객당 평균 매출은? | N03, 유형 3 | 지표·그레인 | X | having, 지표 나누기 |
| Q34 | 판매 상품 수가 100개 이상인 카테고리의 매출과 배송비 비율은? | 유형 3 | 지표·그레인 | X | having, 지표 나누기 |
| Q35 | 2018년에 두 번 이상 주문한 고객은 몇 명인가? | 유형 3 | 시간 조건 | X | 개체별 지표 조건 |
| Q36 | 매출이 1만 헤알 이상인 판매자는 몇 명인가? | 유형 3 | 지표·그레인 | X | 개체별 지표 조건 |
| Q37 | 주(state)마다 매출 상위 3개 카테고리는? | 유형 4 | 조인 | X | 그룹별 상위 N |
| Q38 | 2018년 달마다 주문이 가장 많은 요일은? | 유형 4 | 시간 조건 | X | 그룹별 상위 N, 차원별 grain, 날짜에서 뽑은 grain |
| Q39 | 2018년 월별 매출과 전월 대비 증감률은? | 유형 5 | 시간 조건 | X | 기간 비교 |
| Q40 | 2018년 1~8월 월별 주문 수와 전년 같은 달 주문 수는? | 유형 5 | 시간 조건 | X | 기간 비교 |
| Q41 | 2018년 1분기 매출을 작년 1분기와 비교해 줘 | 유형 5 | 시간 조건 | X | 기간 비교 |
| Q42 | 주(state)별 2018년 1~8월 매출이 작년 같은 기간보다 몇 % 늘었나? | 유형 5 | 시간 조건 | X | 기간 비교 |
| Q43 | RFM 세그먼트별 고객 수와 매출 비중은? | N07 | 지표·그레인 | X | 비중 |
| Q44 | 마지막 구매 후 180일 넘게 지난 재구매 고객은 몇 명인가? | N07 | 지표·그레인 | X | 집단 조건 |
| Q45 | R 점수 3, F 점수 1인 고객의 고객당 평균 매출은? | N07 | 지표·그레인 | X | 지표 나누기 |
| Q46 | 2017년 이후 월별 매출과 3개월 이동평균은? | 거시 | 시간 조건 | X | 이동평균 |
| Q47 | 2017년 이후 달마다 매출 1위 카테고리와 그 달 매출에서 차지하는 비중은? | 거시 | 시간 조건 | X | 그룹별 상위 N, 비중 |
| Q48 | 주문이 100건 이상인 주(state)의 배송 지연율은? | 거시 | 지표·그레인 | X | having |
| Q49 | 첫 주문이 지연된 고객과 제때 받은 고객의 180일 내 재구매율은? | N06 | 지표·그레인 | O | |
| Q50 | 첫 구매 후 90일 내 재구매율은? | N06 | 시간 조건 | O | |
| Q51 | 주문이 1,000건 이상인 카테고리의 주문 수와 평균 리뷰 점수는? | 거시 | 조인 | X | having |
| Q55 | 12개월 이상 연속으로 판매한 판매자는 몇 명인가? | 거시 | 지표·그레인 | O | |
| Q56 | 매출 상위 10% 판매자의 매출 비중은? | 거시 | 지표·그레인 | X | 개체별 집계 차원, 비중 |
| Q57 | 첫 주문 리뷰 점수가 4점 미만, 4점대, 5점인 고객의 180일 내 재구매율은? | N06 | 지표·그레인 | X | 구간 |
| Q58 | 첫 구매 후 365일을 관측할 수 있는 재구매 고객 가운데 1년 안에 다시 산 비율은? | N06 | 지표·그레인 | X | 집단 조건 |
| Q59 | 판매자 매출 십분위별 누적 매출 비중은? | 거시 | 지표·그레인 | X | 개체별 집계 차원, 비중, 누적, 계산 잇기 |
| Q60 | 주(state)별 상품 매출 구성비와 배송비 구성비의 차이는? | N03 | 지표·그레인 | X | 비중, 지표 빼기, 계산 잇기 |
| Q61 | 결제 금액이 주문 금액보다 0.01헤알 넘게 큰 주문은 몇 건인가? | N02 | 합성 질의 | X | 개체별 지표 조건, 지표 빼기 |
| Q62 | 2018년 1분기에 처음 산 고객의 첫 구매월별 1, 2개월 차 재구매 비율은? | N05 | 합성 질의 | X | 차원별 grain, 경과 기간, 비중, 결과 행의 차원 조건 |
| Q63 | 매출 상위 5개 카테고리의 매출과 그 5개의 합계는? | 거시 | 지표·그레인 | X | 보이는 행의 합계 |
| Q64 | 2018년 상반기와 하반기 매출은? | 실사용 | 시간 조건 | X | 기간 비교 |
| Q65 | 1\~2점 리뷰 비율이 높은 카테고리 10개는? 리뷰가 100건 이상인 카테고리만 보고 리뷰 수도 함께 | 빈틈 점검 | 합성 질의 | X | having, 지표별 조건, 지표 나누기 |
| Q66 | 2018년 1\~8월 주(state)별로 고객이 산 금액과 판매자가 판 금액, 그 차이는? | 빈틈 점검 | 합성 질의 | X | 지표별 차원, 지표 빼기 |
| Q67 | 2018년 1\~8월의 월평균 매출은? | 실사용 | 합성 질의 | X | 기간별 재집계 |
| Q68 | 2017년 판매액 상위 10% 판매자가 그해 판매액에서 차지하는 비중은? | 빈틈 점검 | 합성 질의 | X | 개체별 집계 차원, 비중, 결과 행의 차원 조건 |
| Q69 | 주문의 판매자 수별 주문 수와 평균 배송 일수는? | 빈틈 점검 | 합성 질의 | X | 개체별 집계 차원 |
| Q70 | 상품값 대비 배송비 비율이 전국 비율보다 높은 주(state)는? 2018년 1\~8월 기준으로 높은 순 | 빈틈 점검 | 합성 질의 | X | 지표별 차원, 지표 빼기, 계산한 값 조건, 지표 나누기, 계산 잇기 |
| Q71 | 결제 금액이 주문 금액보다 0.01헤알 넘게 큰 주문 가운데 신용카드를 쓴 주문의 비율은? | N02 | 합성 질의 | X | 개체별 지표 조건, 지표 빼기, 개체별 집계 차원, 비중 |
| Q72 | 2017년 이후 첫 구매 고객의 1, 2, 3개월 차 재구매 비율은? 그 달을 끝까지 관측할 수 있는 고객만 센다 | N05 | 합성 질의 | X | 경과 기간, 지표별 조건, 지표 나누기 |
| Q73 | 고객 매출별로 10등분하고 구간별 매출, 구간별 전체 매출 대비 비중과 누적 매출 비중은? | 실사용 | 합성 질의 | X | 개체별 집계 차원, 비중, 누적, 계산 잇기 |
| Q74 | 고객을 매출 100헤알 미만, 100\~300, 300\~1000, 1000헤알 이상으로 나눠서 구간별 매출, 전체 매출 대비 비중, 누적 비중은? | 실사용 | 합성 질의 | X | 개체별 집계 차원, 비중, 누적, 계산 잇기 |
| Q75 | 2018년 8월 31일 기준으로 배송업체에 넘긴 지 30일이 지났는데 받은 기록이 없는 주문은? | 빈틈 점검 | 조인 | X | 개체별 지표 조건(기간 안에 기록이 0건), 모든 상태의 주문 |
| Q76 | 월별 주문 취소율은? | 빈틈 점검 | 집계 | X | 모든 상태의 주문, 지표별 조건, 지표 나누기 |
| Q77 | 주별로 결제 승인부터 배송업체 인계까지 평균 며칠 걸려? | 빈틈 점검 | 집계 | X | 차원값의 집계 |
| Q78 | 같은 상품을 한 주문에 2개 이상 담는 비율이 높은 상품 20개는? 30건 넘게 주문된 상품만 | 질문 점검 | 합성 질의 | X | 개체 조합, 개체별 지표 조건, 지표별 조건, 지표 나누기, having |
| Q79 | 한 주문에 가장 자주 함께 담긴 카테고리 두 개의 짝 15개는? | 질문 점검 | 합성 질의 | X | 한 주문 안의 짝 |
| Q80 | 두 번 이상 산 고객의 첫 구매 금액과 두 번째 구매 금액의 중앙값은? | 질문 점검 | 합성 질의 | X | 개체별 값의 집계, 집단 조건 |
| Q81 | 주문의 배송비가 상품값의 30%를 넘는 주문의 비율은? | 질문 점검 | 합성 질의 | X | 개체별 지표 조건, 개체별 값 나누기, 지표별 조건, 지표 나누기 |
| Q82 | 팔린 상품 가격의 하위 25%와 상위 25%가 갈리는 값은? | 질문 점검 | 합성 질의 | X | 개체별 값의 집계 |
| Q83 | n번째 구매를 한 고객 가운데 다음 구매로 넘어간 비율은? 네 번째 구매까지 | 질문 점검 | 합성 질의 | X | 이웃한 행의 비율, 결과 행의 차원 조건 |
| Q84 | 고객 주(state)별 상품 매출과 매출 순위는? | 질문 점검 | 합성 질의 | X | 순위 값 |
| Q85 | 상품을 매출순으로 쌓아 80%, 95%에서 나눈 등급별 상품 수와 매출은? | 질문 점검 | 합성 질의 | X | 개체별 집계 차원, 누적 비중 등급 |
| Q86 | 판매자 주(state)마다 매출 상위 5개 상품의 매출 합은? | 질문 점검 | 합성 질의 | X | 상위 개체의 몫 |
| Q87 | 2017년에 산 고객을 많이 쓴 순으로 상위 5%, 다음 15%, 나머지로 나눈 고객 수와 매출 비중은? | 질문 점검 | 지표·그레인 | X | 개체별 집계 차원, 비중, 지표 나누기, 크기가 다른 비율 구간 |
| Q88 | 2018년 상반기 판매 개수가 많은 카테고리 5개를 열로 놓은 월별 판매 개수는? | 질문 점검 | 합성 질의 | X | 행을 열로 펼치기 |
| Q89 | 2017년 주문이 50건 이상인 판매자끼리 매출로 나눈 네 등급의 평균 리뷰 점수는? | 질문 점검 | 합성 질의 | X | 개체별 지표 조건, 개체별 집계 차원, 고른 개체 안의 등급 |
| Q90 | 한 주문에 함께 담긴 카테고리 짝 상위 10개가 짝이 있는 주문에서 차지하는 비중은? | 질문 점검 | 합성 질의 | X | 비중, 한 주문 안의 짝 |
| Q91 | 고객 주를 주문당 매출로 다섯 등급으로 나눈 등급별 고객 수는? | 최종 측정 | 합성 질의 | X | 개체별 집계 차원, 개체별 값 나누기, 차원값별 집계 |
| Q92 | 인계부터 수령까지 걸린 평균 시간이 짧은 순으로 판매자를 네 등급으로 나눈 등급별 평균 리뷰 점수는? | 최종 측정 | 합성 질의 | X | 차원값의 집계, 개체별 집계 차원, 평균값으로 묶는 개체 |

기존 형태로 적을 수 있는 질문도 온톨로지 항목이 더 필요할 수 있다. 필요한 항목은 4절 예시의 `needs`에 있다.

## 2. 기존 형태로 적지 못한 것

| 형태 | 질문 | 왜 기존 형태로 안 되나 | 스키마에서 맡는 곳 |
| --- | --- | --- | --- |
| 차원별 grain | Q27, Q28, Q38, Q62 | 최상위 `time_grain` 하나로는 시간 차원 두 개의 단위를 따로 정하지 못한다 | `DimensionRef.grain`, `name` |
| 날짜에서 뽑은 grain | Q12, Q15, Q38 | 요일, 월(1~12), 시간대는 날짜를 자른 값이 아니다 | `Grain`의 `day_of_week`, `month_of_year`, `hour` |
| 경과 기간 | Q27~Q32, Q62, Q72 | 고객마다 다른 기준 시점(첫 구매)에서 잰 기간은 고정 날짜 범위로 적지 못한다 | `Elapsed` |
| 최근 기간 | Q14 | 데이터가 2018년에 끝나 "최근"의 기준일을 날짜로 박을 수 없다 | `TimeRangeFilter.last` |
| 비중, 합계 행 | Q16, Q17, Q21, Q28, Q43, Q47, Q56, Q59, Q60, Q62, Q68, Q71, Q73, Q74, Q87, Q90 | 구성비와 합계 행은 다른 행이나 전체 집계를 함께 봐야 한다 | `Share`, `IR.totals` |
| 누적 | Q18, Q59, Q73, Q74 | 앞 행까지의 합은 행 하나의 집계가 아니다 | `RunningTotal` |
| 이동평균 | Q46 | 앞 기간 여러 개의 값을 함께 봐야 한다 | `MovingAverage` |
| 집단 조건 | Q19, Q44, Q58, Q80 | 업무 규칙이 `default_filters`로만 들어가면 "재구매 고객의 …"처럼 질문이 고른 집단을 적을 곳이 없다 | `SegmentFilter` |
| 구간 | Q24, Q57 | 수치 차원을 구간으로 묶어야 한다 | `DimensionRef.bins` |
| having | Q33, Q34, Q48, Q51, Q65, Q78 | 집계한 결과 행에 거는 조건이다 | `IR.having` |
| 개체별 지표 조건 | Q25, Q35, Q36, Q61, Q71, Q75, Q78, Q81, Q89 | 고객이나 판매자마다 먼저 집계한 값으로 개체를 고른 뒤 다시 집계한다 | `MetricFilter` |
| 그룹별 상위 N | Q37, Q38, Q47 | `limit`이 결과 전체에만 걸린다 | `Limit.per` |
| 기간 비교 | Q39~Q42, Q64 | 비교 기간의 값이 IR의 시간 범위 밖에 있다 | `Change` |
| 계산 잇기 | Q59, Q60, Q70, Q73, Q74 | 비중이나 비율을 구한 결과를 다시 누적하거나 비교해야 한다 | `MetricRef.calc`의 목록 |
| 지표 빼기 | Q60, Q61, Q66, Q70, Q71 | 결과 열이나 개체마다 두 지표의 차이를 구해야 한다 | `Minus`, `MetricFilter.minus` |
| 결과 행의 차원 조건 | Q62, Q68, Q83 | 조건을 집계 앞에 걸면 비중의 분모도 줄어든다 | `DimensionHaving` |
| 보이는 행의 합계 | Q63 | 전체를 다시 집계한 합계는 상위 N의 합계가 아니다 | `IR.totals`의 `shown` |
| 지표별 조건 | Q65, Q72, Q76, Q78, Q81 | IR의 `filters`는 모든 지표에 걸려, 전체 건수 옆에 조건에 맞는 건수를 놓지 못한다 | `Measure.filters` |
| 지표별 차원 | Q66, Q70 | 고객의 주와 판매자의 주처럼 서로 다른 차원으로 나눈 값을 한 행에 놓지 못한다 | `Measure.split_by` |
| 지표 나누기 | Q03, Q07, Q08, Q22, Q24, Q25, Q31, Q33, Q34, Q45, Q65, Q70, Q72, Q76, Q78, Q81, Q87 | 온톨로지에 없는 비율을 질문이 정한다 | `Divide` |
| 기간별 재집계 | Q67 | 기간마다 집계한 값을 다시 평균해야 한다 | `Each` |
| 개체별 집계 차원 | Q56, Q59, Q68, Q69, Q71, Q73, Q74, Q85, Q87, Q89, Q91, Q92 | 개체마다 집계한 값의 크기나 순위로 결과를 나눈다 | `EntityDimension` |
| 개체 조합 | Q78 | 개체 하나로는 한 주문 안의 같은 상품이나 한 판매자에게 다시 온 고객을 가리키지 못한다 | `MetricFilter.per`, `EntityDimension.per` |
| 계산한 값 조건 | Q70 | `Having`은 계산하기 전의 값과 비교한다 | `ColumnHaving` |
| 모든 상태의 주문 | Q75, Q76 | 지표가 배송 완료 주문만 세어 취소나 배송 중인 주문을 볼 수 없다 | 지표를 집계하는 자리의 `orders` |
| 차원값의 집계 | Q77, Q92 | 두 시각 사이의 일수를 평균하려면 기간마다 지표를 새로 만들어야 했다 | `ValueAggregate` |
| 한 주문 안의 짝 | Q79, Q90 | 차원 하나는 상품 항목 하나의 값이라, 같은 주문의 다른 항목 값을 한 행에 함께 놓지 못한다 | `PairDimension` |
| 개체별 값의 집계 | Q80, Q82 | 고객이나 상품 항목마다 구한 금액을 다시 중앙값, 백분위수, 평균으로 모으지 못한다 | `ValueAggregate.of`의 `EntityMetric` |
| 개체별 값 나누기 | Q81, Q91 | 개체마다 구한 두 지표의 비로 개체를 고르거나 묶지 못한다 | `divide`(`MetricFilter`, `EntityDimension`, `EntityMetric`) |
| 이웃한 행의 비율 | Q83 | 시간이 아닌 차원에서 앞뒤 행의 값을 가리키지 못한다 | `Step` |
| 순위 값 | Q84 | 순위로 행을 고를 수는 있지만 순위를 값으로 내지 못한다 | `Rank` |
| 누적 비중 등급 | Q85 | 누적값으로 개체를 다시 묶지 못한다 | `EntityDimension.cumulative_share` |
| 상위 개체의 몫 | Q86 | `limit`이 고른 행을 다시 묶어 더하지 못한다 | `Measure.top` |
| 크기가 다른 비율 구간 | Q87 | 개체 수가 같은 등급과 상위 하나로만 나뉘어, 5%, 15%, 80%처럼 크기가 다른 구간을 한 열로 내지 못한다 | `EntityDimension.top_percent`의 목록 |
| 행을 열로 펼치기 | Q88 | 차원의 값마다 열을 하나씩 만드는 자리가 없다 | `Spread` |
| 고른 개체 안의 등급 | Q89 | 지표로 고른 개체끼리 등급을 매기지 못하고 전체에서 매긴다 | `EntityDimension.filters`의 `MetricFilter` |
| 차원값별 집계 | Q91 | 등급을 나누거나 고르는 대상이 개체뿐이라 주나 카테고리를 집계한 값으로 묶지 못한다 | `per`에 적은 범주 차원 |
| 평균값으로 묶는 개체 | Q92 | 온톨로지의 지표로만 개체를 묶어, 개체에 든 값의 평균으로 묶지 못한다 | `EntityDimension.metric`의 `ValueDivisor` |

각 요소의 뜻은 `src/text_to_sql/ir.py`와 `src/text_to_sql/values.py`의 docstring에 있다.

## 3. IR로 적지 않는 질문

온톨로지에 항목을 더하면 IR을 바꾸지 않고 답할 수 있는 질문이다. 지표나 개체 속성으로 미리 계산해 둔다.

- 재구매 간격의 중앙값은?(N04): 고객별 첫 재구매 간격을 고객 속성으로 두고 중앙값 지표를 만든다.

IR로 적지 못하는 질문과 그 까닭은 `docs/ideas.md`의 "검토한 아이디어"에 있다.

## 4. 예시 IR

### Q01 전체 고객 수는?

```json
{"id": "Q01", "needs": [], "ir": {"metrics": [{"id": "customer_count"}]}}
```

### Q02 배송 완료된 주문 수와 총매출은?

```json
{"id": "Q02", "needs": [], "ir": {"metrics": [{"id": "order_count"}, {"id": "product_amount"}]}}
```

### Q03 주문당 평균 매출과 고객당 평균 매출은?

```json
{"id": "Q03", "needs": [], "ir": {"metrics": [{"id": "average_order_value"}, {"id": "product_amount", "calc": [{"type": "divide", "metric": "customer_count"}], "name": "revenue_per_customer"}]}}
```

### Q04 주(state)별 고객 수를 많은 순으로 보여 줘

```json
{"id": "Q04", "needs": [], "ir": {
  "metrics": [{"id": "customer_count"}],
  "dimensions": [{"id": "customer_state"}],
  "order_by": [{"by": "customer_count", "direction": "desc"}]
}}
```

### Q05 고객이 가장 많은 도시 10곳은?

```json
{"id": "Q05", "needs": [], "ir": {
  "metrics": [{"id": "customer_count"}],
  "dimensions": [{"id": "customer_city"}],
  "order_by": [{"by": "customer_count", "direction": "desc"}],
  "limit": {"n": 10}
}}
```

### Q06 주(state)별 상품 매출, 배송비, 고객 지출은?

```json
{"id": "Q06", "needs": [], "ir": {
  "metrics": [{"id": "product_amount"}, {"id": "freight_amount"}, {"id": "order_total_amount"}],
  "dimensions": [{"id": "customer_state"}]
}}
```

### Q07 주(state)별 고객당 평균 매출, 고객당 주문 수, 주문당 평균 배송비는?

```json
{"id": "Q07", "needs": [], "ir": {
  "metrics": [{"id": "product_amount", "calc": [{"type": "divide", "metric": "customer_count"}], "name": "revenue_per_customer"}, {"id": "order_count", "calc": [{"type": "divide", "metric": "customer_count"}], "name": "orders_per_customer"}, {"id": "freight_amount", "calc": [{"type": "divide", "metric": "order_count"}], "name": "freight_per_order"}],
  "dimensions": [{"id": "customer_state"}]
}}
```

### Q08 상품가 대비 배송비 비율이 가장 높은 주 5곳은?

```json
{"id": "Q08", "needs": [], "ir": {
  "metrics": [{"id": "freight_amount", "calc": [{"type": "divide", "metric": "product_amount"}], "name": "freight_to_product_ratio"}],
  "dimensions": [{"id": "customer_state"}],
  "order_by": [{"by": "freight_to_product_ratio", "direction": "desc"}],
  "limit": {"n": 5}
}}
```

### Q09 매출 상위 10개 카테고리는?

```json
{"id": "Q09", "needs": [], "ir": {
  "metrics": [{"id": "product_amount"}],
  "dimensions": [{"id": "product_category"}],
  "order_by": [{"by": "product_amount", "direction": "desc"}],
  "limit": {"n": 10}
}}
```

### Q10 결제 수단별 결제 금액은?

```json
{"id": "Q10", "needs": [], "ir": {
  "metrics": [{"id": "payment_amount"}],
  "dimensions": [{"id": "payment_type"}]
}}
```

### Q11 2018년 월별 매출은?

```json
{"id": "Q11", "needs": [], "ir": {
  "metrics": [{"id": "product_amount"}],
  "dimensions": [{"id": "purchase_date", "grain": "month"}],
  "filters": [{"kind": "time_range", "dimension": "purchase_date", "start": "2018-01-01", "end": "2019-01-01"}],
  "order_by": [{"by": "purchase_date"}]
}}
```

### Q12 요일별 주문 수는?

```json
{"id": "Q12", "needs": [], "ir": {
  "metrics": [{"id": "order_count"}],
  "dimensions": [{"id": "purchase_date", "grain": "day_of_week"}],
  "order_by": [{"by": "purchase_date"}]
}}
```

### Q13 2017년 11월 일별 주문 수는?

```json
{"id": "Q13", "needs": [], "ir": {
  "metrics": [{"id": "order_count"}],
  "dimensions": [{"id": "purchase_date", "grain": "day"}],
  "filters": [{"kind": "time_range", "dimension": "purchase_date", "start": "2017-11-01", "end": "2017-12-01"}],
  "order_by": [{"by": "purchase_date"}]
}}
```

### Q14 최근 3개월 주(state)별 매출은?

```json
{"id": "Q14", "needs": [], "ir": {
  "metrics": [{"id": "product_amount"}],
  "dimensions": [{"id": "customer_state"}],
  "filters": [{"kind": "time_range", "dimension": "purchase_date", "last": {"n": 3, "unit": "month"}}],
  "order_by": [{"by": "product_amount", "direction": "desc"}]
}}
```

### Q15 해마다 1~8월 매출을 연도별로 비교해 줘

연도별 매출을 같은 달 범위로 맞춰 보는 질문이다.

```json
{"id": "Q15", "needs": ["time_grain:purchase_date/month_of_year"], "ir": {
  "metrics": [{"id": "product_amount"}],
  "dimensions": [{"id": "purchase_date", "grain": "year"}],
  "filters": [{"kind": "dimension", "dimension": {"id": "purchase_date", "grain": "month_of_year"}, "op": "<=", "value": 8}],
  "order_by": [{"by": "purchase_date"}]
}}
```

### Q16 주(state)별 고객 수와 전체 대비 비중을 합계 행과 함께 보여 줘

```json
{"id": "Q16", "needs": [], "ir": {
  "metrics": [
    {"id": "customer_count"},
    {"id": "customer_count", "calc": [{"type": "share"}], "name": "customer_share"}
  ],
  "dimensions": [{"id": "customer_state"}],
  "order_by": [{"by": "customer_count", "direction": "desc"}],
  "totals": "all"
}}
```

### Q17 주(state)별 상품 매출 구성비와 배송비 구성비는?

```json
{"id": "Q17", "needs": [], "ir": {
  "metrics": [
    {"id": "product_amount", "calc": [{"type": "share"}], "name": "revenue_share"},
    {"id": "freight_amount", "calc": [{"type": "share"}], "name": "freight_share"}
  ],
  "dimensions": [{"id": "customer_state"}],
  "order_by": [{"by": "revenue_share", "direction": "desc"}]
}}
```

### Q18 2018년 월별 누적 매출은?

```json
{"id": "Q18", "needs": [], "ir": {
  "metrics": [
    {"id": "product_amount"},
    {"id": "product_amount", "calc": [{"type": "running_total", "along": "purchase_date"}], "name": "cumulative_revenue"}
  ],
  "dimensions": [{"id": "purchase_date", "grain": "month"}],
  "filters": [{"kind": "time_range", "dimension": "purchase_date", "start": "2018-01-01", "end": "2019-01-01"}],
  "order_by": [{"by": "purchase_date"}]
}}
```

### Q19 재구매 고객은 몇 명인가?

```json
{"id": "Q19", "needs": [], "ir": {
  "metrics": [{"id": "customer_count"}],
  "filters": [{"kind": "segment", "rule": "repeat_customer"}]
}}
```

### Q20 재구매율은?

```json
{"id": "Q20", "needs": [], "ir": {"metrics": [{"id": "repeat_customer_rate"}]}}
```

### Q21 재구매 고객과 1회 구매 고객의 매출 비중은?

```json
{"id": "Q21", "needs": [], "ir": {
  "metrics": [
    {"id": "product_amount"},
    {"id": "product_amount", "calc": [{"type": "share"}], "name": "revenue_share"}
  ],
  "dimensions": [{"id": "customer_purchase_type"}]
}}
```

### Q22 재구매 고객과 1회 구매 고객의 고객당 주문 수, 고객당 평균 매출, 주문당 평균 매출은?

```json
{"id": "Q22", "needs": [], "ir": {
  "metrics": [{"id": "order_count", "calc": [{"type": "divide", "metric": "customer_count"}], "name": "orders_per_customer"}, {"id": "product_amount", "calc": [{"type": "divide", "metric": "customer_count"}], "name": "revenue_per_customer"}, {"id": "average_order_value"}],
  "dimensions": [{"id": "customer_purchase_type"}]
}}
```

### Q23 구매 횟수별 고객 수는?

```json
{"id": "Q23", "needs": [], "ir": {
  "metrics": [{"id": "customer_count"}],
  "dimensions": [{"id": "purchase_date_count"}],
  "order_by": [{"by": "purchase_date_count"}]
}}
```

### Q24 구매 횟수 1회, 2회, 3~4회, 5회 이상 구간별 고객 수와 고객당 평균 매출은?

구매 횟수는 1 이상이므로 경계 2, 3, 5가 네 구간을 만든다.

```json
{"id": "Q24", "needs": [], "ir": {
  "metrics": [{"id": "customer_count"}, {"id": "product_amount", "calc": [{"type": "divide", "metric": "customer_count"}], "name": "revenue_per_customer"}],
  "dimensions": [{"id": "purchase_date_count", "bins": [2, 3, 5]}],
  "order_by": [{"by": "purchase_date_count"}]
}}
```

### Q25 주문을 두 번 이상 한 고객의 고객당 평균 주문 수는?

N01은 주문 수로 고객을 골라 `repeat_customer` 규칙과 기준이 다르므로 개체별 지표 조건으로 적는다.

```json
{"id": "Q25", "needs": [], "ir": {
  "metrics": [{"id": "order_count", "calc": [{"type": "divide", "metric": "customer_count"}], "name": "orders_per_customer"}],
  "filters": [{"kind": "metric", "metric": "order_count", "per": "customer", "op": ">=", "value": 2}]
}}
```

### Q26 2017년 이후 첫 구매월별 고객 수는?

`first_purchase_date`는 `gold.dim_customers.first_purchase_at`을 원천으로 둔 고객 단위 시간 차원이다. 첫 구매월은 이 차원의 month grain이므로 따로 두지 않는다.

```json
{"id": "Q26", "needs": [], "ir": {
  "metrics": [{"id": "customer_count"}],
  "dimensions": [{"id": "first_purchase_date", "grain": "month"}],
  "filters": [{"kind": "time_range", "dimension": "first_purchase_date", "start": "2017-01-01"}],
  "order_by": [{"by": "first_purchase_date"}]
}}
```

### Q27 첫 구매월 코호트별, 경과 개월별 활동 고객 수는?

N05의 `after_month`가 경과 기간 차원이다.

```json
{"id": "Q27", "needs": [], "ir": {
  "metrics": [{"id": "customer_count"}],
  "dimensions": [
    {"id": "first_purchase_date", "grain": "month", "name": "cohort_month"},
    {"elapsed": {"start": "first_purchase_date", "end": "purchase_date", "unit": "month"}, "name": "months_since_first"}
  ],
  "filters": [{"kind": "time_range", "dimension": "first_purchase_date", "start": "2017-01-01"}],
  "order_by": [{"by": "cohort_month"}, {"by": "months_since_first"}]
}}
```

### Q28 첫 구매월 코호트별 경과 개월 리텐션은?

분모는 코호트 차원으로만 나눠 다시 센 고객 수, 즉 코호트 크기다.

```json
{"id": "Q28", "needs": [], "ir": {
  "metrics": [{"id": "customer_count", "calc": [{"type": "share", "within": ["cohort_month"]}], "name": "retention"}],
  "dimensions": [
    {"id": "first_purchase_date", "grain": "month", "name": "cohort_month"},
    {"elapsed": {"start": "first_purchase_date", "end": "purchase_date", "unit": "month"}, "name": "months_since_first"}
  ],
  "filters": [{"kind": "time_range", "dimension": "first_purchase_date", "start": "2017-01-01"}],
  "order_by": [{"by": "cohort_month"}, {"by": "months_since_first"}]
}}
```

### Q29 첫 구매 후 90일 안에 다시 구매한 고객은 몇 명인가?

`repeat_customer` 규칙을 따라 경과 일수 1부터 센다.

```json
{"id": "Q29", "needs": [], "ir": {
  "metrics": [{"id": "customer_count"}],
  "filters": [{"kind": "dimension", "dimension": {"elapsed": {"start": "first_purchase_date", "end": "purchase_date", "unit": "day"}}, "op": "between", "value": [1, 90]}]
}}
```

### Q30 고객들이 첫 구매 후 30일 동안 낸 매출은?

```json
{"id": "Q30", "needs": [], "ir": {
  "metrics": [{"id": "product_amount"}],
  "filters": [{"kind": "dimension", "dimension": {"elapsed": {"start": "first_purchase_date", "end": "purchase_date", "unit": "day"}}, "op": "<", "value": 30}]
}}
```

### Q31 첫 구매월 코호트별로 첫 6개월 동안의 고객당 평균 매출은?

첫 구매월을 0개월로 센다. 6개월을 다 관측하지 못한 코호트는 결과 요약에서 알린다.

```json
{"id": "Q31", "needs": [], "ir": {
  "metrics": [{"id": "product_amount", "calc": [{"type": "divide", "metric": "customer_count"}], "name": "revenue_per_customer"}],
  "dimensions": [{"id": "first_purchase_date", "grain": "month"}],
  "filters": [
    {"kind": "time_range", "dimension": "first_purchase_date", "start": "2017-01-01"},
    {"kind": "dimension", "dimension": {"elapsed": {"start": "first_purchase_date", "end": "purchase_date", "unit": "month"}}, "op": "<=", "value": 5}
  ],
  "order_by": [{"by": "first_purchase_date"}]
}}
```

### Q32 주문부터 배송 완료까지 10일 넘게 걸린 주문은 몇 건인가?

```json
{"id": "Q32", "needs": [], "ir": {
  "metrics": [{"id": "order_count"}],
  "filters": [{"kind": "dimension", "dimension": {"elapsed": {"start": "purchase_date", "end": "delivered_date", "unit": "day"}}, "op": ">", "value": 10}]
}}
```

### Q33 고객이 1,000명 이상인 주(state)의 고객당 평균 매출은?

```json
{"id": "Q33", "needs": [], "ir": {
  "metrics": [{"id": "product_amount", "calc": [{"type": "divide", "metric": "customer_count"}], "name": "revenue_per_customer"}],
  "dimensions": [{"id": "customer_state"}],
  "having": [{"metric": "customer_count", "op": ">=", "value": 1000}],
  "order_by": [{"by": "revenue_per_customer", "direction": "desc"}]
}}
```

### Q34 판매 수량이 100개 이상인 카테고리의 매출과 배송비 비율은?

```json
{"id": "Q34", "needs": [], "ir": {
  "metrics": [{"id": "product_amount"}, {"id": "freight_amount", "calc": [{"type": "divide", "metric": "product_amount"}], "name": "freight_to_product_ratio"}],
  "dimensions": [{"id": "product_category"}],
  "having": [{"metric": "order_item_count", "op": ">=", "value": 100}],
  "order_by": [{"by": "product_amount", "direction": "desc"}]
}}
```

### Q35 2018년에 두 번 이상 주문한 고객은 몇 명인가?

고객마다 그 기간의 주문 수를 세어 고르므로 개체별 지표 조건으로 적는다.

```json
{"id": "Q35", "needs": [], "ir": {
  "metrics": [{"id": "customer_count"}],
  "filters": [{
    "kind": "metric", "metric": "order_count", "per": "customer", "op": ">=", "value": 2,
    "filters": [{"kind": "time_range", "dimension": "purchase_date", "start": "2018-01-01", "end": "2019-01-01"}]
  }]
}}
```

### Q36 매출이 1만 헤알 이상인 판매자는 몇 명인가?

```json
{"id": "Q36", "needs": [], "ir": {
  "metrics": [{"id": "seller_count"}],
  "filters": [{"kind": "metric", "metric": "product_amount", "per": "seller", "op": ">=", "value": 10000}]
}}
```

### Q37 주(state)마다 매출 상위 3개 카테고리는?

```json
{"id": "Q37", "needs": [], "ir": {
  "metrics": [{"id": "product_amount"}],
  "dimensions": [{"id": "customer_state"}, {"id": "product_category"}],
  "order_by": [{"by": "product_amount", "direction": "desc"}],
  "limit": {"n": 3, "per": ["customer_state"]}
}}
```

### Q38 2018년 달마다 주문이 가장 많은 요일은?

같은 차원을 grain만 바꿔 두 번 쓰므로 `name`을 붙인다.

```json
{"id": "Q38", "needs": [], "ir": {
  "metrics": [{"id": "order_count"}],
  "dimensions": [
    {"id": "purchase_date", "grain": "month", "name": "purchase_month"},
    {"id": "purchase_date", "grain": "day_of_week", "name": "purchase_weekday"}
  ],
  "filters": [{"kind": "time_range", "dimension": "purchase_date", "start": "2018-01-01", "end": "2019-01-01"}],
  "order_by": [{"by": "order_count", "direction": "desc"}],
  "limit": {"n": 1, "per": ["purchase_month"]}
}}
```

### Q39 2018년 월별 매출과 전월 대비 증감률은?

2018년 1월의 전월 값은 시간 범위 밖인 2017년 12월에서 가져온다.

```json
{"id": "Q39", "needs": [], "ir": {
  "metrics": [
    {"id": "product_amount"},
    {"id": "product_amount", "calc": [{"type": "change", "time_dimension": "purchase_date", "shift": 1, "unit": "month", "output": "pct_change"}], "name": "revenue_mom_pct"}
  ],
  "dimensions": [{"id": "purchase_date", "grain": "month"}],
  "filters": [{"kind": "time_range", "dimension": "purchase_date", "start": "2018-01-01", "end": "2019-01-01"}],
  "order_by": [{"by": "purchase_date"}]
}}
```

### Q40 2018년 1~8월 월별 주문 수와 전년 같은 달 주문 수는?

```json
{"id": "Q40", "needs": [], "ir": {
  "metrics": [
    {"id": "order_count"},
    {"id": "order_count", "calc": [{"type": "change", "time_dimension": "purchase_date", "shift": 1, "unit": "year", "output": "previous"}], "name": "order_count_last_year"}
  ],
  "dimensions": [{"id": "purchase_date", "grain": "month"}],
  "filters": [{"kind": "time_range", "dimension": "purchase_date", "start": "2018-01-01", "end": "2018-09-01"}],
  "order_by": [{"by": "purchase_date"}]
}}
```

### Q41 2018년 1분기 매출을 작년 1분기와 비교해 줘

```json
{"id": "Q41", "needs": [], "ir": {
  "metrics": [
    {"id": "product_amount"},
    {"id": "product_amount", "calc": [{"type": "change", "time_dimension": "purchase_date", "shift": 1, "unit": "year", "output": "previous"}], "name": "revenue_last_year"},
    {"id": "product_amount", "calc": [{"type": "change", "time_dimension": "purchase_date", "shift": 1, "unit": "year", "output": "pct_change"}], "name": "revenue_yoy_pct"}
  ],
  "dimensions": [{"id": "purchase_date", "grain": "quarter"}],
  "filters": [{"kind": "time_range", "dimension": "purchase_date", "start": "2018-01-01", "end": "2018-04-01"}]
}}
```

### Q42 주(state)별 2018년 1~8월 매출이 작년 같은 기간보다 몇 % 늘었나?

결과를 시간으로 나누지 않으므로 `change`가 시간 범위를 통째로 1년 전의 비교 기간으로 옮긴다.

```json
{"id": "Q42", "needs": [], "ir": {
  "metrics": [
    {"id": "product_amount"},
    {"id": "product_amount", "calc": [{"type": "change", "time_dimension": "purchase_date", "shift": 1, "unit": "year", "output": "pct_change"}], "name": "revenue_yoy_pct"}
  ],
  "dimensions": [{"id": "customer_state"}],
  "filters": [{"kind": "time_range", "dimension": "purchase_date", "start": "2018-01-01", "end": "2018-09-01"}],
  "order_by": [{"by": "revenue_yoy_pct", "direction": "desc"}]
}}
```

### Q43 RFM 세그먼트별 고객 수와 매출 비중은?

```json
{"id": "Q43", "needs": [], "ir": {
  "metrics": [
    {"id": "customer_count"},
    {"id": "product_amount", "calc": [{"type": "share"}], "name": "revenue_share"}
  ],
  "dimensions": [{"id": "rfm_segment"}],
  "order_by": [{"by": "revenue_share", "direction": "desc"}]
}}
```

### Q44 마지막 구매 후 180일 넘게 지난 재구매 고객은 몇 명인가?

```json
{"id": "Q44", "needs": [], "ir": {
  "metrics": [{"id": "customer_count"}],
  "filters": [
    {"kind": "dimension", "dimension": {"id": "recency_days"}, "op": ">", "value": 180},
    {"kind": "segment", "rule": "repeat_customer"}
  ]
}}
```

### Q45 R 점수 3, F 점수 1인 고객의 고객당 평균 매출은?

```json
{"id": "Q45", "needs": [], "ir": {
  "metrics": [{"id": "product_amount", "calc": [{"type": "divide", "metric": "customer_count"}], "name": "revenue_per_customer"}],
  "filters": [
    {"kind": "dimension", "dimension": {"id": "r_score"}, "op": "=", "value": 3},
    {"kind": "dimension", "dimension": {"id": "f_score"}, "op": "=", "value": 1}
  ]
}}
```

### Q46 2017년 이후 월별 매출과 3개월 이동평균은?

```json
{"id": "Q46", "needs": [], "ir": {
  "metrics": [
    {"id": "product_amount"},
    {"id": "product_amount", "calc": [{"type": "moving_average", "along": "purchase_date", "n": 3}], "name": "revenue_moving_avg_3m"}
  ],
  "dimensions": [{"id": "purchase_date", "grain": "month"}],
  "filters": [{"kind": "time_range", "dimension": "purchase_date", "start": "2017-01-01"}],
  "order_by": [{"by": "purchase_date"}]
}}
```

### Q47 2017년 이후 달마다 매출 1위 카테고리와 그 달 매출에서 차지하는 비중은?

비중의 분모는 1위만 남기기 전 그 달의 전체 매출이다.

```json
{"id": "Q47", "needs": [], "ir": {
  "metrics": [
    {"id": "product_amount"},
    {"id": "product_amount", "calc": [{"type": "share", "within": ["purchase_month"]}], "name": "revenue_share"}
  ],
  "dimensions": [
    {"id": "purchase_date", "grain": "month", "name": "purchase_month"},
    {"id": "product_category"}
  ],
  "filters": [{"kind": "time_range", "dimension": "purchase_date", "start": "2017-01-01"}],
  "order_by": [{"by": "product_amount", "direction": "desc"}],
  "limit": {"n": 1, "per": ["purchase_month"]}
}}
```

### Q48 주문이 100건 이상인 주(state)의 배송 지연율은?

```json
{"id": "Q48", "needs": [], "ir": {
  "metrics": [{"id": "late_delivery_rate"}],
  "dimensions": [{"id": "customer_state"}],
  "having": [{"metric": "order_count", "op": ">=", "value": 100}],
  "order_by": [{"by": "late_delivery_rate", "direction": "desc"}]
}}
```

### Q49 첫 주문이 지연된 고객과 제때 받은 고객의 180일 내 재구매율은?

```json
{"id": "Q49", "needs": [], "ir": {
  "metrics": [{"id": "repeat_rate_within", "params": {"days": 180}}],
  "dimensions": [{"id": "first_purchase_late"}]
}}
```

### Q50 첫 구매 후 90일 내 재구매율은?

Q29는 관측 기간과 관계없이 재구매한 고객 수를 세므로 Q29의 값을 전체 고객 수로 나누면 이 비율보다 낮게 나온다.

```json
{"id": "Q50", "needs": [], "ir": {"metrics": [{"id": "repeat_rate_within", "params": {"days": 90}}]}}
```

### Q51 주문이 1,000건 이상인 카테고리의 주문 수와 평균 리뷰 점수는?

```json
{"id": "Q51", "needs": [], "ir": {
  "metrics": [{"id": "order_count"}, {"id": "average_review_score"}],
  "dimensions": [{"id": "product_category"}],
  "having": [{"metric": "order_count", "op": ">=", "value": 1000}],
  "order_by": [{"by": "average_review_score", "direction": "desc"}]
}}
```

### Q55 12개월 이상 연속으로 판매한 판매자는 몇 명인가?

```json
{"id": "Q55", "needs": [], "ir": {
  "metrics": [{"id": "seller_count"}],
  "filters": [{"kind": "dimension", "dimension": {"id": "seller_longest_streak"}, "op": ">=", "value": 12}]
}}
```

### Q56 매출 상위 10% 판매자의 매출 비중은?

십분위와 같은 기간으로 매출을 센다. 비중의 분모는 1등급만 남기기 전의 전체 매출이다.

```json
{"id": "Q56", "needs": [], "ir": {
  "metrics": [
    {"id": "product_amount"},
    {"id": "product_amount", "calc": [{"type": "share"}], "name": "revenue_share"}
  ],
  "dimensions": [{"metric": "product_amount", "per": "seller", "filters": [{"kind": "time_range", "dimension": "purchase_date", "start": "2017-01-01"}], "ntile": 10, "name": "seller_revenue_decile"}],
  "filters": [{"kind": "time_range", "dimension": "purchase_date", "start": "2017-01-01"}],
  "order_by": [{"by": "seller_revenue_decile"}],
  "limit": {"n": 1}
}}
```

### Q57 첫 주문 리뷰 점수가 4점 미만, 4점대, 5점인 고객의 180일 내 재구매율은?

리뷰 점수는 5점이 가장 크므로 경계 4, 5가 세 구간을 만든다.

```json
{"id": "Q57", "needs": [], "ir": {
  "metrics": [{"id": "repeat_rate_within", "params": {"days": 180}}],
  "dimensions": [{"id": "first_purchase_review_score", "bins": [4, 5]}],
  "order_by": [{"by": "first_purchase_review_score"}]
}}
```

### Q58 첫 구매 후 365일을 관측할 수 있는 재구매 고객 가운데 1년 안에 다시 산 비율은?

```json
{"id": "Q58", "needs": [], "ir": {
  "metrics": [{"id": "repeat_rate_within", "params": {"days": 365}}],
  "filters": [{"kind": "segment", "rule": "repeat_customer"}]
}}
```

### Q59 판매자 매출 십분위별 누적 매출 비중은?

1등급이 매출 상위 10%라서 등급이 작은 행부터 더하면 상위 판매자의 누적 비중이 된다.

```json
{"id": "Q59", "needs": [], "ir": {
  "metrics": [
    {"id": "product_amount", "calc": [{"type": "share"}, {"type": "running_total", "along": "seller_revenue_decile"}], "name": "cumulative_share"}
  ],
  "dimensions": [
    {"metric": "product_amount", "per": "seller", "filters": [{"kind": "time_range", "dimension": "purchase_date", "start": "2017-01-01"}], "ntile": 10, "name": "seller_revenue_decile"}
  ],
  "filters": [
    {"kind": "time_range", "dimension": "purchase_date", "start": "2017-01-01"}
  ],
  "order_by": [
    {"by": "seller_revenue_decile"}
  ]
}}
```

### Q60 주(state)별 상품 매출 구성비와 배송비 구성비의 차이는?

두 지표에 모두 비중을 구한 뒤 뺀다.

```json
{"id": "Q60", "needs": [], "ir": {
  "metrics": [
    {"id": "product_amount", "calc": [{"type": "share"}, {"type": "minus", "metric": "freight_amount"}], "name": "share_gap"}
  ],
  "dimensions": [
    {"id": "customer_state"}
  ],
  "order_by": [
    {"by": "share_gap", "direction": "desc"}
  ]
}}
```

### Q61 결제 금액이 주문 금액보다 0.01헤알 넘게 큰 주문은 몇 건인가?

```json
{"id": "Q61", "needs": [], "ir": {
  "metrics": [
    {"id": "order_count"}
  ],
  "filters": [
    {"kind": "metric", "metric": "payment_amount", "minus": {"metric": "order_total_amount"}, "per": "order", "op": ">", "value": 0.01}
  ]
}}
```

### Q62 2018년 1분기에 처음 산 고객의 첫 구매월별 1, 2개월 차 재구매 비율은?

경과 개월을 `filters`에 걸면 분모가 그 개월에 산 고객으로 줄어든다.

```json
{"id": "Q62", "needs": [], "ir": {
  "metrics": [
    {"id": "customer_count", "calc": [{"type": "share", "within": ["cohort"]}], "name": "retention"}
  ],
  "dimensions": [
    {"id": "first_purchase_date", "grain": "month", "name": "cohort"},
    {"elapsed": {"start": "first_purchase_date", "end": "purchase_date", "unit": "month"}, "name": "months"}
  ],
  "filters": [
    {"kind": "time_range", "dimension": "first_purchase_date", "start": "2018-01-01", "end": "2018-04-01"}
  ],
  "having": [
    {"dimension": "months", "op": "in", "value": [1, 2]}
  ],
  "order_by": [
    {"by": "cohort"},
    {"by": "months"}
  ]
}}
```

### Q63 매출 상위 5개 카테고리의 매출과 그 5개의 합계는?

```json
{"id": "Q63", "needs": [], "ir": {
  "metrics": [
    {"id": "product_amount"}
  ],
  "dimensions": [
    {"id": "product_category"}
  ],
  "order_by": [
    {"by": "product_amount", "direction": "desc"}
  ],
  "limit": {"n": 5},
  "totals": "shown"
}}
```

### Q64 2018년 상반기와 하반기 매출은?

하반기 범위를 6개월 전으로 옮기면 상반기다.

```json
{"id": "Q64", "needs": [], "ir": {
  "metrics": [
    {"id": "product_amount", "calc": [{"type": "change", "time_dimension": "purchase_date", "shift": 6, "unit": "month", "output": "previous"}], "name": "first_half"},
    {"id": "product_amount"}
  ],
  "filters": [
    {"kind": "time_range", "dimension": "purchase_date", "start": "2018-07-01", "end": "2019-01-01"}
  ]
}}
```

### Q65 1\~2점 리뷰 비율이 높은 카테고리 10개는? 리뷰가 100건 이상인 카테고리만 보고 리뷰 수도 함께

```json
{"id": "Q65", "needs": [], "ir": {
  "metrics": [
    {"id": "review_count"},
    {"id": "review_count", "name": "low_rate", "filters": [{"kind": "dimension", "dimension": {"id": "review_record_score"}, "op": "<=", "value": 2}], "calc": [{"type": "divide", "metric": "review_count"}]}
  ],
  "dimensions": [
    {"id": "product_category"}
  ],
  "having": [
    {"metric": "review_count", "op": ">=", "value": 100}
  ],
  "order_by": [
    {"by": "low_rate", "direction": "desc"}
  ],
  "limit": {
    "n": 10
  }
}}
```

### Q66 2018년 1\~8월 주(state)별로 고객이 산 금액과 판매자가 판 금액, 그 차이는?

행은 고객의 주로 나누고, 판 금액만 판매자의 주로 나눈다.

```json
{"id": "Q66", "needs": [], "ir": {
  "metrics": [
    {"id": "product_amount", "name": "bought"},
    {"id": "product_amount", "name": "sold", "split_by": {"customer_state": "seller_state"}},
    {"id": "product_amount", "name": "gap", "calc": [{"type": "minus", "metric": "product_amount", "split_by": {"customer_state": "seller_state"}}]}
  ],
  "dimensions": [
    {"id": "customer_state"}
  ],
  "filters": [
    {"kind": "time_range", "dimension": "purchase_date", "start": "2018-01-01", "end": "2018-09-01"}
  ]
}}
```

### Q67 2018년 1\~8월의 월평균 매출은?

```json
{"id": "Q67", "needs": [], "ir": {
  "metrics": [
    {"id": "product_amount", "each": {"dimension": "purchase_date", "grain": "month", "stat": "avg"}}
  ],
  "filters": [
    {"kind": "time_range", "dimension": "purchase_date", "start": "2018-01-01", "end": "2018-09-01"}
  ]
}}
```

### Q68 2017년 판매액 상위 10% 판매자가 그해 판매액에서 차지하는 비중은?

개체별 집계와 결과에 같은 기간을 각각 건다.

```json
{"id": "Q68", "needs": [], "ir": {
  "metrics": [
    {"id": "product_amount", "calc": [{"type": "share"}]}
  ],
  "dimensions": [
    {"metric": "product_amount", "per": "seller", "filters": [{"kind": "time_range", "dimension": "purchase_date", "start": "2017-01-01", "end": "2018-01-01"}], "top_percent": 10, "name": "top_seller"}
  ],
  "filters": [
    {"kind": "time_range", "dimension": "purchase_date", "start": "2017-01-01", "end": "2018-01-01"}
  ],
  "having": [
    {"dimension": "top_seller", "op": "=", "value": true}
  ]
}}
```

### Q69 주문의 판매자 수별 주문 수와 평균 배송 일수는?

```json
{"id": "Q69", "needs": [], "ir": {
  "metrics": [
    {"id": "order_count"},
    {"id": "average_delivery_days"}
  ],
  "dimensions": [
    {"metric": "seller_count", "per": "order", "name": "sellers"}
  ]
}}
```

### Q70 상품값 대비 배송비 비율이 전국 비율보다 높은 주(state)는? 2018년 1\~8월 기준으로 높은 순

```json
{"id": "Q70", "needs": [], "ir": {
  "metrics": [
    {"id": "freight_amount", "calc": [{"type": "divide", "metric": "product_amount"}], "name": "freight_to_product_ratio"},
    {"id": "freight_amount", "calc": [{"type": "divide", "metric": "product_amount"}, {"type": "minus", "metric": "freight_amount", "split_by": {"customer_state": null}}], "name": "above_all"}
  ],
  "dimensions": [
    {"id": "customer_state"}
  ],
  "filters": [
    {"kind": "time_range", "dimension": "purchase_date", "start": "2018-01-01", "end": "2018-09-01"}
  ],
  "having": [
    {"column": "above_all", "op": ">", "value": 0}
  ],
  "order_by": [
    {"by": "freight_to_product_ratio", "direction": "desc"}
  ]
}}
```

### Q71 결제 금액이 주문 금액보다 0.01헤알 넘게 큰 주문 가운데 신용카드를 쓴 주문의 비율은?

```json
{"id": "Q71", "needs": [], "ir": {
  "metrics": [
    {"id": "order_count"},
    {"id": "order_count", "name": "share", "calc": [{"type": "share"}]}
  ],
  "dimensions": [
    {"metric": "payment_count", "per": "order", "filters": [{"kind": "dimension", "dimension": {"id": "payment_type"}, "op": "=", "value": "credit_card"}], "bins": [1], "name": "credit_card_payments"}
  ],
  "filters": [
    {"kind": "metric", "metric": "payment_amount", "minus": {"metric": "order_total_amount"}, "per": "order", "op": ">", "value": 0.01}
  ]
}}
```

### Q72 2017년 이후 첫 구매 고객의 1, 2, 3개월 차 재구매 비율은? 그 달을 끝까지 관측할 수 있는 고객만 센다

경과 월마다 관측할 수 있는 첫 구매월이 달라, 분자와 분모에 첫 구매일 범위를 함께 건다. 자료는 2018년 8월까지다.

```json
{"id": "Q72", "needs": [], "ir": {
  "metrics": [
    {"id": "customer_count", "name": "month_1", "filters": [{"kind": "time_range", "dimension": "first_purchase_date", "start": "2017-01-01", "end": "2018-08-01"}, {"kind": "dimension", "dimension": {"elapsed": {"start": "first_purchase_date", "end": "purchase_date", "unit": "month"}}, "op": "=", "value": 1}], "calc": [{"type": "divide", "metric": "customer_count", "filters": [{"kind": "time_range", "dimension": "first_purchase_date", "start": "2017-01-01", "end": "2018-08-01"}]}]},
    {"id": "customer_count", "name": "month_2", "filters": [{"kind": "time_range", "dimension": "first_purchase_date", "start": "2017-01-01", "end": "2018-07-01"}, {"kind": "dimension", "dimension": {"elapsed": {"start": "first_purchase_date", "end": "purchase_date", "unit": "month"}}, "op": "=", "value": 2}], "calc": [{"type": "divide", "metric": "customer_count", "filters": [{"kind": "time_range", "dimension": "first_purchase_date", "start": "2017-01-01", "end": "2018-07-01"}]}]},
    {"id": "customer_count", "name": "month_3", "filters": [{"kind": "time_range", "dimension": "first_purchase_date", "start": "2017-01-01", "end": "2018-06-01"}, {"kind": "dimension", "dimension": {"elapsed": {"start": "first_purchase_date", "end": "purchase_date", "unit": "month"}}, "op": "=", "value": 3}], "calc": [{"type": "divide", "metric": "customer_count", "filters": [{"kind": "time_range", "dimension": "first_purchase_date", "start": "2017-01-01", "end": "2018-06-01"}]}]}
  ]
}}
```

### Q73 고객 매출별로 10등분하고 구간별 매출, 구간별 전체 매출 대비 비중과 누적 매출 비중은?

```json
{"id": "Q73", "needs": [], "ir": {
  "metrics": [
    {"id": "product_amount"},
    {"id": "product_amount", "name": "share", "calc": [{"type": "share"}]},
    {"id": "product_amount", "name": "cumulative_share", "calc": [{"type": "share"}, {"type": "running_total", "along": "grade"}]}
  ],
  "dimensions": [
    {"metric": "product_amount", "per": "customer", "ntile": 10, "name": "grade"}
  ]
}}
```

### Q74 고객을 매출 100헤알 미만, 100\~300, 300\~1000, 1000헤알 이상으로 나눠서 구간별 매출, 전체 매출 대비 비중, 누적 비중은?

```json
{"id": "Q74", "needs": [], "ir": {
  "metrics": [
    {"id": "product_amount"},
    {"id": "product_amount", "name": "share", "calc": [{"type": "share"}]},
    {"id": "product_amount", "name": "cumulative_share", "calc": [{"type": "share"}, {"type": "running_total", "along": "grade"}]}
  ],
  "dimensions": [
    {"metric": "product_amount", "per": "customer", "bins": [100, 300, 1000], "name": "grade"}
  ]
}}
```

### Q75 2018년 8월 31일 기준으로 배송업체에 넘긴 지 30일이 지났는데 받은 기록이 없는 주문은?

"받은 기록이 없다"는 그날까지 받은 건수가 0이라는 개체별 지표 조건으로 적는다. 받은 날이 없는 주문과 그 뒤에 받은 주문이 모두 든다. 30일이 지났다는 조건은 넘긴 날의 범위로 바꿔 적는다. 받지 못한 주문을 찾으므로 두 지표 모두 모든 상태의 주문을 센다.

```json
{"id": "Q75", "needs": [], "ir": {
  "metrics": [{"id": "order_count", "orders": "all"}],
  "dimensions": [{"id": "order"}, {"id": "carrier_date", "grain": "day"}],
  "filters": [
    {"kind": "time_range", "dimension": "carrier_date", "end": "2018-08-02"},
    {"kind": "metric", "metric": "order_count", "orders": "all", "per": "order", "op": "=", "value": 0, "filters": [{"kind": "time_range", "dimension": "delivered_date", "end": "2018-09-01"}]},
    {"kind": "dimension", "dimension": {"id": "order_status"}, "op": "!=", "value": "canceled"}
  ],
  "order_by": [{"by": "carrier_date"}]
}}
```

### Q76 월별 주문 취소율은?

취소한 주문은 주문 상태로 고르고, 전체 주문은 조건 없이 센다. 두 지표 모두 모든 상태의 주문을 센다.

```json
{"id": "Q76", "needs": [], "ir": {
  "metrics": [
    {"id": "order_count", "name": "cancel_rate", "orders": "all",
     "filters": [{"kind": "dimension", "dimension": {"id": "order_status"}, "op": "=", "value": "canceled"}],
     "calc": [{"type": "divide", "metric": "order_count", "orders": "all"}]}
  ],
  "dimensions": [{"id": "purchase_date", "grain": "month"}],
  "order_by": [{"by": "purchase_date"}]
}}
```

### Q77 주별로 결제 승인부터 배송업체 인계까지 평균 며칠 걸려?

온톨로지에 이 기간의 지표가 없어 두 시간 차원 사이의 기간을 주문마다 구해 평균한다.

```json
{"id": "Q77", "needs": [], "ir": {
  "metrics": [
    {"aggregate": "avg", "per": "order", "name": "days_to_carrier",
     "of": {"elapsed": {"start": "approved_date", "end": "carrier_date", "unit": "day"}}}
  ],
  "dimensions": [{"id": "customer_state"}],
  "order_by": [{"by": "customer_state"}]
}}
```

### Q78 같은 상품을 한 주문에 2개 이상 담는 비율이 높은 상품 20개는? 30건 넘게 주문된 상품만

주문과 상품의 조합마다 개수를 센다. `per`를 `order`로 두면 다른 상품을 하나씩 담은 주문도 분자에 든다.

```json
{"id": "Q78", "needs": [], "ir": {
  "metrics": [
    {"id": "order_count"},
    {"id": "order_count", "name": "multiple_rate",
     "filters": [{"kind": "metric", "metric": "order_item_count", "per": ["order", "product"], "op": ">=", "value": 2}],
     "calc": [{"type": "divide", "metric": "order_count"}]}
  ],
  "dimensions": [{"id": "product"}],
  "having": [{"metric": "order_count", "op": ">", "value": 30}],
  "order_by": [{"by": "multiple_rate", "direction": "desc"}],
  "limit": {"n": 20}
}}
```

### Q79 한 주문에 가장 자주 함께 담긴 카테고리 두 개의 짝 15개는?

```json
{"id": "Q79", "needs": [], "ir": {
  "metrics": [{"id": "order_count"}],
  "dimensions": [{"pair": "product_category", "name": "category"}],
  "order_by": [{"by": "order_count", "direction": "desc"}],
  "limit": {"n": 15}
}}
```

### Q80 두 번 이상 산 고객의 첫 구매 금액과 두 번째 구매 금액의 중앙값은?

```json
{"id": "Q80", "needs": [], "ir": {"metrics": [{"aggregate": "median", "name": "first", "per": "customer", "of": {"metric": "product_amount", "filters": [{"kind": "dimension", "dimension": "purchase_number", "op": "=", "value": 1}]}}, {"aggregate": "median", "name": "second", "per": "customer", "of": {"metric": "product_amount", "filters": [{"kind": "dimension", "dimension": "purchase_number", "op": "=", "value": 2}]}}], "filters": [{"kind": "segment", "rule": "repeat_customer"}]}}
```

### Q81 주문의 배송비가 상품값의 30%를 넘는 주문의 비율은?

```json
{"id": "Q81", "needs": [], "ir": {"metrics": [{"id": "order_count", "name": "over_rate", "filters": [{"kind": "metric", "metric": "freight_amount", "divide": {"metric": "product_amount"}, "per": "order", "op": ">", "value": 0.3}], "calc": [{"type": "divide", "metric": "order_count"}]}]}}
```

### Q82 팔린 상품 가격의 하위 25%와 상위 25%가 갈리는 값은?

```json
{"id": "Q82", "needs": [], "ir": {"metrics": [{"aggregate": "percentile", "at": 25, "name": "p25", "per": "order_item", "of": {"metric": "product_amount"}}, {"aggregate": "percentile", "at": 75, "name": "p75", "per": "order_item", "of": {"metric": "product_amount"}}]}}
```

### Q83 n번째 구매를 한 고객 가운데 다음 구매로 넘어간 비율은? 네 번째 구매까지

```json
{"id": "Q83", "needs": [], "ir": {"metrics": [{"id": "customer_count", "name": "next_rate", "calc": [{"type": "step", "along": "purchase_number", "to": "next"}]}], "dimensions": ["purchase_number"], "having": [{"dimension": "purchase_number", "op": "<=", "value": 4}], "order_by": [{"by": "purchase_number"}]}}
```

### Q84 고객 주(state)별 상품 매출과 매출 순위는?

```json
{"id": "Q84", "needs": [], "ir": {"metrics": [{"id": "product_amount"}, {"id": "product_amount", "name": "amount_rank", "calc": [{"type": "rank"}]}], "dimensions": ["customer_state"]}}
```

### Q85 상품을 매출순으로 쌓아 80%, 95%에서 나눈 등급별 상품 수와 매출은?

```json
{"id": "Q85", "needs": [], "ir": {"metrics": [{"id": "sold_product_count"}, {"id": "product_amount"}], "dimensions": [{"name": "grade", "metric": "product_amount", "per": "product", "cumulative_share": [80, 95]}], "order_by": [{"by": "grade"}]}}
```

### Q86 판매자 주(state)마다 매출 상위 5개 상품의 매출 합은?

```json
{"id": "Q86", "needs": [], "ir": {"metrics": [{"id": "product_amount", "name": "top5_amount", "top": {"per": "product", "n": 5}}], "dimensions": ["seller_state"]}}
```

### Q87 2017년에 산 고객을 많이 쓴 순으로 상위 5%, 다음 15%, 나머지로 나눈 고객 수와 매출 비중은?

```json
{"id": "Q87", "needs": [], "ir": {"metrics": [{"id": "customer_count"}, {"id": "product_amount", "name": "per_customer", "calc": [{"type": "divide", "metric": "customer_count"}]}, {"id": "product_amount", "name": "amount_share", "calc": [{"type": "share"}]}], "dimensions": [{"per": "customer", "metric": "product_amount", "filters": [{"kind": "time_range", "dimension": "purchase_date", "start": "2017-01-01", "end": "2018-01-01"}], "top_percent": [5, 20], "name": "spending_tier"}], "filters": [{"kind": "time_range", "dimension": "purchase_date", "start": "2017-01-01", "end": "2018-01-01"}], "order_by": [{"by": "spending_tier"}]}}
```

### Q88 2018년 상반기 판매 개수가 많은 카테고리 5개를 열로 놓은 월별 판매 개수는?

```json
{"id": "Q88", "needs": [], "ir": {"metrics": [{"id": "order_item_count"}], "dimensions": [{"id": "purchase_date", "grain": "month"}, {"id": "product_category"}], "filters": [{"kind": "time_range", "dimension": "purchase_date", "start": "2018-01-01", "end": "2018-07-01"}], "spread": {"dimension": "product_category", "n": 5}, "order_by": [{"by": "purchase_date"}]}}
```

### Q89 2017년 주문이 50건 이상인 판매자끼리 매출로 나눈 네 등급의 평균 리뷰 점수는?

```json
{"id": "Q89", "needs": [], "ir": {"metrics": [{"id": "seller_count"}, {"id": "average_review_score"}], "dimensions": [{"per": "seller", "metric": "product_amount", "filters": [{"kind": "time_range", "dimension": "purchase_date", "start": "2017-01-01", "end": "2018-01-01"}, {"kind": "metric", "per": "seller", "metric": "order_count", "filters": [{"kind": "time_range", "dimension": "purchase_date", "start": "2017-01-01", "end": "2018-01-01"}], "op": ">=", "value": 50}], "ntile": 4, "name": "sales_grade"}], "filters": [{"kind": "time_range", "dimension": "purchase_date", "start": "2017-01-01", "end": "2018-01-01"}], "order_by": [{"by": "sales_grade"}]}}
```

### Q90 한 주문에 함께 담긴 카테고리 짝 상위 10개가 짝이 있는 주문에서 차지하는 비중은?

```json
{"id": "Q90", "needs": [], "ir": {"metrics": [{"id": "order_count", "name": "order_share", "calc": [{"type": "share"}]}], "dimensions": [{"pair": "product_category", "name": "category"}], "filters": [{"kind": "time_range", "dimension": "purchase_date", "start": "2017-01-01", "end": "2018-09-01"}], "order_by": [{"by": "order_share", "direction": "desc"}], "limit": {"n": 10}}}
```

### Q91 고객 주를 주문당 매출로 다섯 등급으로 나눈 등급별 고객 수는?

```json
{"id": "Q91", "needs": [], "ir": {"metrics": [{"id": "customer_count"}], "dimensions": [{"name": "grade", "metric": "product_amount", "divide": {"metric": "order_count"}, "per": "customer_state", "ntile": 5}], "order_by": [{"by": "grade"}]}}
```

### Q92 인계부터 수령까지 걸린 평균 시간이 짧은 순으로 판매자를 네 등급으로 나눈 등급별 평균 리뷰 점수는?

```json
{"id": "Q92", "needs": [], "ir": {"metrics": [{"id": "average_review_score"}], "dimensions": [{"name": "grade", "metric": {"aggregate": "avg", "per": "order", "of": {"elapsed": {"start": "carrier_date", "end": "delivered_date", "unit": "hour"}}}, "per": "seller", "ntile": 4, "smallest_first": true}], "order_by": [{"by": "grade"}]}}
```
