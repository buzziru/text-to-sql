---
name: question-check
description: 실제 업무 질문이 지금 온톨로지와 IR로 적히는지 점검하고, 막힌 까닭을 나눠 무엇을 넓힐지 정하는 방법. 온톨로지나 IR을 넓히기 전에, 또는 "질문 점검", "이 질문들이 되는지 봐줘" 같은 요청에 쓴다.
---

# 질문 점검

파일은 `_workspace/question-check/<주제>/`에 둔다. 맡기는 일은 `.claude/rules/delegation.md`를 따른다.

## 1. 질문 만들기

- `question-writer`를 담당자 역할(물류, 판매자 관리, 마케팅 등)마다 하나씩 부른다. 이 에이전트는 읽기 도구가 없으므로 데이터 요약, 역할, 질문 수, id 접두어를 지시문에 모두 넣는다.
- 데이터 요약은 메인이 silver의 표와 컬럼, 기간, 데이터에 없는 것으로 쓴다. 온톨로지의 지표·차원 이름과 IR의 말은 넣지 않는다. 넣으면 질문이 지금 체계로 적히는 쪽으로 기운다.
- 사용자가 직접 쓴 질문도 넣는다.
- 받은 질문을 `questions.jsonl`에 모은다. 점검에 쓴 질문은 테스트용 평가셋에 넣지 않는다.

## 2. IR로 적기

메인이 질문마다 IR을 적어 `judgements.jsonl`에 한 줄씩 남긴다. 읽고 판단한 것은 결과로 치지 않는다.

| 판정 `status` | 뜻 | 함께 적을 것 |
| --- | --- | --- |
| `ok` | 지금 체계로 적힘 | `ir` |
| `ontology` | 항목만 더하면 적힘 | 없는 항목의 id를 지어 넣은 `ir` |
| `ir` | IR의 모양으로 적지 못함 | `tried`(적어 본 `ir`과 안 되는 까닭 `why`의 목록), `shape`(막힌 모양의 이름) |

- `ir`로 판정하려면 다르게 적는 방법을 먼저 찾는다. 지표별 `filters`와 `split_by`, `calc` 잇기, `EntityDimension`, `MetricFilter`, `elapsed`를 차례로 대 본다.
- 형식은 맞지만 늘 0이거나 같은 값만 나오는 IR은 `ok`가 아니다.
- 다 적으면 `uv run --no-sync python .claude/harness/check_irs.py <questions.jsonl> <judgements.jsonl>`을 돌려 나온 것이 없을 때까지 고친다.

## 3. 판정 확인

`question-reviewer`에 질문 파일과 판정 파일의 경로를 준다. 틀렸다는 판정은 메인이 IR을 직접 적어 검사해 본 뒤 반영한다.

## 4. 확장 정하기

- `ontology`는 `ontology/CLAUDE.md`의 차원과 지표 기준에 대 보고, 기준에 들지 않으면 IR로 적는 방법을 찾는다.
- `ir`은 `shape`별로 묶어 질문 수와 함께 사용자에게 보인다. 넓힐지는 사용자가 정한다.
- 넓히지 않기로 한 모양은 까닭과 지금 되는 방법을 `docs/ideas.md`에 적는다.

## 5. 재점검

넓힌 뒤에는 새 질문으로 1단계부터 다시 한다. 앞에서 없던 `shape`가 거의 나오지 않으면 멈추고, 멈출지는 사용자에게 확인한다.
