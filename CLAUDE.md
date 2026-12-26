# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 프로젝트

Olist 브라질 이커머스 데이터로 온톨로지 기반 한국어 text-to-SQL을 만드는 프로젝트다. 목표, 설계 결정, 단계는 `docs/plan.md`에, 프로젝트 용어는 `docs/glossary.md`에 있다.

## 명령

```bash
uv sync                          # 의존성 설치 (Python 3.12)
bash .claude/cloud/prepare.sh    # 의존성 설치, 원본 CSV 내려받기, DB 만들기를 한 번에
git config core.hooksPath .claude/githooks   # 커밋할 때 ruff와 하네스 변경 이력 검사(저장소를 새로 받으면 한 번)
uv run python src/load_data.py   # data/raw/*.csv → data/database.duckdb의 bronze 스키마
uv run python -m text_to_sql.build   # sql/ → silver와 gold를 모두 다시 만들고 검사
uv run python scripts/column_usage.py    # gold 컬럼마다 쓰이는 곳
uv run python scripts/session_usage.py <세션 기록 jsonl>   # 메인의 도구 결과와 이어진 조회의 크기
uv run python scripts/ask.py <질문> --model <모델>   # LLM의 응답, SQL, 결과, 비용. 키가 있어야 한다(아래 키 절)
uv run python scripts/evaluate.py --model <모델>   # 개발용 평가셋을 IR 방식으로 세 번 돌려 채점하고 eval/runs/에 기록
uv run python scripts/show_compiled.py <문항 id>   # 정답 SQL과 컴파일한 SQL, 두 결과
uv run python scripts/compiled_snapshot.py save|compare <파일>   # 원천이나 컴파일러를 바꾸기 전후의 결과와 조인 수 비교
uv run ruff check                # lint와 빠진 타입 선언(노트북 제외)
uv run pyright                   # src/, tests/, scripts/ 타입 검사
uv run pyright -p .claude        # hook과 하네스 스크립트 타입 검사
uv run pytest -q -n 4 --dist worksteal   # 온톨로지와 sql/을 DB와 대조(silver와 gold까지 만든 DB 필요)
```

## 키

클라우드 세션의 환경 변수에는 Claude와 OpenRouter의 키가 없고, 키는 Doppler에 있다. LLM을 부르는 명령은 앞에 `scripts/with_llm_keys.sh`를 붙여 돌린다(예: `scripts/with_llm_keys.sh uv run python scripts/ask.py <질문> --model <모델>`). 환경 변수에 키가 없다고 API를 쓸 수 없다고 판단하지 않는다. 키 값은 출력하거나 파일에 적지 않는다.

## 데이터

- `data/`는 git으로 추적하지 않는다. 원본 CSV(`data/raw/olist_*.csv`)는 `.claude/cloud/prepare.sh`가 Kaggle에서 받고 DB까지 만든다.
- silver와 gold의 정의는 `sql/`에 있고, 고치는 방법은 `sql/CLAUDE.md`에 있다. 노트북에 남은 silver와 gold를 바꾸는 셀은 그때의 기록이므로 다시 실행하지 않는다.
