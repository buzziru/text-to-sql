#!/bin/bash
# 이 저장소에 파이썬 환경과 DB를 갖춘다. 이미 갖췄으면 바로 끝난다.
# 클라우드 환경의 setup script와 세션 시작 hook이 함께 쓴다.
cd "$(dirname "${BASH_SOURCE[0]}")/../.." || exit 1

uv sync -q --locked || exit 1

if ! ls data/raw/olist_*.csv >/dev/null 2>&1; then
  mkdir -p data/raw &&
    curl -fsSL -o data/olist.zip https://www.kaggle.com/api/v1/datasets/download/olistbr/brazilian-ecommerce &&
    uv run --no-sync python -m zipfile -e data/olist.zip data/raw || exit 1
  rm data/olist.zip
fi

sources=$(git hash-object src/load_data.py src/text_to_sql/build.py sql/*/*.sql | git hash-object --stdin)
[ -f data/database.duckdb ] && [ "$(cat data/.built 2>/dev/null)" = "$sources" ] && exit 0
uv run --no-sync python src/load_data.py &&
  uv run --no-sync python -m text_to_sql.build &&
  echo "$sources" > data/.built
