# 직접 읽은 파일

| 파일 경로 | 정하려는 것 | 요약으로 부족한 이유 |
| --- | --- | --- |
| _workspace/findings/code_review/2026-12-25-src.md | 지적 1, 2, 4, 6, 7, 8, 11, 12를 고치는 방법과 커밋 나누기 | 지적마다 적힌 줄과 고칠 방향을 그대로 따라 고쳐야 한다 |
| src/text_to_sql/compiler.py | 컴파일러가 만드는 집계 모양을 IR의 메서드 하나로 모으는 방법 | 고칠 파일이고, 모양을 만드는 자리마다 인자가 달라 원문을 봐야 한다 |
| src/text_to_sql/validate.py | 같은 모양을 검증에서 도는 방법과 새 거절의 자리 | 고칠 파일이다 |
| src/text_to_sql/ir.py | MetricUse와 metric_uses를 넓히는 방법 | 고칠 파일이다 |
| src/text_to_sql/ontology.py | group_with 검사와 옮길 상수, 메서드의 자리 | 고칠 파일이다 |
| _workspace/findings/code_review/2026-12-25-read-by.md | READ_BY 구조를 유지할지 바꿀지 | 리뷰 결과 문서라 판정 근거를 원문으로 확인해야 함 |
