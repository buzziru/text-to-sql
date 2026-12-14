# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 프로젝트 개요

Olist 브라질 이커머스 데이터셋(Kaggle)을 DuckDB에 올리고, 그 위에 YAML 온톨로지(개념, 관계, 지표, 업무 규칙)를 정의해 자연어 질문을 SQL로 바꾸는 text-to-SQL 시스템을 만드는 프로젝트다. 목표, 정한 설계, 단계는 `docs/plan.md`에, 프로젝트 용어는 `docs/glossary.md`에 있다. 초기 단계라 `src/text_to_sql/ontology/`의 `loader.py`, `models.py`, `registry.py`, `validator.py`는 아직 빈 파일이고, 테스트·lint 설정은 없다.

## 명령

```bash
uv sync                          # 의존성 설치 (Python 3.12)
uv run python src/load_data.py   # data/raw/*.csv → data/database.duckdb의 bronze 스키마
```

`text_to_sql` 패키지는 `src/` 레이아웃이라 `uv sync`로 editable 설치된 뒤 `from text_to_sql.database import conn_db, query`로 쓴다.

## 데이터 계층

- `data/`는 `.gitignore`에 들어 있다. 원본 CSV(`data/raw/olist_*.csv`)는 직접 내려받아 둔다.
- 메달리온 구조: `bronze`(CSV 원본, 테이블 이름에서 `olist_`, `_dataset`을 뗌) → `silver`(정제) → `gold`(`fact_orders`).
- bronze → silver 변환과 정제(도시 이름 보정 `silver.city_corrections`, 카테고리 번역 보정, 품질 뷰 `silver.v_order_quality` 등)는 `notebooks/schema/02_Bronze-to-Silver.ipynb`\~`05_Value_Range.ipynb`에만 있고 저장소 코드에는 없다. silver를 다시 만들어야 하면 이 노트북을 본다.
- 데이터 검증 결과와 정제 이력은 `docs/data/data_quality.md`, 테이블·컬럼 정의는 `docs/data/data_dictionary.md`에 적는다(둘 다 작성 중).
- 경로 상수는 `src/text_to_sql/config.py`(`DB_PATH`, `RAW_DIR`)에 있다. `src/load_data.py`는 같은 상수를 따로 정의한다.

## 온톨로지 (`ontology/`)

온톨로지 YAML은 모두 `silver` 테이블을 원천으로 가리킨다(`source.table: silver.<table>`, `source.column`). 설명·별칭은 한국어로 쓴다. 파일 이름은 PascalCase(`OrderCustomer.yaml`)지만 `id`는 snake_case(`order_customer`)이고, 관계·규칙은 이 `id`로 서로를 참조한다.

| 폴더 | 내용 | 주요 키 |
| --- | --- | --- |
| `concepts/` | 개념(엔티티) | `id`, `aliases`, `identity.attribute`, `attributes[].source`, `data_type` |
| `relationships/` | 개념 사이 관계, 파일 하나에 관계 하나 | `source`, `target`, `type`(`one_to_many` 등), `mapping` |
| `metrics/` | 지표 | `aggregation`, `expression`, `grain`, `source`, `default_filters` |
| `business_rules/` | 업무 규칙 | `condition`, `scope.concept`, `severity` |
| `constraints/` | 개념별 제약 | `constraints[]` |
| `domain_knowledges/` | 도메인 사실(브라질 CEP 등) | `facts[]` |
| `glossary.yaml`, `ontology.yaml` | 아직 비어 있음 | |

관계의 `mapping`은 두 형태다. 직접 조인은 `mapping.source`/`mapping.target`에 테이블·컬럼을 적고, 다른 관계를 거치는 조인은 `mapping.via`에 관계 `id` 목록을 적는다(예: `customer_places_order`는 `customer_has_order_customer` → `order_customer_associated_with_order`).

### Customer와 OrderCustomer

Olist의 `customers.customer_id`는 주문마다 새로 발급되고, 실제 고객은 `customer_unique_id`로 식별된다. 그래서 실제 고객은 `Customer`(식별자 `customer_unique_id`), 주문 단위 고객 레코드는 `OrderCustomer`(식별자 `customer_id`)로 나눴다. 고객 단위 집계(재구매, 코호트)는 `customer_unique_id` 기준이어야 한다.
