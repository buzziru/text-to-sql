| 파일 | 정하려는 것 | 요약으로 부족한 이유 |
| --- | --- | --- |
| src/text_to_sql/compiler.py | 다음 PR(feat/order-and-time)에서 동점 순서, 요일 이름, 덜 찬 주 안내를 넣을 자리 | 정렬 키와 결과 열을 만드는 순서에 따라 고칠 자리가 갈린다 |
| src/text_to_sql/aggregate.py | 다음 PR에서 요일 이름과 최근 N주를 SQL로 옮길 자리 | 차원값의 꼴과 조건의 값이 같은 식을 쓰는지에 따라 갈린다 |
| src/text_to_sql/ir.py | 시간 단위와 기간마다 집계의 허용 범위 | 새 단위를 더하면 열리는 조합이 검증 조건의 세부에 달렸다 |
| tests/test_compiler_results_db.py | 새 사례를 넣을 자리와 꼴 | 사례의 필드와 앞에 붙는 CTE를 그대로 써야 한다 |
