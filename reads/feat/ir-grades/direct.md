| 파일 경로 | 정하려는 것 | 요약으로 부족한 이유 |
| --- | --- | --- |
| src/text_to_sql/ir.py | 나눌 지표의 이름을 푸는 규칙과 등급의 새 표기 | 검증 순서와 칸의 조합을 고쳐야 함 |
| src/text_to_sql/compiler.py | 차원값을 등급으로 나누는 SQL의 자리 | 집계와 등급의 CTE 순서를 정해야 함 |
| src/text_to_sql/aggregate.py, src/text_to_sql/joins.py, src/text_to_sql/conditions.py | 등급의 값과 이름을 만드는 식, 차원값으로 잇는 조건 | 고칠 식을 그 자리에서 정해야 함 |
