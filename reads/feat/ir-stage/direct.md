| 파일 경로 | 정하려는 것 | 요약으로 부족한 이유 |
| --- | --- | --- |
| src/text_to_sql/ir.py | 새 칸을 둘 모델과 검증 규칙 | 기존 validator의 조건과 문구를 그대로 넓혀야 한다 |
| src/text_to_sql/validate.py | 새 칸의 온톨로지 대조 | 지표·차원 참조를 모으는 순회를 고쳐야 한다 |
| src/text_to_sql/joins.py | 값마다 나눌 차원과 조건이 다를 때의 조인 계획 | 계획 함수의 입력 단위를 바꿀지 정해야 한다 |
| src/text_to_sql/ir_forms.py | 새 IR 형태의 이름 | 형태 목록이 평가셋 검사와 이어진다 |
| tests/test_ir.py | missing_ids와 예시 IR 검사 | 새 참조 자리를 빠뜨리면 검사가 조용히 통과한다 |
