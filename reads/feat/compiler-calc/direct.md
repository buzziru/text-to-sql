| 파일 경로 | 정하려는 것 | 요약으로 부족한 이유 |
| --- | --- | --- |
| src/text_to_sql/compiler.py | 빈 값 처리를 다시 쓸 구조와, calc·split_by·totals를 넣을 자리 | 고칠 코드라 식이 만들어지는 순서와 별칭까지 봐야 한다. 첫 읽기는 Read가 막힌 뒤 이 행을 적기 전에 `python -c`로 했다 |
| tests/test_compiler_db.py | 조합 표에 넣을 사례와 지울 사례 | 넓힐 테스트의 기대 SQL을 그대로 봐야 한다. 첫 읽기는 위와 같다 |
| src/text_to_sql/validate.py | 조건의 값으로 받는 꼴 | 컴파일러에 닿는 값의 범위가 조건문 하나하나로 정해진다. 첫 읽기는 위와 같다 |
