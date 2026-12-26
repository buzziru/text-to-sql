| 파일 경로 | 정하려는 것 | 요약으로 부족한 이유 |
| --- | --- | --- |
| src/text_to_sql/aggregate.py | 비율 구간, 고른 개체 안의 등급, 짝의 비중과 조건을 만드는 SQL의 자리 | 집계 단계마다 넘기는 표시와 조인을 고쳐야 함 |
| src/text_to_sql/compiler.py | 순위를 having 뒤에 매기는 자리와 짝의 분모 | CTE를 잇는 순서에 따라 결과가 달라짐 |
| src/text_to_sql/ir.py | 새 칸과 검사, 기존 검사와의 충돌 | LLM이 읽는 설명까지 함께 고침 |
| src/text_to_sql/validate.py | 짝과 개체 조건을 거절하는 규칙 | 풀 규칙만 골라 고쳐야 함 |
| src/text_to_sql/compare.py | 펼친 결과를 어떻게 맞출지 | 열을 맞추는 순서가 채점을 바꿈 |
| `src/text_to_sql/compiler.py` | 조건에 걸려 빠진 칸을 0과 가리고 열을 고르는 순서를 바꾸는 방법 | 고칠 줄과 그 앞뒤 순서가 필요함 |
