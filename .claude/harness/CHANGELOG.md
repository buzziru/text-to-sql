# 하네스 변경 이력

> 하네스 변경만 적는다. 칸 형식: solo-harness `docs/formats.md` 4절. 칸 안에 `|`를 쓰지 않는다.

| 날짜 | 종류 | 유형 | 대상 | 변경 | 사유 | 장치 | 근거 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2026-12-14 | 쌓임 | workflow | .claude/harness/ | 첫 구축 | 하네스 구축 | 장치 없음: 첫 구축 | build |
| 2026-12-14 | 쌓임 | domain-fact | `CLAUDE.md`, `ontology/CLAUDE.md`, `docs/glossary.md`, `docs/plan.md` | 온톨로지 형식 규약을 폴더 CLAUDE.md로, Customer 집계 기준을 용어집으로, data_dictionary 처리 결정을 계획 3단계로 옮김 | 온톨로지 파일을 다룰 때만 필요한 규약이고 같은 사실을 두 곳에 두지 않기 위해. 3단계에서 Pydantic 모델이 형식의 정본이 되면 폴더 CLAUDE.md를 모델을 가리키게 줄인다 | 장치 없음: 문서 위치 이동 | 요청: 2026-12-14 |
