| 파일 | 정하려는 것 | 이유 |
| --- | --- | --- |
| src/text_to_sql/ir.py | 지표 사용처를 한 꼴로 내는 메서드와 값 타입을 둘 자리 | 클래스마다 칸과 검증이 달라 요약으로는 메서드 모양을 정하지 못한다 |
| src/text_to_sql/ir_forms.py | operands와 all_filters를 IR로 옮길 때 남길 것 | 옮길 코드다 |
| src/text_to_sql/validate.py | 검사를 validate 하나로 모으는 순서 | 고칠 코드다 |
| src/text_to_sql/joins.py | 조건 하나가 fan-out 관계 둘에 걸릴 때 거절하는 자리 | 재귀 안에서 생겨 흐름을 봐야 한다 |
| src/text_to_sql/ontology.py | 차원을 종류별 클래스로 나누는 모양 | 고칠 코드다 |
| tests/test_validate.py | 검사를 validate로 모을 때 고칠 테스트 | 고칠 코드다 |
| tests/test_ir.py | 거절 사례를 더할 자리 | 고칠 코드다 |
