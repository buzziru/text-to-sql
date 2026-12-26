# SQL 규약

`src/text_to_sql/build.py`의 `build(con)`이 `silver/`, `gold/`, `checks/`를 차례로, 폴더 안에서는 파일 이름순으로 실행한다. 전체가 트랜잭션 하나라서 SQL이나 검사가 실패하면 실행 전 상태로 돌아간다.

## 정제를 바꾸는 순서

1. 노트북에서는 `SELECT`로 조사만 한다. silver와 gold를 바꾸는 문장은 이 폴더의 파일에 적는다.
2. 해당 파일을 고친다. 도시명 교정은 `silver/06_city_corrections.sql`에, 카테고리 번역은 `silver/07_category_translation.sql`에 행을 더한다. 도시명은 `geolocation`, `customers`, `sellers` 모두 `silver.normalize_city`로 정규화한 뒤 교정표와 비교하므로, `original_city`와 `canonical_city`에는 정규화한 이름을 적는다. 교정표에는 두 가지를 넣는다. 데이터 안에서 같은 도시의 이름이 갈리는 것은 공식 지명으로 합친다. `geolocation`에서 좌표와 고객 기록이 모두 다른 도시를 가리키는 오기는 그 도시로 고친다. 지역 이름을 상위 도시로 바꾸지 않고, 판매자가 우편번호와 다른 도시를 적은 것은 교정하지 않는다.
3. 쓰기 연결로 다시 만든다. `conn_db()`는 읽기 전용으로 열어 다른 프로세스와 동시에 읽을 수 있지만 쓰지는 못한다. 쓰기 연결은 다른 프로세스가 DB를 열고 있으면 열리지 않으므로, 노트북의 연결을 닫고 연다.

   ```python
   from text_to_sql.build import build
   con.close()
   with conn_db(read_only=False) as writer:
       build(writer)
   con = conn_db()
   enable_sql(con)
   ```

   터미널에서는 `uv run python -m text_to_sql.build`를 쓴다.

## 파일

- 파일은 여러 번 실행해도 결과가 같게 쓴다. 테이블과 뷰는 `CREATE OR REPLACE`로 만들고, 만든 날짜는 `CURRENT_DATE` 대신 값으로 적는다.
- silver는 자기 자신이 아니라 bronze와 앞 번호의 silver에서 만든다. gold는 silver와 앞 번호의 gold에서 만든다.
- 테이블 이름에는 스키마를 붙인다.
- 컴파일러는 `gold/`의 SQL을 읽어, 다른 테이블에서 그대로 옮긴 컬럼이면 원래 테이블을 조인하지 않고 gold의 것을 읽는다. 그래서 온톨로지가 gold를 원천으로 쓰는 값은 silver가 아니라 그 gold 테이블에서 옮긴다. 옮기는 컬럼은 식으로 감싸지 않고 컬럼 이름만 적는다. 식으로 감싼 컬럼은 계산한 값으로 보고 원래 테이블을 조인한다.
- silver 테이블에는 기본 키를 건다. 예외는 `checks/primary_key.sql`에 있다. `CREATE OR REPLACE TABLE`은 있던 기본 키를 이어받지 않으므로 같은 파일에서 건다.
- `checks/`의 파일은 위반한 행을 고르는 `SELECT` 하나다. 한 행이라도 나오면 `build`가 실패한다.
- 파일을 지우거나 테이블 이름을 바꿔도 DB에 있던 옛 테이블은 남는다. 직접 `DROP`한다.

## gold에 더하는 기준

온톨로지에 필요한 값은 먼저 이미 있는 테이블을 원천으로 한 지표, 관계, IR의 계산으로 적는다. gold에 컬럼이나 테이블을 더하는 것은 다음 가운데 하나일 때다.

1. 행의 순서, 순위, 연속, 좌표 계산이나 여러 테이블의 값 비교로 정해져 IR로 적을 수 없다.
2. 여러 질문이 같은 기준으로 써야 하는 개념이고, 기준을 정하는 데 여러 단계가 든다(RFM, 재구매).
3. 질의할 때마다 계산하면 느리다는 것을 재서 확인했다.
4. 팩트의 한 행에 그대로 있는 키, 금액, 상태, 시각, 차원의 한 행에 하나로 정해지는 속성이고, 여러 분석에서 거듭 조인한다.

개체에 딸린 행의 개수, 합, 평균, 있는지 여부와, 있는 지표끼리의 차이나 비율, 시각을 달이나 요일로 바꾼 값은 더하지 않는다. 평가 문항이나 질문 하나를 풀려고 더하지 않는다. IR로 적지 못하면 IR을 넓힐지 먼저 정한다.

`gold.fact_orders`의 `product_amount`, `freight_amount`, `order_total_amount`는 주문별 합이지만 예외로 둔다. 직접 쓰는 분석 SQL, 평가셋의 정답 SQL, 테스트가 주문 단위 금액으로 쓴다. 온톨로지의 금액 지표는 이 컬럼을 원천으로 쓰지 않는다.

## 컬럼 이름

bronze는 원본 이름을 그대로 둔다. silver는 시각과 날짜 컬럼의 이름을 아래 꼴로 바꾸고 원본의 오타를 고친다. 그 밖의 원본 컬럼은 이름을 그대로 두고, silver에서 새로 만드는 컬럼에는 이 규칙을 적용하지 않는다. gold에서 새로 만드는 컬럼도 아래 꼴로 짓고, silver에서 가져온 시각과 날짜 컬럼은 이름을 바꾸지 않는다.

| 값 | 꼴 | 예 |
| --- | --- | --- |
| 시각(TIMESTAMP) | `<사건>_at` | `first_purchase_at` |
| 날짜(DATE) | `<사건>_date` | `estimated_delivery_date` |
| 개수 | `<세는 대상>_count` | `purchase_date_count` |
| 그 테이블 한 행의 금액 | `<무엇>_amount` | `product_amount`, `order_total_amount` |
| 여부(BOOLEAN) | 상태를 나타내는 구 | `shipped_within_state`, `first_purchase_late` |
