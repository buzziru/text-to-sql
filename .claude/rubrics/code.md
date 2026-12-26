# 코드 루브릭

> 항목 번호는 한 번 쓰면 바꾸지 않는다. 대기 목록이 `.claude/rubrics/code.md#R<번호>`로 같은 항목을 센다. `new`는 번호로 쓰지 않는다(solo-harness `docs/formats.md` 6-2절).

항목은 같은 지적이 두 작업에서 나올 때 더한다.

## 심각도

- `must`: 산출물이 질문이나 규칙과 다른 결과를 내거나, 실행이 멈추거나, 맞는 입력을 거절한다. 그렇게 되는 입력을 하나 댄다. 오류 없이 틀린 숫자가 나오는 것도 든다. 문서와 규칙은 그대로 따르면 틀린 동작을 하게 되는 것이 `must`다.
- `should`: 나머지. 빠진 테스트, 문장, 규약, 중복이 든다.

## R1. 계획의 완료 조건과 결정을 지킨다

산출물이 `docs/plan.md`에서 해당 단계의 완료 조건을 충족하고, 같은 문서의 결정(구조, 데이터 계층, 평가 방식)과 어긋나지 않으면 통과다. 완료 조건을 충족했는지 산출물만으로 알 수 없거나, 결정과 다른 방식을 근거 없이 썼으면 지적이다.

근거: `docs/plan.md`

## R2. 검사와 테스트가 막으려는 문제를 실제로 잡는다

테스트나 검사가 이름과 설명대로의 위반을 지금 코드로 모두 잡으면 통과다. 놓치는 위반이 있으면 지적이다. 검사나 분기를 실행하는 사례가 하나도 없어도 지적이다. 이미 사례가 있는 검사에 사례를 더 요구하는 것은 지적하지 않는다.

근거: feat/ontology-review와 feat/sql-build의 평가 지적

## R3. 설명이 `ontology/CLAUDE.md`의 설명 규칙을 지킨다

바뀐 파일 전체에서 `ontology/CLAUDE.md`의 설명 규칙을 어긴 곳이 있으면 지적이다. 같은 지적은 한 라운드에 모아 낸다.

근거: feat/amount-metric-names 평가 1, 2라운드와 PR 전 검토 1라운드의 지적, feat/gold-columns-seller-mart에서 설명을 지나치게 지운 일, feat/gold-columns-seller-mart와 feat/eval-set 평가에서 `overpaid_order` 설명에 허용 오차가 없다는 지적이 세 번 나온 일

## R4. 바뀐 파일이 그 폴더 `CLAUDE.md`의 규약을 지킨다

바뀐 파일이 있는 폴더의 `CLAUDE.md` 규약 가운데 R3이 다루는 설명 규칙 밖의 것을 어긴 곳이 있으면 지적이다.

근거: feat/amount-metric-names, feat/gold-columns-seller-mart, feat/eval-set 평가에서 `new`로 낸 지적(`result_notes` 누락, 별칭 충돌, 규칙 적용 범위 불일치, 평가셋 정답 규약 위반)

## R5. IR 검사가 거절할 것만 거절한다

뜻이 분명한 IR을 거절하면서 대신 적을 길이 없거나, 질문과 다른 답이 되는 IR을 거절이나 안내 없이 통과시키면 지적이다. 지적에는 그 IR과 질문을 함께 적는다.

근거: feat/ir-stage와 feat/ontology-criteria 평가에서 `new`로 낸 지적
