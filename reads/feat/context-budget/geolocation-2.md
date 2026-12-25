# 도시명 정제 현황 (2026-12-22 조사)

노트북은 `notebooks/schema/04_City_Normalization.ipynb`이고 "셀 n"은 0부터 센 번호다.

## 1. 테이블별 정제 규칙

### silver.geolocation
- `normalized_city`: TRIM, 악센트 제거, 작은따옴표(`'`, `’`) 삭제, 하이픈·연속 공백을 공백 하나로, 소문자. 원본 `geolocation_city`는 남긴다. `sql/silver/10_geolocation.sql:7-21`
- `canonical_city`: (주, 우편번호, `normalized_city`)가 `verified` 교정 행과 맞으면 교정명, 아니면 `normalized_city`. `sql/silver/10_geolocation.sql:24-32`

### silver.customers
- 정규화하지 않는다. 원본 `customer_city`를 교정표의 `original_city`와 바로 비교해, 맞으면 교정명으로 `customer_city`를 덮는다. `sql/silver/09_customers.sql:7-13`
- 그래서 하이픈·작은따옴표가 든 이름은 교정되지 않는다. `sql/CLAUDE.md:8`
- 실제 바뀐 것은 `florinia` 1건. `docs/data/data_quality.md:383`

### silver.sellers
- 정제 없음. `bronze.sellers`를 그대로 복사한다. `sql/silver/06_sellers.sql:1-3`

### 교정표 (3행, 모두 SP, `verified`)
`sql/silver/08_city_corrections.sql:11-14`, 근거 `docs/data/data_quality.md:359-380`
- `07097` adamantina → guarulhos
- `19870` florinia → florinea
- `18271` sao paulo → tatui

## 2. 발견했으나 처리하지 않고 남긴 것

### 노트북 마크다운에 적힌 것
- 셀 54: `Itabatan`은 `Mucuri`와 관련된 지역명이라 지역명과 상위 행정구역명이 섞여 있다. 교정표에 없다. 기록에도 남은 차이로 적혀 있다(`docs/data/data_quality.md:365`).
- 셀 41: `* cidade`, `4o. centenario | 4º centenario`는 표기 문제라 조사가 필요하다. 교정표와 `data_quality.md` 9절에 처리 기록이 없다.
- 셀 28: 주가 다른 동명 도시인지 문제 데이터인지 "아직 모름". 온톨로지에는 "이름이 같은 도시가 여러 주에 있다"고만 있다(`ontology/dimensions/customer_city.yaml:8-9`).
- 셀 26: 1건뿐인 도시-주 조합이 많아 정규화로 통일할 수 있을지도 모른다(고객 쪽). `customers`에는 정규화를 적용하지 않았다.
- 셀 54: 작은따옴표·띄어쓰기 규칙 개선 필요. 지금 SQL은 작은따옴표를 지우고 공백을 합치지만(`sql/silver/10_geolocation.sql:11-20`), `santa barbara doeste` / `santa barbara d oeste` 같은 띄어쓰기 차이는 남았다(`docs/data/data_quality.md:365`).

### 출력에만 보이고 마크다운 언급은 찾지 못한 것
- 괄호에 다른 지명이 든 이름: `penedo (itatiaia)`(셀 30), `jacaré (cabreúva)`(셀 44), `itabatan (mucuri)`(셀 53, 정규화 뒤). 전체 건수는 세지 않았다.
- `...arraial do cabo`처럼 앞에 점이 붙은 이름(셀 40).

### 기록 문서에만 있는 것
- 깨진 문자 `florian&oacute;polis`. 노트북에서는 찾지 못했다. `docs/data/data_quality.md:365`
- 주가 둘 이상인 우편번호 8개(각각 한쪽 주는 1행). 처리 방침에 없다. `docs/data/data_quality.md:338`
- 교정 뒤에도 도시명이 둘 이상인 우편번호 518개. "나머지 차이는 교정하지 않았다". `docs/data/data_quality.md:336`, `:382`

## 3. 도시·주·우편번호 정합 검사

### 빌드·테스트의 자동 검사: 정합 자체를 보는 것은 없다
- `unapplied_city_correction`: `verified` 교정 행의 (주, 우편번호, 도시)가 `silver.geolocation`에 없으면 실패. 교정표가 걸리는지만 본다. `sql/checks/unapplied_city_correction.sql:1-7`
  - 이 검사의 위반 사례 테스트 `tests/test_build.py:95-100`, `:127-135`
- 교정표 PK (주, 우편번호, 원본 도시명): `sql/silver/08_city_corrections.sql:8`, 테스트 `tests/test_build.py:138-142`
- `silver.geolocation`은 기본 키 검사에서 뺀다. `sql/checks/primary_key.sql:5`
- `sellers`의 도시·주·우편번호를 보는 검사는 찾지 못했다.

### 일회성 조사 쿼리 (빌드에서 돌지 않음)
- 우편번호당 도시명·주 개수: `docs/data/data_quality.md:323-357`, 셀 33, 44(도시명), 53(정규화 뒤)
- 주-도시가 여러 우편번호에 걸리는 경우: 셀 42, 61
- 고객과 geolocation의 도시·주를 우편번호로 대조: 셀 30, 31, 34
- 개별 사례의 좌표·고객 데이터 대조: 셀 46-49, 64-66

## 범위 밖에서 본 것
- `docs/plan.md:107`에 `silver.customers` 도시명 정규화 여부가 미정으로 있고, `:104`는 `geolocation` 개념이 없다고 적는다.

## 확인하지 못한 것
- DB를 조회하지 않았다. 수치는 문서와 노트북 출력의 값이며 지금 DB와 대조하지 않았다.
- 노트북 출력은 표가 잘려 있어, 남은 문제 유형이 위 목록 말고 더 있을 수 있다.
