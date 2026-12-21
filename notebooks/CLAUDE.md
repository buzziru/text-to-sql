# 노트북

노트북은 사용자가 쓴 분석 기록이다. 고치는 범위는 `.claude/rules/workflow.md`를 따른다.

- `customer_analysis/04_Repeat_Purchase.ipynb` 셀 3(주문 2건 이상을 재구매로 세는 첫 탐색)은 고치지 않는다. 데이터를 보고 재구매를 다시 정의하는 흐름을 보이려고 사용자가 남겼다.
- 노트북을 처음부터 실행해 결과까지 저장할 때는 `uv run --with nbconvert jupyter nbconvert --to notebook --execute --inplace <경로>`를 쓴다. 편집기에 그 노트북이 열려 있으면 사용자가 탭을 다시 열어야 결과가 보인다.
- 노트북 커널이 DB를 열고 있으면 다른 프로세스에서 읽기 전용으로도 열리지 않는다. 사용자에게 `con.close()`나 커널 종료를 부탁한다.
