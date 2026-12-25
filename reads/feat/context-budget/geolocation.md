# 도시명 정제 현황

노트북 = `notebooks/schema/04_City_Normalization.ipynb`. [n]은 `cells` 배열의 0부터 센 색인이다.

## 1. silver 테이블별 도시명 규칙

- `silver.geolocation`: 원본 `geolocation_city`를 남기고 `normalized_city`를 만든다. TRIM, 악센트 제거, 아포스트로피(`'’`) 제거, 연속 하이픈·공백을 공백 하나로, 소문자. `sql/silver/10_geolocation.sql:9-21`
- 같은 테이블의 `canonical_city`: 주+우편번호 앞자리+`normalized_city`가 `verified` 교정 행과 맞으면 교정명, 아니면 `normalized_city`. `sql/silver/10_geolocation.sql:26-32`
- `silver.customers`: 정규화 없이 교정표만 적용해 `customer_city`를 덮는다. 원본 `customer_city`가 `original_city`와 정확히 같아야 맞는다. `sql/silver/09_customers.sql:7-13`
- `silver.sellers`: 정제 없음(`SELECT * FROM bronze.sellers`). `sql/silver/06_sellers.sql:1-3`
- 교정표 3행: 07097 `adamantina`→`guarulhos`, 19870 `florinia`→`florinea`, 18271 `sao paulo`→`tatui`(모두 SP). `sql/silver/08_city_corrections.sql:11-14`
- 적용 행 수(2, 16, 1)와 customers 1건 변경: `docs/data/data_quality.md:376-383`
- customers 도시명 정규화 여부는 미정. `docs/plan.md:107` "`silver.customers`의 도시명을 정규화할지 정한다."

## 2. 발견하고 남긴 것

### 마크다운에 적힌 것
- [41] `* cidade`, `4o. centenario | 4º centenario` "표기의 문제가 있어서 조사할 필요". 교정표에는 없다.
- [54] "Itabatan은 Mucuri와 관련된 지역명으로, 지역명과 상위 행정구역명 혼재". 같은 셀의 "아포스트로피·띄어쓰기 규칙 개선" 중 아포스트로피 제거는 SQL에 반영됐다(`10_geolocation.sql:13`).
- [26] 1건뿐인 도시-주 조합이 많아 이름 통일 가능성, [28] 다른 주의 동명 도시인지 문제 데이터인지 "아직 모름". 탐색 중의 메모다.

### data_quality에 적힌 것
- 정규화 뒤 남은 차이: `itabatan`/`mucuri`, `santa barbara doeste`/`santa barbara d oeste`, `florian&oacute;polis`. `docs/data/data_quality.md:365`
- "정규화 뒤에 남은 나머지 차이는 교정하지 않았다." `docs/data/data_quality.md:382`

### 노트북 출력에만 보이는 것(마크다운 설명 없음)
- [30] `penedo (itatiaia)`(RJ)
- [44] `jacaré (cabreúva)`와 `cabreuva`, `jacare`가 한 우편번호에 섞임
- [53] `itabatan (mucuri)` 등. 정규화 뒤에도 도시명이 둘 이상인 우편번호 목록이다.
- [31] 고객 도시와 geolocation 도시가 다른 행 예: `itacurussa`/`mangaratiba`

## 3. 도시·주·우편번호 정합 검사

세 값이 서로 맞는지 대조하는 자동 검사는 `sql/checks/`와 `tests/`의 검색에서 찾지 못했다. 관련된 것은 아래뿐이다.

- `sql/checks/unapplied_city_correction.sql:1-7`: `verified` 교정 행의 (주, 우편번호, 도시)가 `silver.geolocation`에 없으면 나온다. customers 쪽은 보지 않는다.
- `tests/test_build.py:95-100`: 교정명을 `são paulo`로 바꿔 넣으면 위 검사가 실패하는지 본다.
- `tests/test_build.py:138-142`: 교정표 PK(주, 우편번호, 도시) 중복이면 빌드가 실패하는지 본다. PK는 `08_city_corrections.sql:8`.
- `sql/checks/primary_key.sql:5`: `geolocation`은 PK 검사에서 뺀다.
- `sql/checks/foreign_key.sql`: customers·sellers 우편번호를 geolocation과 대조하는 항목이 없다.

한 번 돌린 분석(자동 검사 아님):
- `docs/data/data_quality.md:317-357`: 우편번호당 도시명·주 개수를 센 쿼리와 결과. `:338`에 주가 둘 이상인 우편번호 8개. `:336`에 교정 뒤에도 도시명이 둘 이상인 우편번호 518개.
- 노트북 [30], [31], [34]: 우편번호로 customers와 geolocation의 도시·주를 나란히 비교
- 노트북 [42], [44], [53], [61]: geolocation 안에서 도시-주와 우편번호의 대응을 봄
- 노트북 [48], [49]: 07097·17800의 좌표와 고객 도시 대조(교정 근거는 [50])

## 찾지 못한 것, 불확실한 것

- 고객 도시와 어긋나는 166건(`brasilia`/`taguatinga` 등), 판매자 도시 96건(`sp`, `sao paulo - sp` 등), 판매자 주 35건: `_workspace/handoff.md:35`에만 있다. 볼 범위의 노트북 04와 data_quality에서는 근거를 찾지 못했다. 세는 기준을 알 수 없고 DB로 재현하지 않았다.
- 같은 줄에 "도시명에 지역 이름이 든 경우는 발견하고도 처리하지 못했다"고 적혀 있다. 승인된 방향(`gold.dim_locations`)은 `_workspace/handoff.md:36`.
- 노트북 출력은 잘린 표라서 지역 이름이 든 도시명의 전체 목록은 아니다.
