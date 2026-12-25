# 도시명 정제 현황 (노트북: `notebooks/schema/04_City_Normalization.ipynb`, 셀 번호는 0부터)

## 1. 테이블별 정제 규칙

### silver.geolocation
- `normalized_city`: TRIM, 악센트 제거, 작은따옴표(`'`, `’`) 삭제, 하이픈과 연속 공백을 공백 하나로 합침, 소문자화. `sql/silver/10_geolocation.sql:9-21`
- `canonical_city`: 주 + 우편번호 앞자리 + `normalized_city`가 `verified` 교정 행과 맞으면 교정명, 아니면 `normalized_city`. `sql/silver/10_geolocation.sql:26-32`
- 원본은 `geolocation_city`에 남는다. `sql/silver/10_geolocation.sql:7`

### silver.customers
- 정규화 없음. 원본 `customer_city`를 주 + 우편번호 + 도시명이 그대로 맞는 `verified` 교정 행이 있을 때만 바꾼다. `sql/silver/09_customers.sql:7-13`
- 그래서 하이픈이나 작은따옴표가 든 이름은 교정되지 않는다(명시된 제약). `sql/CLAUDE.md:8`
- 실제 바뀐 것은 `florinia` 1건이라고 기록. `docs/data/data_quality.md:383`

### silver.sellers
- 도시명 정제 없음. `SELECT * FROM bronze.sellers`에 기본 키만 건다. `sql/silver/06_sellers.sql:1-5`

### 교정표 (3행, 모두 SP, verified)
- `07097` adamantina→guarulhos, `19870` florinia→florinea, `18271` sao paulo→tatui. `sql/silver/08_city_corrections.sql:11-14`
- 근거 설명: `docs/data/data_quality.md:361-364`, 처리 방침: `docs/data/data_quality.md:371-380`. 노트북 셀 47, 50, 54, 67

## 2. 발견했지만 처리하지 않고 남긴 것

- 지구(지역명)와 상위 도시 혼재: `itabatan`과 `mucuri`. 노트북 셀 54 (쿼리는 셀 53)
- `'` 표기와 띄어쓰기 정규화 규칙 개선 필요: 셀 54. 작은따옴표 삭제는 이후 SQL에 반영됐다(`sql/silver/10_geolocation.sql:11-16`). 띄어쓰기 차이(`santa barbara doeste` / `santa barbara d oeste`)는 남음. `docs/data/data_quality.md:365`
- `* cidade`, `4o. centenario | 4º centenario` 표기 조사 필요: 셀 41 (쿼리 셀 37, 40). 현재 정규화 식과 교정표에는 이를 다루는 규칙이 없다.
- 깨진 문자 `florian&oacute;polis`: `docs/data/data_quality.md:365`. 노트북 마크다운 셀에는 없다.
- "정규화 뒤에 남은 나머지 차이는 교정하지 않았다": `docs/data/data_quality.md:382`
  - 교정 뒤에도 도시명이 둘 이상인 우편번호 518개: `docs/data/data_quality.md:332-336`
  - 주가 둘 이상인 우편번호 8개(모두 한쪽 주는 1행). 교정 규칙 없음: `docs/data/data_quality.md:338`
- 도시-주 조합이 1건뿐인 데이터가 많아 통일 가능성 언급: 셀 26
- 같은 도시명이 여러 주에 있는 것이 동명 도시인지 문제 데이터인지 "아직 모름": 셀 28. 이후 온톨로지는 "이름이 같은 도시가 여러 주에 있다"라고만 적는다. `ontology/dimensions/customer_city.yaml:8-9`
- `customers`에도 잘못된 도시명이 있다: 셀 72. `florinia`는 교정함(셀 76, `sql/silver/09_customers.sql:7-13`).
- `sellers` 도시명: 노트북 04에서 조사한 셀을 찾지 못했다(`sellers`는 테이블 목록과 FK 검사 셀 3, 6에만 나옴). `docs/data/data_quality.md` 9절 대상에도 없다. `docs/data/data_quality.md:319-320`

## 3. 도시·주·우편번호 정합 검사

### 자동 검사 (build / pytest)
- `unapplied_city_correction`: `verified` 교정 행의 (주, 우편번호, 정규화 도시명)이 `silver.geolocation`에 없으면 실패. 교정표의 키가 실제 데이터에 걸리는지만 본다. `customers` 적용 여부는 보지 않는다. `sql/checks/unapplied_city_correction.sql:1-7`
  - 테스트: `tests/test_build.py:95-100`, `tests/test_build.py:127-135`
- 교정표 기본 키 (주, 우편번호, 원본 도시명)로 중복 교정 차단: `sql/silver/08_city_corrections.sql:8`, 테스트 `tests/test_build.py:138-142`
- 도시·주·우편번호가 서로 맞는지 직접 보는 검사는 `sql/checks/`, `tests/`에서 찾지 못했다. `foreign_key.sql`에는 지리 컬럼이 없고, `primary_key.sql`은 `geolocation`을 제외한다.

### 수동 조사 (일회성 쿼리, 자동 실행 안 됨)
- 우편번호당 도시명·주 개수 집계: `docs/data/data_quality.md:340-357`
- 같은 도시명의 주 여러 개: 셀 27, 29
- `customers`와 `geolocation`의 도시·주를 우편번호로 조인해 비교: 셀 30, 31, 34
- 우편번호당 도시·주 여러 개: 셀 33, 44, 53
- 좌표까지 대조한 개별 확인: 셀 46, 48-49(07097/17800), 64-66(18271)

## 확실하지 않은 것
- DB를 조회하거나 빌드·테스트를 돌리지 않았다. 건수는 `data_quality.md`의 기록값이다.
- 노트북 출력의 도시명 전체를 훑지 않았으므로, 마크다운에 적히지 않은 다른 지역명 혼재 사례가 있는지는 모른다.
