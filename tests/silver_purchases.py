from datetime import date, datetime

import duckdb
from rule_sql import LOADED


def valid_purchases(con: duckdb.DuckDBPyConnection) -> dict[str, list[datetime]]:
    """고객마다 배송 완료 주문의 구매 시각을 silver에서 모은다. 그런 주문이 없는 고객은 빈 목록이다."""
    rows = con.execute(
        f"SELECT c.customer_unique_id, o.purchased_at, {LOADED.rules['valid_order'].condition}"
        " FROM silver.orders o JOIN silver.customers c USING (customer_id)"
    ).fetchall()
    timestamps: dict[str, list[datetime]] = {customer: [] for customer, *_ in rows}
    for customer, timestamp, valid in rows:
        if valid:
            timestamps[customer].append(timestamp)
    return timestamps


def purchase_dates(timestamps: list[datetime]) -> list[date]:
    return sorted({t.date() for t in timestamps})
