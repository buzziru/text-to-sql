| 파일 | 정하려는 것 | 요약으로 부족한 이유 |
| --- | --- | --- |
| src/text_to_sql/periods.py, compiler.py, grouped.py | 빈 기간을 채우는 자리와 범위 | 기존 기간 생성 식을 그대로 다시 쓰므로 식의 세부가 필요하다 |
| src/text_to_sql/ir.py | 조건을 문장으로 옮길 모든 자리 | 필드마다 문구가 달라 모델의 필드가 모두 필요하다 |
