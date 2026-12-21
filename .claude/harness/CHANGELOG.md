# 하네스 변경 이력

> 하네스 변경만 적는다. 칸 형식: solo-harness `docs/formats.md` 4절. 칸 안에 `|`를 쓰지 않는다.

| 날짜 | 종류 | 유형 | 대상 | 변경 | 사유 | 장치 | 근거 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2026-12-14 | 쌓임 | workflow | .claude/harness/ | 첫 구축 | 하네스 구축 | 장치 없음: 첫 구축 | build |
| 2026-12-14 | 쌓임 | domain-fact | `CLAUDE.md`, `ontology/CLAUDE.md`, `docs/glossary.md`, `docs/plan.md` | 온톨로지 형식 규약을 폴더 CLAUDE.md로, Customer 집계 기준을 용어집으로, data_dictionary 처리 결정을 계획 3단계로 옮김 | 온톨로지 파일을 다룰 때만 필요한 규약이고 같은 사실을 두 곳에 두지 않기 위해. 3단계에서 Pydantic 모델이 형식의 정본이 되면 폴더 CLAUDE.md를 모델을 가리키게 줄인다 | 장치 없음: 문서 위치 이동 | 요청: 2026-12-14 |
| 2026-12-14 | 보완 | domain-fact | `ontology/CLAUDE.md` | 지표, 차원, 규칙 조건을 적는 규약을 더함 | 지표와 차원 파일을 처음 쓰면서 형식을 정해야 했음 | tests/test_ontology.py | 요청: 2026-12-14 |
| 2026-12-14 | 쌓임 | mechanical | `.claude/harness/config.json`, `CLAUDE.md`, `.claude/rules/workflow.md` | 온톨로지의 컬럼, 참조, 지표 실행 확인을 pytest로 만들어 check에 등록 | 코드로 확인할 수 있는 것을 평가 에이전트가 보지 않게 하기 위해. 3단계에서 검증기를 만들면 합친다 | tests/test_ontology.py | 요청: 2026-12-14 |
| 2026-12-14 | 보완 | boundary | `.claude/rules/docs.md`, `docs/plan.md` | 다음 할 일을 계획 문서에서 빼고 핸드오프 문서로 옮김 | 계획 문서를 작업마다 고치지 않기 위해 | 장치 없음: 문서 위치 규칙 | 요청: 2026-12-14 |
| 2026-12-14 | 보완 | workflow | `.claude/skills/run-evaluation/SKILL.md` | 평가와 검토를 병렬로 부르고 diff와 검사 항목을 나눠 맡기게 함. 폴더 `CLAUDE.md`를 볼 쪽과 검토 상한 뒤의 산출물 수정 처리를 정함 | 차례로 돌리며 같은 파일을 되풀이해 읽어 시간이 들었고, 코드로 확인되는 것까지 에이전트가 봤음 | 장치 없음: 운영 절차 | 요청: 2026-12-14 |
| 2026-12-14 | 쌓임 | workflow | `.claude/rules/workflow.md`, `.claude/rules/approvals.md`, `.claude/skills/run-evaluation/SKILL.md` | 작업 범위를 먼저 합의하고, 평가와 검토를 부르기 전에 범위가 닫혔는지 확인하게 함 | 지시 한두 개를 커밋하고 바로 PR을 열려 해 한 주제가 닫히지 않았음 | 장치 없음: 문서 규칙 | 요청: 2026-12-14 |
| 2026-12-14 | 보완 | domain-fact | `CLAUDE.md` | silver를 만드는 노트북 목록에 금액 컬럼 변환과 품질 뷰를 정의한 노트북을 더함 | 목록대로만 다시 만들면 지금 silver와 달라짐 | 장치 없음: 문서 규칙 | 요청: 2026-12-14 |
| 2026-12-14 | 보완 | boundary | `.claude/rules/docs.md`, `docs/plan.md` | 데이터 사전을 참고 층으로 옮기고 온톨로지와 겹쳐 적는 것을 예외로 둠 | 사용자가 쿼리할 때 기본 테이블까지 한 문서에서 훑기 위해 | 장치 없음: 문서 규칙 | 요청: 2026-12-14 |
| 2026-12-14 | 보완 | domain-fact | `CLAUDE.md`, `sql/CLAUDE.md`, `.claude/rules/workflow.md` | silver와 gold의 정의를 노트북에서 `sql/`로 옮기고 정제를 바꾸는 순서를 정함. silver의 SQL도 사용자가 쓴 파일로 봄 | 정제할 때마다 노트북을 찾아가 gold까지 손으로 다시 만들어야 했음 | tests/test_build.py, sql/checks/ | 요청: 2026-12-14 |
| 2026-12-15 | 보완 | workflow | `.claude/rules/workflow.md` | 계획 문서나 규칙만 고친 변경과 앞 PR에서 남은 should를 다음 작업 PR에 함께 넣게 함 | 계획 문서 두 줄만으로 PR을 열려 해 사용자가 확인할 횟수가 늘 뻔했음 | 장치 없음: 문서 규칙 | 요청: 2026-12-15 |
| 2026-12-15 | 보완 | workflow | `.claude/skills/run-evaluation/SKILL.md` | 라운드가 끝난 뒤 남은 should를 핸드오프에도 적고 다음 작업 PR에서 반영하게 함 | PR 본문에만 적으면 병합한 뒤 반영할 자리가 없었음 | 장치 없음: 운영 절차 | 요청: 2026-12-15 |
| 2026-12-15 | 쌓임 | quality | `.claude/rubrics/code.md` | 검사와 테스트가 막으려는 문제를 실제로 잡는지 보는 R2를 더함 | 두 작업에서 위반이 있어도 통과하는 테스트와 검사가 지적됨 | 장치 없음: 평가 항목 | 요청: 2026-12-15 |
| 2026-12-15 | 보완 | boundary | `.claude/rules/docs.md` | IR 질문 형태 문서를 설계 층으로 더함 | 예시 IR을 테스트가 스키마로 검사해, 지금 정본과 달라도 두는 기록 층에 넣을 수 없었음 | tests/test_ir.py | 요청: 2026-12-15 |
| 2026-12-20 | 보완 | boundary | `.claude/rules/docs.md` | IR 질문 문서에서 스키마와 함께 고칠 절(4절)과 점검 결과로 둘 절(1\~3절)을 나눠 적고, 설계 선택을 모두 정해 그 절을 뺌 | 같은 규칙이 문서와 규칙 파일 두 곳에 있었고 범위가 서로 달랐음 | tests/test_ir.py | 요청: 2026-12-20 |
| 2026-12-20 | 보완 | domain-fact | `ontology/CLAUDE.md` | 주문 단위 지표 가운데 중복 없이 세는 지표와 평균은 상품 카테고리로 나눌 수 있게 하고, `group_with` 차원은 컴파일러가 붙인다고 적음 | 카테고리별 주문 수와 리뷰 분석(01_Macro 노트북)을 규칙이 막았음 | 장치 없음: 문서 규칙 | 요청: 2026-12-20 |
| 2026-12-20 | 보완 | workflow | `.claude/rules/workflow.md`, `.claude/rules/approvals.md` | 병합된 작업의 브랜치와 worktree를 Claude가 묻지 않고 지우게 함 | 병합 뒤 로컬 브랜치가 남아 사용자가 정리를 지시했음 | 장치 없음: 문서 규칙 | 요청: 2026-12-20 |
| 2026-12-21 | 보완 | workflow | `.claude/rules/workflow.md`, `docs/plan.md` | 온톨로지 YAML을 사용자 파일에서 빼고, 정의는 대화로 정해 Claude가 쓰고 사용자가 확인하게 함 | 기본 분석이 끝나 온톨로지 작업을 사용자와 Claude가 함께 하기로 함 | 장치 없음: 문서 규칙 | 요청: 2026-12-21 |
| 2026-12-21 | 보완 | domain-fact | `ontology/CLAUDE.md` | 지표는 다른 언급이 없으면 배송 완료 주문만 센다고 적음 | 지표마다 `valid_order`를 붙였지만 기본값이라는 규칙이 없었음 | 장치 없음: 문서 규칙 | 요청: 2026-12-21 |
| 2026-12-21 | 보완 | boundary | `.claude/rules/docs.md` | Claude와 에이전트는 데이터 사전을 작업 근거로 읽지 않고 갱신만 한다고 적음 | 데이터 사전은 사용자가 쿼리를 쓸 때 보는 문서인데 PR 전 검토가 판정 근거로 썼음 | 장치 없음: 문서 규칙 | 요청: 2026-12-21 |
| 2026-12-21 | 보완 | quality | `ontology/CLAUDE.md`, `.claude/rubrics/code.md`, `tests/test_ontology.py` | 설명에 구조 필드와 원천 SQL이 정한 사실을 다시 적지 않는 규칙, 루브릭 R3, 날짜·규칙 조건 사본을 잡는 테스트를 더함 | #8 평가와 검토가 라운드마다 다른 파일에서 같은 사본 지적을 냈음 | tests/test_ontology.py | 요청: 2026-12-21 |
| 2026-12-21 | 보완 | quality | `ontology/CLAUDE.md`, `.claude/rubrics/code.md`, `docs/plan.md` | 설명 규칙을 "뜻은 그 뜻을 가진 항목에만 적는다"로 바꾸고, 규칙과 기본 지표의 설명을 되살림. 에이전트에게는 가리키는 항목의 설명을 함께 보인다고 계획에 적음 | 구조 필드 사본 금지를 설명 전체 삭제로 적용해 규칙과 지표의 뜻이 사라졌음 | tests/test_ontology.py | 요청: 2026-12-21 |
| 2026-12-21 | 보완 | quality | `.claude/rubrics/code.md`, `tests/test_ontology.py` | R3을 설명 규칙의 목록 사본 대신 `ontology/CLAUDE.md`를 가리키게 줄이고, 규칙과 속성에 설명이 있는지는 테스트로 검사함 | PR 전 검토가 R3이 정본 규칙을 범위를 바꿔 다시 적었다고 지적함 | tests/test_ontology.py | 요청: 2026-12-21 |
| 2026-12-21 | 보완 | mechanical | `.claude/hooks/review_diffs.py`, `.claude/settings.json`, `.claude/skills/run-evaluation/SKILL.md` | 평가와 검토에 넘길 diff를 스크립트가 나눠 만들고, 지금 커밋의 diff 경로가 지시문에 없으면 hook이 에이전트 호출을 막음 | diff를 나누지 않고 두 에이전트에 같은 diff를 넘기는 실수가 되풀이되어 #9 2라운드에서 같은 지적이 두 번 나왔음 | .claude/hooks/review_diffs.py | 요청: 2026-12-21 |
| 2026-12-21 | 보완 | boundary | `.claude/agents/pr-reviewer.md` | 산출물 파일에서는 범위와 전파만 보고, 규약과 루브릭 판정은 평가에 맡김 | 늘 보는 항목(정본 충돌, 다시 적은 정의)이 루브릭 R3과 같은 기준으로 산출물을 판정해 평가와 지적이 겹쳤음 | 장치 없음: 에이전트 정의 | 요청: 2026-12-21 |
| 2026-12-21 | 보완 | domain-fact | `.claude/rules/docs.md` | 문서 체계의 정본 층에 평가셋(`eval/`)을 더함 | 평가셋의 정답 SQL과 정답 IR이 단계 완료 조건의 기준이 되어, 다른 문서가 맞추는 정본으로 둠 | tests/test_eval_set.py | 요청: 2026-12-21 |
| 2026-12-21 | 보완 | boundary | `.claude/harness/config.json` | 산출물(`outputs`)에 `eval/`을 더함 | 평가셋의 정답 IR과 SQL이 PR 전 검토만 받고 평가 에이전트의 판정을 거치지 않았음 | .claude/harness/config.json | 요청: 2026-12-21 |
| 2026-12-21 | 보완 | mechanical | `.claude/hooks/review_diffs.py`, `.claude/skills/run-evaluation/SKILL.md` | diff를 나눌 `outputs`를 지금 worktree의 설정에서 읽고, 평가 없이 검토만 받는 작업은 `--base`로 2라운드 기준을 줌 | PR 전 검토가 worktree에서 메인 체크아웃의 `outputs`를 읽는 점과 평가 없는 작업의 2라운드 기준이 바뀌지 않는 점을 지적함 | tests/test_review_diffs.py | 요청: 2026-12-21 |
| 2026-12-21 | 보완 | quality | `ontology/CLAUDE.md`, `.claude/rubrics/code.md#R3` | 규칙과 제약의 설명에 해당하거나 위반하는지 가르는 기준(비교 단위, 경계, 허용 오차)을 적고, 판정하지 않는 행의 처리는 조건과 원천에 둠. R3 제목을 이 규칙을 지킨다로 바꿈 | R3이 `overpaid_order` 설명에 허용 오차가 없다고 두 작업에서 세 번 지적했고, 사용자도 온톨로지만 보고 허용 여부를 알 수 없었음 | 장치 없음: 설명 문장의 판단은 평가 R3이 봄 | .claude/rubrics/code.md#R3 |
| 2026-12-21 | 쌓임 | quality | `.claude/rubrics/code.md#R4` | 바뀐 파일이 그 폴더 CLAUDE.md의 규약을 지키는지 보는 R4를 더함 | 폴더 CLAUDE.md 규약 위반이 루브릭 항목이 없어 세 작업에서 `new`로 흩어져 나왔음 | 장치 없음: 평가 에이전트가 루브릭으로 판정 | .claude/rubrics/code.md#new |
| 2026-12-21 | 보완 | domain-fact | `eval/CLAUDE.md` | 검산 목록을 다시 적지 않고 `tests/test_eval_set.py`를 가리키게 줄이고, 작성자가 반환한 `question_form`은 평가셋에 옮기지 않는다고 적음 | #10 PR 전 검토 2라운드가 테스트의 검산 목록을 다시 적은 문장과, 평가셋에서 지운 `form`과 이름이 같은 작성자 반환 키를 지적함 | tests/test_eval_set.py | 요청: 2026-12-21 |
| 2026-12-21 | 쌓임 | mechanical | `.claude/harness/config.json`, `pyproject.toml`, `CLAUDE.md` | 저장소 검사(`check`)에 ruff lint를 더하고 노트북은 뺌. 포맷터는 넣지 않음 | 테스트 층 가운데 정적 검사가 없어 #10 평가에서 PEP 8 빈 줄 같은 지적을 사람 눈으로 냈음. 포맷터는 첫 실행의 서식 diff가 커서 미룸(사용자 결정) | .claude/harness/config.json | 요청: 2026-12-21 |
| 2026-12-21 | 쌓임 | workflow | `tests/CLAUDE.md`, `.claude/agents/test-author.md`, `.claude/skills/run-evaluation/SKILL.md` | 테스트를 막는 문제의 층으로 나누는 규약을 두고, 연결·검산·검사의 검사 층은 구현 맥락이 없는 `test-author`가 정본만 보고 쓰게 함. 기존 테스트로 막을 수 있으면 새로 쓰지 않고, 노트북 수치를 기대값으로 쓰지 않음 | 테스트를 구현자인 메인이 필요할 때마다 써서 체계가 없었고, 검산이 구현과 같은 경로를 쓰거나 노트북 수치를 기준값으로 삼았음(사용자 지적) | 장치 없음: 테스트 작성은 에이전트 정의와 스킬 절차로 운영 | 요청: 2026-12-21 |
| 2026-12-21 | 보완 | workflow | `tests/CLAUDE.md` | 층 표에 함수의 입출력을 보는 동작 층을 더함 | 기존 테스트 리뷰에서 노트북 sql magic과 hook 헬퍼의 테스트가 어느 층에도 들지 않았음 | 장치 없음: 테스트 분류 기준 | 요청: 2026-12-21 |
| 2026-12-21 | 보완 | quality | `ontology/CLAUDE.md` | 규칙과 제약의 설명 규칙이 판정 키 이름 대신 그 항목이 해당이나 위반을 가리는 뜻으로 대상을 가리키게 하고, 제약 주요 키에 `attributes`를 더함 | #11 PR 전 검토에서 키 이름(`condition`, `conditions`)으로 대상을 가리켜 `conditions` 없는 제약(`order_basic`)이 빠지는 지적이 라운드마다 나왔음 | 장치 없음: 설명 판정은 평가 R3이 봄 | 요청: 2026-12-21 |
