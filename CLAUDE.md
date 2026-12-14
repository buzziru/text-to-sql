# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 프로젝트

Olist 브라질 이커머스 데이터로 온톨로지 기반 한국어 text-to-SQL을 만드는 프로젝트다. 목표, 설계 결정, 단계는 `docs/plan.md`에, 프로젝트 용어는 `docs/glossary.md`에 있다.

## 명령

```bash
uv sync                          # 의존성 설치 (Python 3.12)
uv run python src/load_data.py   # data/raw/*.csv → data/database.duckdb의 bronze 스키마
uv run pytest -q                 # 온톨로지를 DB와 대조(silver와 gold까지 만든 DB 필요)
```

## 데이터

- `data/`는 git으로 추적하지 않는다. 원본 CSV(`data/raw/olist_*.csv`)는 Kaggle에서 직접 내려받아 둔다.
- bronze → silver 변환과 정제는 지금 노트북에만 있다. silver를 다시 만들어야 하면 `notebooks/schema/02_Bronze-to-Silver.ipynb`\~`05_Value_Range.ipynb`를 본 뒤 `notebooks/customer_analysis/02_Amount_Difference.ipynb`를 본다. 금액 컬럼의 DECIMAL 변환과 `silver.v_order_quality`의 최종 정의는 뒤의 노트북에 있다.
- `gold.fact_orders`를 만드는 SQL은 `notebooks/customer_analysis/02_Amount_Difference.ipynb`에 있다.
