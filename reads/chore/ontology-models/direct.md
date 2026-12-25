| 파일 경로 | 정하려는 것 | 요약으로 부족한 이유 |
| --- | --- | --- |
| src/text_to_sql/ontology.py | 로더가 넘길 모델의 필드, 메서드, 검사 함수의 모양 | 거의 모든 함수가 dict 접근을 모델 접근으로 바꾸는 대상이라 원문을 고쳐야 한다 |
| src/text_to_sql/joins.py | 관계 그래프 클래스와 plan_joins가 받는 지표의 모양 | 거의 모든 함수가 dict 접근을 모델 접근으로 바꾸는 대상이라 원문을 고쳐야 한다 |
| src/text_to_sql/validate.py | 차원과 지표를 읽는 검사의 새 접근 방식 | 온톨로지를 읽는 줄이 여러 함수에 흩어져 있다 |
| tests/test_ontology.py | dict 접근 55곳을 모델 접근으로 바꾸는 방식 | pyright가 가리킨 줄과 그 헬퍼를 직접 고쳐야 한다 |
| tests/test_joins_db.py | dict 접근 31곳을 모델 접근으로 바꾸는 방식 | 위와 같다 |
| tests/test_ontology_models.py | 온톨로지를 일부러 깨뜨리는 방식 | dict를 고쳐 넣는 헬퍼를 새로 설계해야 한다 |
| src/text_to_sql/ir.py | 지표 사용처를 한 꼴로 내는 메서드와 값 타입을 어디에 둘지(PR 3) | 클래스마다 칸과 검증이 달라 요약으로는 메서드 모양을 정하지 못한다 |
| src/text_to_sql/ir_forms.py | operands와 all_filters를 IR로 옮길 때 남길 것(PR 3) | 옮길 코드다 |
| tests/test_validate.py | 검사를 validate로 모을 때 고칠 테스트(PR 3) | 고칠 코드다 |
