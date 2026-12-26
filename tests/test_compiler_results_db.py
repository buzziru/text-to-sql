"""결과 표를 만드는 규칙(개체별 집계 차원, `split_by`, `each`, 계산, 합계)을 직접 쓴 SQL과 대조한다."""

from collections.abc import Iterator
from datetime import date
from typing import Any, NamedTuple

import duckdb
import pytest
from rule_sql import LOADED as ONTOLOGY

from text_to_sql.compare import same_result
from text_to_sql.compiler import Compiled, compile_ir
from text_to_sql.config import DB_PATH
from text_to_sql.ir import IR
from text_to_sql.notes import SAME_DAY_NOTE
from text_to_sql.validate import Problems, validate

FACTS = """
WITH d AS (
    SELECT *, CAST(DATE_TRUNC('month', purchased_at) AS DATE) AS mon,
        CAST(DATE_TRUNC('quarter', purchased_at) AS DATE) AS q,
        CAST(delivered_at AS DATE) > estimated_delivery_date AS late
    FROM gold.fact_orders WHERE order_status = 'delivered'),
i AS (
    SELECT d.*, l.product_id, l.seller_id, l.price, l.freight_value, s.seller_state, s.seller_city
    FROM silver.order_items l JOIN d USING (order_id) JOIN silver.sellers s USING (seller_id))
"""


@pytest.fixture(scope="module")
def con() -> Iterator[duckdb.DuckDBPyConnection]:
    with duckdb.connect(str(DB_PATH), read_only=True) as connection:
        yield connection


def compiled(raw: dict[str, Any]) -> Compiled:
    ir = IR.model_validate(raw)
    assert validate(ir, ONTOLOGY) == Problems(missing=[], rejected=[])
    return compile_ir(ir, ONTOLOGY)


def during(start: str, end: str, dimension: str = "purchase_date") -> dict[str, Any]:
    return {"kind": "time_range", "dimension": dimension, "start": start, "end": end}


class Case(NamedTuple):
    """`sql`의 `{}`에 `right`를 넣으면 기대값, `wrong`을 넣으면 규칙을 틀리게 읽은 값이다. `FACTS` 뒤에 붙는다."""

    name: str
    ir: dict[str, Any]
    sql: str
    right: str
    wrong: str


YEAR = during("2017-01-01", "2018-01-01")
HALF = during("2018-01-01", "2018-07-01")
IN_YEAR = "purchased_at >= '2017-01-01' AND purchased_at < '2018-01-01'"
IN_HALF = "purchased_at >= '2018-01-01' AND purchased_at < '2018-07-01'"
STATE = {"id": "customer_state"}
MONTH = {"id": "purchase_date", "grain": "month"}
SHARE = {"type": "share"}
RUNNING = {"type": "running_total", "along": "purchase_date"}
CHANGE = {"type": "change", "time_dimension": "purchase_date", "shift": 1, "unit": "month", "output": "difference"}


def per_seller(metric: str, how: dict[str, Any]) -> dict[str, Any]:
    return {"metric": metric, "per": "seller", "filters": [HALF], "name": "group", **how}


SOLD_IN_HALF = f""", a AS (SELECT * FROM silver.orders LEFT JOIN silver.order_items USING (order_id)),
n AS (SELECT product_id, COUNT(DISTINCT order_id) AS c, SUM(price) AS p FROM a
    WHERE {IN_HALF} AND product_id IS NOT NULL GROUP BY 1)
"""
FIRST, SECOND = (
    {"kind": "dimension", "dimension": "purchase_number", "op": "=", "value": n} for n in (1, 2)
)
IN_2018 = {"kind": "time_range", "dimension": "purchase_date", "start": "2018-01-01", "end": "2019-01-01"}
ENTITY_CASES = [
    Case(
        "step_follows_each_group",
        {"metrics": [{"id": "order_count", "calc": [{"type": "step", "along": "purchase_date", "to": "previous"}]}],
         "dimensions": [{"id": "purchase_date", "grain": "quarter"}, {"id": "customer_state"}]},
        """, n AS (SELECT q, customer_state AS s, COUNT(*) AS c FROM d GROUP BY 1, 2)
        SELECT q, s, c / LAG(c) OVER ({} ORDER BY q) FROM n""",
        "PARTITION BY s", "",
    ),
    Case(
        "step_leaves_out_rows_without_a_place",
        {"metrics": [{"id": "order_count", "calc": [{"type": "step", "along": "first_purchase_review_score",
                                                     "to": "next"}]}],
         "dimensions": [{"id": "first_purchase_review_score"}]},
        """, n AS (SELECT s, COUNT(*) AS c FROM (
            SELECT first_purchase_review_score AS s FROM gold.fact_orders JOIN gold.dim_customers
            USING (customer_unique_id) WHERE order_status = 'delivered') GROUP BY 1)
        SELECT a.s, (SELECT b.c FROM n AS b WHERE b.s > a.s {} ORDER BY b.s NULLS LAST LIMIT 1) / a.c
        FROM n AS a""",
        "", "OR (b.s IS NULL AND a.s IS NOT NULL)",
    ),
    Case(
        "rank_is_given_within_the_group_and_ties_share_it",
        {"metrics": [{"id": "order_count", "calc": [{"type": "rank", "within": ["purchase_date"]}]}],
         "dimensions": [{"id": "purchase_date", "grain": "quarter"}, {"id": "customer_state"}]},
        """, n AS (SELECT q, customer_state AS s, COUNT(*) AS c FROM d GROUP BY 1, 2)
        SELECT q, s, 1 + (SELECT COUNT(*) FROM n AS m WHERE m.q = n.q AND m.c {} n.c) FROM n""",
        ">", ">=",
    ),
    Case(
        "top_entities_are_chosen_for_each_row",
        {"metrics": [{"id": "product_amount", "top": {"per": "seller", "n": 3}}],
         "dimensions": [{"id": "purchase_date", "grain": "quarter"}]},
        """, n AS (SELECT q, seller_id, SUM(price) AS v FROM i GROUP BY 1, 2),
        r AS (SELECT n.*, ROW_NUMBER() OVER (PARTITION BY q ORDER BY {} DESC, seller_id) AS k FROM n
        JOIN (SELECT seller_id, SUM(price) AS total FROM i GROUP BY 1) USING (seller_id))
        SELECT q, SUM(v) FROM r WHERE k <= 3 GROUP BY 1""",
        "v", "total",
    ),
    Case(
        "grade_adds_up_the_share_with_its_own_value",
        {"metrics": [{"id": "seller_count"}], "dimensions": [
            {"metric": "product_amount", "per": "seller", "cumulative_share": [50, 80], "name": "grade"}]},
        """, n AS (SELECT seller_id, SUM(price) AS v FROM i GROUP BY 1),
        r AS (SELECT (SUM(v) OVER (ORDER BY v DESC, seller_id) {}) / SUM(v) OVER () AS share FROM n)
        SELECT CASE WHEN share <= 0.5 THEN 'A' WHEN share <= 0.8 THEN 'B' ELSE 'C' END, COUNT(*) FROM r GROUP BY 1""",
        "", "- v",
    ),
    Case(
        "entity_on_one_side_only_counts_as_zero_on_the_other",
        {"metrics": [{"id": "seller_count"}], "dimensions": [{
            "metric": "order_count", "filters": [IN_2018], "minus": {"metric": "order_count", "filters": [YEAR]},
            "per": "seller", "bins": [0, 10], "name": "growth",
        }]},
        """, n AS (SELECT seller_id, COUNT(DISTINCT order_id) FILTER (YEAR(purchased_at) = 2018) AS now,
        COUNT(DISTINCT order_id) FILTER (YEAR(purchased_at) = 2017) AS before FROM i GROUP BY 1)
        SELECT CASE WHEN now - before < 0 THEN '0 미만' WHEN now - before < 10 THEN '0 이상 10 미만'
        ELSE '10 이상' END, COUNT(*) FROM n {} GROUP BY 1""",
        "", "WHERE now > 0 AND before > 0",
    ),
    Case(
        "divisor_without_filters_shares_them",
        {"metrics": [{"id": "customer_count"}], "filters": [{
            "kind": "metric", "metric": "freight_amount", "divide": {"metric": "product_amount"},
            "filters": [FIRST], "per": "customer", "op": ">", "value": 0.5,
        }]},
        """, n AS (SELECT customer_unique_id AS c, SUM(freight_value) FILTER (purchased_at::DATE = day) AS freight,
        SUM(price) {} AS price FROM i JOIN (SELECT customer_unique_id, MIN(purchased_at)::DATE AS day FROM d GROUP BY 1)
        USING (customer_unique_id) GROUP BY 1) SELECT COUNT(*) FROM n WHERE freight / price > 0.5""",
        "FILTER (purchased_at::DATE = day)", "",
    ),
    Case(
        "median_leaves_out_entities_without_the_value",
        {"metrics": [{"aggregate": "median", "per": "customer", "name": "v", "of": {
            "metric": "product_amount", "filters": [SECOND]}}]},
        """, n AS (SELECT customer_unique_id AS c, purchased_at::DATE AS day, SUM(price) AS v FROM i GROUP BY 1, 2),
        r AS (SELECT c, v, ROW_NUMBER() OVER (PARTITION BY c ORDER BY day) AS k FROM n)
        SELECT MEDIAN({}::DOUBLE) FROM (SELECT DISTINCT c FROM r)
        LEFT JOIN (SELECT c, v FROM r WHERE k = 2) USING (c)""",
        "v", "COALESCE(v, 0)",
    ),
    Case(
        "average_counts_each_combination_once",
        {"metrics": [{"aggregate": "avg", "per": ["order", "seller"], "name": "v", "of": {
            "metric": "order_item_count"}}]},
        """, n AS (SELECT order_id, seller_id, COUNT(*) AS v FROM i GROUP BY 1, 2) SELECT AVG(v) FROM n {}""",
        "", "JOIN i USING (order_id, seller_id)",
    ),
    Case(
        "order_with_a_product_bought_twice",
        {"metrics": [{"id": "order_count"}], "filters": [{
            "kind": "metric", "metric": "order_item_count", "per": ["order_customer", "product"],
            "op": ">=", "value": 2,
        }]},
        "SELECT COUNT(DISTINCT order_id) FROM (SELECT order_id FROM i GROUP BY {} HAVING COUNT(*) >= 2)",
        "order_id, product_id", "order_id",
    ),
    Case(
        "rank_leaves_out_entities_without_rows",
        {"metrics": [{"id": "order_count"}], "dimensions": [per_seller("order_count", {"ntile": 4})]},
        f""", n AS (SELECT seller_id, COUNT(DISTINCT order_id) AS c FROM i WHERE {IN_HALF} GROUP BY 1),
        r AS (SELECT seller_id, NTILE(4) OVER (ORDER BY c DESC, seller_id) AS g FROM n)
        SELECT g, COUNT(DISTINCT order_id) FROM i {{}} JOIN r USING (seller_id) GROUP BY 1""",
        "LEFT", "INNER",
    ),
    Case(
        "unsold_products_make_no_row",
        {"metrics": [{"aggregate": "avg", "per": "product", "of": {"metric": "order_item_count"}, "name": "sold"}],
         "dimensions": [{"metric": "product_amount", "per": "product", "bins": [100], "name": "amount"}]},
        """, p AS (SELECT product_id, SUM(price) AS amount, COUNT(*) AS sold FROM i GROUP BY 1)
        SELECT CASE WHEN amount < 100 THEN '100 미만' WHEN amount >= 100 THEN '100 이상' ELSE '값 없음' END, AVG(sold)
        FROM gold.dim_products {} JOIN p USING (product_id) GROUP BY 1""",
        "INNER", "LEFT",
    ),
    Case(
        "rank_does_not_keep_the_row_of_unsold_products",
        {"metrics": [{"id": "order_item_count"}, {"id": "order_item_count", "name": "place", "calc": [
            {"type": "rank"}]}],
         "dimensions": [{"metric": "product_amount", "per": "product", "bins": [100], "name": "amount"}]},
        """, p AS (SELECT product_id, SUM(price) AS amount, COUNT(*) AS sold FROM i GROUP BY 1),
        g AS (SELECT CASE WHEN amount < 100 THEN '100 미만' WHEN amount >= 100 THEN '100 이상' ELSE '값 없음' END AS a,
        COALESCE(SUM(sold), 0) AS c FROM gold.dim_products {} JOIN p USING (product_id) GROUP BY 1)
        SELECT a, c::BIGINT, RANK() OVER (ORDER BY c DESC) FROM g""",
        "INNER", "LEFT",
    ),
    Case(
        "value_to_subtract_keeps_the_row_of_customers_without_reviews",
        {"metrics": [{"id": "review_count", "calc": [
            {"type": "running_total", "along": "score"}, {"type": "minus", "metric": "order_count"}]}],
         "dimensions": [{"metric": "average_review_score", "per": "customer", "bins": [3], "name": "score"}]},
        """, c AS (SELECT customer_unique_id AS u, AVG(review_score) AS a FROM d GROUP BY 1),
        g AS (SELECT CASE WHEN a < 3 THEN 1 WHEN a >= 3 THEN 2 ELSE 3 END AS k, order_id
            FROM d LEFT JOIN c ON u = customer_unique_id),
        n AS (SELECT k, COUNT(DISTINCT review_id) AS reviewed, COUNT(DISTINCT order_id) AS orders
            FROM g LEFT JOIN silver.order_reviews USING (order_id) GROUP BY 1)
        SELECT CASE k WHEN 1 THEN '3 미만' WHEN 2 THEN '3 이상' ELSE '값 없음' END,
        (SUM(reviewed - orders) OVER (ORDER BY k))::BIGINT
        FROM n {}""",
        "", "WHERE k < 3",
    ),
    Case(
        "orders_without_a_value_keep_an_empty_row",
        {"metrics": [{"id": "average_review_score"}],
         "dimensions": [{"metric": "average_review_score", "per": "customer", "bins": [3], "name": "score"}]},
        """, c AS (SELECT customer_unique_id AS u, AVG(review_score) AS a FROM d GROUP BY 1)
        SELECT CASE WHEN a < 3 THEN '3 미만' WHEN a >= 3 THEN '3 이상' ELSE '값 없음' END, AVG(review_score)
        FROM d JOIN c ON u = customer_unique_id {} GROUP BY 1""",
        "", "WHERE a IS NOT NULL",
    ),
    Case(
        "divisor_does_not_keep_the_row_of_unsold_products",
        {"metrics": [{"id": "order_item_count", "calc": [{"type": "divide", "metric": "product_count"}]}],
         "dimensions": [{"metric": "product_amount", "per": "product", "bins": [100], "name": "amount"}]},
        """, p AS (SELECT product_id, SUM(price) AS amount, COUNT(*) AS sold FROM i GROUP BY 1)
        SELECT CASE WHEN amount < 100 THEN '100 미만' WHEN amount >= 100 THEN '100 이상' ELSE '값 없음' END,
        COALESCE(SUM(sold), 0) / COUNT(*) FROM gold.dim_products {} JOIN p USING (product_id) GROUP BY 1""",
        "INNER", "LEFT",
    ),
    Case(
        "rows_without_a_place_are_not_neighbors",
        {"metrics": [{"id": "order_count", "orders": "all", "calc": [{"type": "step", "along": "g", "to": "next"}]}],
         "dimensions": [{"metric": "product_amount", "per": "product", "orders": "all", "filters": [HALF],
                         "bins": [100], "name": "g"}]},
        SOLD_IN_HALF + """, k AS (SELECT CASE WHEN a.product_id IS NULL THEN 4 WHEN p IS NULL THEN 3
            WHEN p < 100 THEN 1 ELSE 2 END AS g, COUNT(DISTINCT order_id) AS c FROM a LEFT JOIN n USING (product_id)
            GROUP BY 1)
        SELECT CASE g WHEN 1 THEN '100 미만' WHEN 2 THEN '100 이상' WHEN 3 THEN '값 없음' ELSE '상품 없는 주문' END,
        CASE WHEN g IN {} THEN LEAD(c) OVER (ORDER BY g) / c END FROM k""",
        "(1)", "(1, 3)",
    ),
    Case(
        "hidden_metric_does_not_drop_the_row_with_a_value",
        {"metrics": [{"id": "order_count", "hidden": True},
                     {"id": "order_item_count", "split_by": {"customer_state": None}}],
         "dimensions": [{"metric": "average_review_score", "per": "customer", "bins": [3], "name": "score"}, STATE],
         "order_by": [{"by": "order_count"}]},
        """, c AS (SELECT customer_unique_id AS u, AVG(review_score) AS a FROM d GROUP BY 1),
        g AS (SELECT CASE WHEN a < 3 THEN '3 미만' WHEN a >= 3 THEN '3 이상' ELSE '값 없음' END AS k, order_id,
            customer_state AS s FROM d JOIN c ON u = customer_unique_id),
        n AS (SELECT k, COUNT(*) AS items FROM g JOIN silver.order_items USING (order_id) GROUP BY 1)
        SELECT DISTINCT k, s, items FROM g JOIN n USING (k) {}""",
        "", "WHERE k <> '값 없음'",
    ),
    Case(
        "each_does_not_keep_the_row_of_entities_without_rows",
        {"metrics": [{"aggregate": "avg", "per": "order", "of": {"metric": "product_amount", "filters": [HALF]},
                      "name": "v", "each": {"dimension": "purchase_date", "grain": "month", "stat": "avg"}}],
         "dimensions": [{"metric": "product_amount", "per": "order", "filters": [HALF], "bins": [100], "name": "g"}],
         "filters": [during("2017-01-01", "2018-07-01")]},
        f""", o AS (SELECT order_id, mon, SUM(price) AS p FROM i WHERE {IN_HALF} GROUP BY 1, 2),
        m AS (SELECT CASE WHEN p < 100 THEN '100 미만' ELSE '100 이상' END AS g, mon, AVG(p) AS a FROM o GROUP BY 1, 2)
        SELECT g, AVG(a) FROM m GROUP BY 1 {{}}""",
        "", "UNION ALL SELECT '값 없음', NULL",
    ),
    Case(
        "divisor_of_an_entity_does_not_keep_the_row",
        {"metrics": [{"aggregate": "avg", "per": "product", "name": "v", "of": {
            "metric": "product_amount", "filters": [HALF],
            "divide": {"metric": "order_item_count", "filters": [YEAR]}}}],
         "dimensions": [{"metric": "product_amount", "per": "product", "filters": [HALF], "bins": [100], "name": "g"}]},
        f""", n AS (SELECT product_id, SUM(price) FILTER ({IN_HALF}) AS p, COUNT(*) FILTER ({IN_YEAR}) AS c
            FROM i GROUP BY 1)
        SELECT CASE WHEN p < 100 THEN '100 미만' ELSE '100 이상' END, AVG(p / NULLIF(c, 0))
        FROM n WHERE p IS NOT NULL GROUP BY 1 {{}}""",
        "", "UNION ALL SELECT '값 없음', NULL",
    ),
    Case(
        "last_group_has_no_next_even_with_unsold_products",
        {"metrics": [{"id": "product_count", "calc": [{"type": "step", "along": "amount", "to": "next"}]}],
         "dimensions": [{"metric": "product_amount", "per": "product", "bins": [100], "name": "amount"}]},
        """, p AS (SELECT product_id, SUM(price) AS amount FROM i GROUP BY 1),
        n AS (SELECT COUNT(*) FILTER (amount < 100) AS low, COUNT(*) FILTER (amount >= 100) AS high,
        COUNT(*) FILTER (amount IS NULL) AS unsold FROM gold.dim_products LEFT JOIN p USING (product_id))
        SELECT '100 미만', high / low FROM n UNION ALL SELECT '100 이상', {} FROM n UNION ALL SELECT '값 없음', NULL""",
        "NULL", "unsold / high",
    ),
    Case(
        "running_total_from_the_largest",
        {"metrics": [{"id": "order_count"}, {"id": "order_count", "name": "place", "calc": [
            {"type": "rank", "is_unique": True}]}, {"id": "order_count", "name": "stacked", "calc": [
            {"type": "running_total", "largest_first": True}]}], "dimensions": [{"id": "seller"}]},
        """, n AS (SELECT seller_id, COUNT(DISTINCT order_id) AS c FROM i GROUP BY 1)
        SELECT a.seller_id, a.c, COUNT(*), SUM(b.c)::BIGINT FROM n a JOIN n b
        ON b.c > a.c OR (b.c = a.c AND {}) GROUP BY ALL""",
        "b.seller_id <= a.seller_id", "TRUE",
    ),
    Case(
        "count_without_rows_is_zero",
        {"metrics": [{"id": "order_count"}], "dimensions": [per_seller("order_count", {"bins": [1, 10]})]},
        f""", n AS (SELECT seller_id, COUNT(DISTINCT order_id) AS c FROM i WHERE {IN_HALF} GROUP BY 1)
        SELECT CASE WHEN c IS NULL THEN {{}} WHEN c < 10 THEN '1 이상 10 미만' ELSE '10 이상' END,
        COUNT(DISTINCT order_id) FROM i LEFT JOIN n USING (seller_id) GROUP BY 1""",
        "'1 미만'", "'값 없음'",
    ),
    Case(
        "amount_without_rows_is_its_own_group",
        {"metrics": [{"id": "order_count"}], "dimensions": [per_seller("product_amount", {"bins": [1000]})]},
        f""", n AS (SELECT seller_id, SUM(price) AS c FROM i WHERE {IN_HALF} GROUP BY 1)
        SELECT CASE WHEN c IS NULL THEN {{}} WHEN c < 1000 THEN '1000 미만' ELSE '1000 이상' END,
        COUNT(DISTINCT order_id) FROM i LEFT JOIN n USING (seller_id) GROUP BY 1""",
        "'값 없음'", "'1000 미만'",
    ),
    Case(
        "ratio_of_an_entity_divides_its_two_metrics",
        {"metrics": [{"id": "seller_count"}], "filters": [
            {"kind": "metric", "metric": "late_delivery_rate", "per": "seller", "op": ">=", "value": 0.2}
        ]},
        """SELECT COUNT(DISTINCT seller_id) FROM i WHERE seller_id IN (
        SELECT seller_id FROM i GROUP BY 1 HAVING COUNT(DISTINCT order_id) FILTER (late) {} >= 0.2)""",
        "/ NULLIF(COUNT(DISTINCT order_id) FILTER (delivered_at IS NOT NULL), 0)", "",
    ),
    Case(
        "ratio_of_an_entity_as_a_dimension",
        {"metrics": [{"id": "seller_count"}], "dimensions": [
            {"metric": "average_order_value", "per": "seller", "bins": [100, 500], "name": "group"}
        ]},
        """, n AS (SELECT seller_id, SUM(price) / {} AS c FROM i GROUP BY 1)
        SELECT CASE WHEN c < 100 THEN '100 미만' WHEN c < 500 THEN '100 이상 500 미만' ELSE '500 이상' END, COUNT(*)
        FROM n GROUP BY 1""",
        "COUNT(DISTINCT order_id)", "1",
    ),
    Case(
        "order_without_products_is_not_a_product_sold_zero_times",
        {"metrics": [{"id": "order_count", "orders": "all"}], "dimensions": [
            {"metric": "order_count", "per": "product", "orders": "all", "filters": [HALF], "bins": [1], "name": "g"}
        ]},
        SOLD_IN_HALF + """SELECT CASE WHEN product_id IS NULL THEN {} WHEN c IS NULL THEN '1 미만' ELSE '1 이상' END,
        COUNT(DISTINCT order_id) FROM a LEFT JOIN n USING (product_id) GROUP BY 1""",
        "'상품 없는 주문'", "'1 미만'",
    ),
    Case(
        "order_without_products_is_not_a_product_without_an_amount",
        {"metrics": [{"id": "order_count", "orders": "all"}], "dimensions": [
            {"metric": "product_amount", "per": "product", "orders": "all", "filters": [HALF], "bins": [100],
             "name": "g"}
        ]},
        SOLD_IN_HALF + """SELECT CASE WHEN product_id IS NULL THEN {} WHEN c IS NULL THEN '값 없음'
        WHEN p < 100 THEN '100 미만' ELSE '100 이상' END,
        COUNT(DISTINCT order_id) FROM a LEFT JOIN n USING (product_id) GROUP BY 1""",
        "'상품 없는 주문'", "'값 없음'",
    ),
]

SOLD = {"id": "order_count", "name": "sold"}
SPLIT_CASES = [
    Case(
        "split_empties_use_the_name_of_the_result_dimension",
        {"metrics": [
            {"id": "order_count", "orders": "all"},
            {**SOLD, "orders": "all", "split_by": {"customer_state": "seller_state"}},
        ], "dimensions": [STATE]},
        """, b AS (SELECT customer_state AS k, COUNT(*) AS n FROM gold.fact_orders GROUP BY 1),
        s AS (SELECT CASE WHEN l.order_id IS NULL THEN {} ELSE s.seller_state END AS k, COUNT(DISTINCT o.order_id) AS n
        FROM gold.fact_orders o LEFT JOIN silver.order_items l USING (order_id)
        LEFT JOIN silver.sellers s USING (seller_id) GROUP BY 1)
        SELECT COALESCE(b.k, s.k), COALESCE(b.n, 0), COALESCE(s.n, 0) FROM b FULL JOIN s ON b.k = s.k""",
        "NULL", "'상품 없는 주문'",
    ),
    Case(
        "split_city_takes_its_own_state_along",
        {"metrics": [{"id": "order_count"}, {**SOLD, "split_by": {"customer_city": "seller_city"}}],
         "dimensions": [{"id": "customer_city"}]},
        """, b AS (SELECT customer_city AS c, customer_state AS s, COUNT(*) AS n FROM d GROUP BY 1, 2),
        t AS (SELECT seller_city AS c, {} AS s, COUNT(DISTINCT order_id) AS n FROM i GROUP BY 1, 2)
        SELECT COALESCE(b.c, t.c), COALESCE(b.s, t.s), COALESCE(b.n, 0), COALESCE(t.n, 0)
        FROM b FULL JOIN t ON b.c = t.c AND b.s = t.s""",
        "seller_state", "customer_state",
    ),
    Case(
        "split_city_beside_its_named_state",
        {"metrics": [
            {"id": "order_count"}, {**SOLD, "split_by": {"customer_city": "seller_city", "st": "seller_state"}},
        ], "dimensions": [{"id": "customer_city"}, {"id": "customer_state", "name": "st"}]},
        """, b AS (SELECT customer_city AS c, customer_state AS s, COUNT(*) AS n FROM d GROUP BY 1, 2),
        t AS (SELECT seller_city AS c, {} AS s, COUNT(DISTINCT order_id) AS n FROM i GROUP BY 1, 2)
        SELECT COALESCE(b.c, t.c), COALESCE(b.s, t.s), COALESCE(b.n, 0), COALESCE(t.n, 0)
        FROM b FULL JOIN t ON b.c = t.c AND b.s = t.s""",
        "seller_state", "customer_state",
    ),
    Case(
        "undivided_city_drops_its_state_too",
        {"metrics": [{"id": "order_count"}, {**SOLD, "split_by": {"customer_city": None}}],
         "dimensions": [{"id": "customer_city"}]},
        "SELECT customer_city, customer_state, COUNT(*), {} FROM d GROUP BY 1, 2",
        "(SELECT COUNT(*) FROM d)", "SUM(COUNT(*)) OVER (PARTITION BY customer_state)",
    ),
    Case(
        "share_within_a_city_keeps_its_state",
        {"metrics": [{"id": "order_count", "calc": [{**SHARE, "within": ["customer_city"]}]}],
         "dimensions": [{"id": "customer_city"}, {"id": "purchase_date", "grain": "year"}]},
        """SELECT customer_city, customer_state, DATE_TRUNC('year', purchased_at)::DATE,
        COUNT(*) / SUM(COUNT(*)) OVER (PARTITION BY {}) FROM d GROUP BY 1, 2, 3""",
        "customer_city, customer_state", "customer_city",
    ),
    Case(
        "share_within_a_city_keeps_its_named_state",
        {"metrics": [{"id": "order_count", "calc": [{**SHARE, "within": ["customer_city"]}]}],
         "dimensions": [
             {"id": "customer_city"}, {"id": "customer_state", "name": "st"}, {"id": "purchase_date", "grain": "year"},
         ]},
        """SELECT customer_city, customer_state, DATE_TRUNC('year', purchased_at)::DATE,
        COUNT(*) / SUM(COUNT(*)) OVER (PARTITION BY {}) FROM d GROUP BY 1, 2, 3""",
        "customer_city, customer_state", "customer_city",
    ),
]

IN_RR = {"kind": "dimension", "dimension": STATE, "op": "=", "value": "RR"}


def monthly(stat: str, skip_empty: bool = False) -> dict[str, Any]:
    return {"dimension": "purchase_date", "grain": "month", "stat": stat, "skip_empty": skip_empty}


EACH_CASES = [
    *(
        Case(
            f"days_with_a_matching_moment_count_{name}",
            {"metrics": [{"id": "order_count", "each": {"dimension": "purchase_date", "grain": "day", "stat": "avg"}}],
             "filters": [during("2018-03-01", "2018-04-01"), {
                 "kind": "dimension", "dimension": {"id": "purchase_date"}, "op": op, "value": value,
             }]},
            f"""SELECT COUNT(*) / {{}} FROM d WHERE {where}
            AND purchased_at >= '2018-03-01' AND purchased_at < '2018-04-01'""",
            days, wrong,
        )
        for name, op, value, where, days, wrong in [
            ("from", ">=", "2018-03-10 12:00", "purchased_at >= '2018-03-10 12:00'", "22", "21"),
            ("after", ">", "2018-03-10 12:00", "purchased_at > '2018-03-10 12:00'", "22", "21"),
            ("before", "<", "2018-03-10 12:00", "purchased_at < '2018-03-10 12:00'", "10", "9"),
            ("between", "between", ["2018-03-10 12:00", "2018-03-12 12:00"],
             "purchased_at BETWEEN '2018-03-10 12:00' AND '2018-03-12 12:00'", "3", "2"),
            ("in", "in", ["2018-03-10 13:49:08", "2018-03-10 14:07:19", "2018-03-12 12:35:39"],
             "purchased_at IN ('2018-03-10 13:49:08', '2018-03-10 14:07:19', '2018-03-12 12:35:39')", "2", "1"),
            ("except", "!=", "2018-03-10 00:00", "purchased_at <> '2018-03-10'", "31", "30"),
        ]
    ),
    Case(
        "months_without_orders_count_as_zero",
        {"metrics": [{"id": "order_count", "each": monthly("avg")}], "filters": [YEAR, IN_RR]},
        f"SELECT COUNT(*) / {{}} FROM d WHERE {IN_YEAR} AND customer_state = 'RR'", "12", "COUNT(DISTINCT mon)",
    ),
    Case(
        "skip_empty_leaves_months_without_orders_out",
        {"metrics": [{"id": "order_count", "each": monthly("avg", skip_empty=True)}], "filters": [YEAR, IN_RR]},
        f"SELECT COUNT(*) / {{}} FROM d WHERE {IN_YEAR} AND customer_state = 'RR'", "COUNT(DISTINCT mon)", "12",
    ),
    Case(
        "each_quarter_counts_its_own_months",
        {"metrics": [{"id": "order_count", "each": monthly("avg")}], "filters": [YEAR],
         "dimensions": [STATE, {"id": "purchase_date", "grain": "quarter"}]},
        f"SELECT customer_state, q, COUNT(*) / {{}} FROM d WHERE {IN_YEAR} GROUP BY 1, 2", "3", "COUNT(DISTINCT mon)",
    ),
    Case(
        "ratio_is_taken_in_each_month",
        {"metrics": [{"id": "average_order_value", "each": monthly("median")}], "filters": [YEAR]},
        f""", m AS (SELECT mon, SUM(price) AS p, COUNT(DISTINCT order_id) AS n FROM i WHERE {IN_YEAR} GROUP BY 1)
        SELECT {{}} FROM m""",
        "MEDIAN(p / n)", "SUM(p) / SUM(n)",
    ),
    Case(
        "extra_time_filter_leaves_out_months_without_such_days",
        {"metrics": [{"id": "order_count", "each": monthly("avg")}], "filters": [
            YEAR, IN_RR, {"kind": "dimension", "dimension": MONTH, "op": "!=", "value": "2017-01-01"},
        ]},
        f"SELECT COUNT(*) / {{}} FROM d WHERE {IN_YEAR} AND customer_state = 'RR' AND mon <> '2017-01-01'", "11", "12",
    ),
]

BY_STATE_MONTH = f", m AS (SELECT customer_state AS s, mon, COUNT(*) AS n FROM d WHERE {IN_YEAR} GROUP BY 1, 2)"
MONEY = """, m AS (SELECT {key} AS k, SUM(price) AS p, SUM(freight_value) AS f FROM i WHERE {when} GROUP BY 1)"""
BY_STATE = MONEY.format(key="customer_state", when=IN_HALF)
BY_MONTH = MONEY.format(key="mon", when="TRUE")
HALF_SHARES = """, m AS (SELECT customer_state AS s, mon, COUNT(*) AS n FROM d GROUP BY 1, 2),
t AS (SELECT mon, SUM(n) AS n FROM m GROUP BY 1)
SELECT a.s, a.mon, a.n / {now} - COALESCE(b.n, 0) / {before}
FROM m a LEFT JOIN m b ON b.s = a.s AND b.mon = a.mon - INTERVAL 1 MONTH
WHERE a.mon >= '2018-01-01' AND a.mon < '2018-07-01'"""
WHOLE = "(SELECT SUM(n) FROM t WHERE mon >= '{}' AND mon < '{}')"
FREIGHT = {"type": "minus", "metric": "freight_amount"}

DELIVERED_CHANGE = {**CHANGE, "time_dimension": "delivered_date"}
IN_ROWS_OF_YEAR = [
    {"dimension": "purchase_date", "op": ">=", "value": "2017-01-01"},
    {"dimension": "purchase_date", "op": "<", "value": "2018-01-01"},
]
BY_DELIVERED = """, m AS (
    SELECT CAST(DATE_TRUNC('month', delivered_at) AS DATE) AS k, COUNT(*) AS n FROM d GROUP BY 1)"""
IN_HALF_BEFORE = "purchased_at >= '2017-01-01' AND purchased_at < '2017-07-01'"
FREIGHT_PER_ITEM = {"aggregate": "avg", "of": {"id": "item_freight"}, "per": "order_item"}
SAME_STATE = {"kind": "dimension", "dimension": {"id": "same_state_shipping"}, "op": "=", "value": True}
CALC_CASES = [
    Case(
        "moving_average_needs_every_month",
        {"metrics": [{"id": "order_count", "calc": [{"type": "moving_average", "along": "purchase_date", "n": 2}]}],
         "dimensions": [STATE, MONTH], "filters": [YEAR]},
        BY_STATE_MONTH + " SELECT a.s, a.mon, (a.n + b.n) / 2 FROM m a {}",
        "LEFT JOIN m b ON b.s = a.s AND b.mon = a.mon - INTERVAL 1 MONTH",
        "ASOF LEFT JOIN m b ON b.s = a.s AND b.mon < a.mon",
    ),
    Case(
        "moving_average_starts_with_the_months_before_the_range",
        {"metrics": [{"id": "order_count", "calc": [{"type": "moving_average", "along": "purchase_date", "n": 3}]}],
         "dimensions": [MONTH], "filters": [HALF]},
        """
        , m AS (SELECT mon, COUNT(*) AS n FROM d GROUP BY 1)
        SELECT a.mon, (SELECT IF(COUNT(*) = 3, AVG(b.n), NULL) FROM m b
                       WHERE b.mon BETWEEN a.mon - INTERVAL 2 MONTH AND a.mon AND b.mon >= {})
        FROM m a WHERE a.mon >= '2018-01-01' AND a.mon < '2018-07-01'""",
        "DATE '2017-01-01'", "DATE '2018-01-01'",
    ),
    Case(
        "moving_average_does_not_use_months_before_the_analysis",
        {"metrics": [{"id": "order_count", "calc": [{"type": "moving_average", "along": "purchase_date", "n": 3}]}],
         "dimensions": [MONTH], "filters": [during("2017-02-01", "2017-06-01")]},
        """
        , m AS (SELECT mon, COUNT(*) AS n FROM d GROUP BY 1)
        SELECT a.mon, (SELECT IF(COUNT(*) = 3, AVG(b.n), NULL) FROM m b
                       WHERE b.mon BETWEEN a.mon - INTERVAL 2 MONTH AND a.mon AND b.mon >= {})
        FROM m a WHERE a.mon >= '2017-02-01' AND a.mon < '2017-06-01'""",
        "DATE '2017-01-01'", "DATE '2016-01-01'",
    ),
    Case(
        "moving_average_of_each_state_starts_with_the_months_before_the_range",
        {"metrics": [{"id": "order_count", "calc": [{"type": "moving_average", "along": "purchase_date", "n": 3}]}],
         "dimensions": [STATE, MONTH], "filters": [HALF]},
        """
        , m AS (SELECT customer_state AS s, mon, COUNT(*) AS n FROM d GROUP BY 1, 2)
        SELECT a.s, a.mon, (SELECT IF(COUNT(*) = 3, AVG(b.n), NULL) FROM m b
                            WHERE b.s = a.s AND b.mon BETWEEN a.mon - INTERVAL 2 MONTH AND a.mon AND b.mon >= {})
        FROM m a WHERE a.mon >= '2018-01-01' AND a.mon < '2018-07-01'""",
        "DATE '2017-01-01'", "DATE '2018-01-01'",
    ),
    Case(
        "moving_average_of_a_ratio_starts_with_the_months_before_the_range",
        {"metrics": [{"id": "average_delivery_days",
                      "calc": [{"type": "moving_average", "along": "purchase_date", "n": 3}]}],
         "dimensions": [MONTH], "filters": [HALF]},
        """
        , m AS (SELECT mon, AVG(DATE_DIFF('day', purchased_at::DATE, delivered_at::DATE)) AS n FROM d GROUP BY 1)
        SELECT a.mon, (SELECT IF(COUNT(*) = 3, AVG(b.n), NULL) FROM m b
                       WHERE b.mon BETWEEN a.mon - INTERVAL 2 MONTH AND a.mon AND b.mon >= {})
        FROM m a WHERE a.mon >= '2018-01-01' AND a.mon < '2018-07-01'""",
        "DATE '2017-01-01'", "DATE '2018-01-01'",
    ),
    Case(
        "moving_average_counts_zero_where_another_metric_makes_the_row",
        {"metrics": [{"id": "order_count"},
                     {"id": "late_order_count", "name": "late",
                      "calc": [{"type": "moving_average", "along": "purchase_date", "n": 3}]}],
         "dimensions": [STATE, MONTH], "filters": [HALF]},
        """
        , m AS (SELECT customer_state AS s, mon, COUNT(*) AS n,
                    COUNT(*) FILTER (WHERE late) AS late FROM d GROUP BY 1, 2)
        SELECT a.s, a.mon, a.n, (SELECT IF(COUNT(*) = 3, AVG(b.late), NULL) FROM m b WHERE b.s = a.s AND {}
                                 AND b.mon BETWEEN a.mon - INTERVAL 2 MONTH AND a.mon)
        FROM m a WHERE a.mon >= '2018-01-01' AND a.mon < '2018-07-01'""",
        "TRUE", "b.late > 0",
    ),
    Case(
        "moving_average_of_many_days",
        {"metrics": [{"id": "order_count", "calc": [{"type": "moving_average", "along": "purchase_date", "n": 7}]}],
         "dimensions": [{"id": "purchase_date", "grain": "day"}], "filters": [during("2018-08-01", "2018-08-20")]},
        """
        , m AS (SELECT purchased_at::DATE AS day, COUNT(*) AS n FROM d GROUP BY 1)
        SELECT a.day, (SELECT IF(COUNT(*) = 7, AVG(b.n), NULL) FROM m b
                       WHERE b.day BETWEEN a.day - 6 AND a.day AND b.day >= {})
        FROM m a WHERE a.day >= '2018-08-01' AND a.day < '2018-08-20'""",
        "DATE '2017-01-01'", "DATE '2018-08-01'",
    ),
    Case(
        "moving_average_of_the_chosen_states_together_next_to_each_state",
        {"metrics": [{"id": "order_count"},
                     {"id": "order_count", "name": "together", "split_by": {"customer_state": None},
                      "calc": [{"type": "moving_average", "along": "purchase_date", "n": 3}]}],
         "dimensions": [STATE, MONTH], "filters": [
             HALF, {"kind": "dimension", "dimension": STATE, "op": "in", "value": ["SP", "RJ"]}]},
        """
        , m AS (SELECT customer_state AS s, mon, COUNT(*) AS n FROM d
              WHERE customer_state IN ('SP', 'RJ') GROUP BY 1, 2),
        t AS (SELECT mon, SUM(n) AS n FROM m GROUP BY 1)
        SELECT a.s, a.mon, a.n, (SELECT IF(COUNT(*) = 3, AVG(b.n), NULL) FROM t b
                                 WHERE b.mon BETWEEN a.mon - INTERVAL 2 MONTH AND a.mon AND b.mon >= {})
        FROM m a WHERE a.mon >= '2018-01-01' AND a.mon < '2018-07-01'""",
        "DATE '2017-01-01'", "DATE '2018-01-01'",
    ),
    Case(
        "moving_average_by_another_date_keeps_the_orders_of_the_question",
        {"metrics": [{"id": "order_count"},
                     {"id": "order_count", "name": "delivered", "split_by": {"purchase_date": "delivered_date"},
                      "calc": [{"type": "moving_average", "along": "purchase_date", "n": 3}]}],
         "dimensions": [MONTH], "filters": [HALF]},
        """
        , p AS (SELECT * FROM d WHERE purchased_at < '2018-07-01' AND purchased_at >= {}),
        b AS (SELECT DATE_TRUNC('month', purchased_at)::DATE AS mon, COUNT(*) AS n FROM d
              WHERE purchased_at >= '2018-01-01' AND purchased_at < '2018-07-01' GROUP BY 1),
        t AS (SELECT DATE_TRUNC('month', delivered_at)::DATE AS mon, COUNT(*) AS n FROM p
              WHERE delivered_at IS NOT NULL GROUP BY 1)
        SELECT k.mon, COALESCE(b.n, 0), (SELECT IF(COUNT(*) = 3, AVG(x.n), NULL) FROM t x
                                         WHERE x.mon BETWEEN k.mon - INTERVAL 2 MONTH AND k.mon)
        FROM (SELECT mon FROM b UNION SELECT mon FROM t WHERE mon >= '2018-01-01'
              UNION ALL SELECT NULL WHERE EXISTS (SELECT 1 FROM p WHERE delivered_at IS NULL)) k
        LEFT JOIN b USING (mon)""",
        "'2018-01-01'", "'2017-11-01'",
    ),
    Case(
        "moving_average_of_weeks_when_the_range_starts_inside_a_week",
        {"metrics": [{"id": "order_count", "calc": [{"type": "moving_average", "along": "purchase_date", "n": 4}]}],
         "dimensions": [{"id": "purchase_date", "grain": "week"}], "filters": [during("2018-05-01", "2018-07-02")]},
        """
        , m AS (SELECT DATE_TRUNC('week', purchased_at)::DATE AS w, COUNT(*) AS n FROM d
                WHERE purchased_at < '2018-07-02' {} GROUP BY 1)
        SELECT a.w, (SELECT IF(COUNT(*) = 4, AVG(b.n), NULL) FROM m b WHERE b.w BETWEEN a.w - 21 AND a.w)
        FROM m a WHERE a.w >= '2018-04-30'""",
        "", "AND NOT purchased_at::DATE = '2018-04-30'",
    ),
    Case(
        "moving_average_counts_zero_where_a_condition_makes_the_row",
        {"metrics": [{"id": "late_order_count",
                      "calc": [{"type": "moving_average", "along": "purchase_date", "n": 3}]}],
         "dimensions": [STATE, MONTH], "filters": [HALF],
         "having": [{"metric": "order_count", "op": ">=", "value": 1}]},
        """
        , m AS (SELECT customer_state AS s, mon, COUNT(*) FILTER (WHERE late) AS late FROM d GROUP BY 1, 2)
        SELECT a.s, a.mon, (SELECT IF(COUNT(*) = 3, AVG(b.late), NULL) FROM m b WHERE b.s = a.s AND {}
                            AND b.mon BETWEEN a.mon - INTERVAL 2 MONTH AND a.mon)
        FROM m a WHERE a.mon >= '2018-01-01' AND a.mon < '2018-07-01'""",
        "TRUE", "b.late > 0",
    ),
    Case(
        "moving_average_counts_zero_for_days_without_orders_before_the_range",
        {"metrics": [{"id": "order_count", "calc": [{"type": "moving_average", "along": "purchase_date", "n": 7}]}],
         "dimensions": [{"id": "purchase_date", "grain": "day"}],
         "filters": [HALF, {"kind": "dimension", "dimension": STATE, "op": "=", "value": "RR"}]},
        """
        , m AS (SELECT purchased_at::DATE AS day FROM d WHERE customer_state = 'RR'),
        k AS (SELECT UNNEST(GENERATE_SERIES(MIN(day), MAX(day), INTERVAL 1 DAY))::DATE AS day FROM m
              WHERE day >= '2018-01-01' AND day < '2018-07-01')
        SELECT k.day, (SELECT IF({}, COUNT(*) / 7, NULL) FROM m WHERE m.day BETWEEN k.day - 6 AND k.day)
        FROM k""",
        "TRUE", "k.day - 6 >= (SELECT MIN(day) FROM m WHERE day >= '2017-12-26')",
    ),
    Case(
        "moving_average_is_blank_outside_the_range_of_its_own_metric",
        {"metrics": [{"id": "order_count"},
                     {"id": "order_count", "name": "average", "filters": [during("2018-01-01", "2018-04-01")],
                      "calc": [{"type": "moving_average", "along": "purchase_date", "n": 3}]}],
         "dimensions": [MONTH], "filters": [during("2017-07-01", "2018-07-01")]},
        """
        , m AS (SELECT mon, COUNT(*) AS n FROM d GROUP BY 1)
        SELECT a.mon, a.n, (SELECT IF(a.mon BETWEEN '2018-01-01' AND '2018-03-01' {}, AVG(b.n), NULL) FROM m b
                            WHERE b.mon BETWEEN a.mon - INTERVAL 2 MONTH AND a.mon)
        FROM m a WHERE a.mon >= '2017-07-01' AND a.mon < '2018-07-01'""",
        "", "OR TRUE",
    ),
    Case(
        "moving_average_is_blank_after_its_range_where_another_date_makes_the_row",
        {"metrics": [{"id": "order_count", "name": "average",
                      "calc": [{"type": "moving_average", "along": "purchase_date", "n": 3}]},
                     {"id": "order_count", "name": "delivered", "split_by": {"purchase_date": "delivered_date"}}],
         "dimensions": [MONTH], "filters": [HALF]},
        """
        , m AS (SELECT mon, COUNT(*) AS n FROM d WHERE purchased_at < '2018-07-01' GROUP BY 1),
        t AS (SELECT DATE_TRUNC('month', delivered_at)::DATE AS mon, COUNT(*) AS n FROM d
              WHERE purchased_at >= '2018-01-01' AND purchased_at < '2018-07-01' GROUP BY 1)
        SELECT t.mon, (SELECT IF(t.mon < '2018-07-01' {}, SUM(b.n) / 3, NULL) FROM m b
                       WHERE b.mon BETWEEN t.mon - INTERVAL 2 MONTH AND t.mon), t.n FROM t""",
        "", "OR t.mon < '2018-09-01'",
    ),
    Case(
        "moving_average_is_blank_beyond_the_elapsed_months_of_its_own_metric",
        {"metrics": [{"id": "order_count"},
                     {"id": "order_count", "name": "average",
                      "filters": [{"kind": "dimension", "op": "<=", "value": 1, "dimension": {
                          "elapsed": {"start": "purchase_date", "end": "delivered_date", "unit": "month"}}}],
                      "calc": [{"type": "moving_average", "along": "months", "n": 2}]}],
         "dimensions": [{"elapsed": {"start": "purchase_date", "end": "delivered_date", "unit": "month"},
                         "name": "months"}],
         "filters": [HALF]},
        """
        , e AS (SELECT DATE_DIFF('month', mon, DATE_TRUNC('month', delivered_at)) AS months,
                    delivered_at::DATE - purchased_at::DATE AS days
                FROM d WHERE purchased_at >= '2018-01-01' AND purchased_at < '2018-07-01'),
        m AS (SELECT months, COUNT(*) AS n, COUNT(*) FILTER (WHERE months <= 1) AS few
              FROM e GROUP BY 1)
        SELECT a.months, a.n, IF(a.months BETWEEN 1 AND {}, (SELECT AVG(b.few) FROM m b
                                                            WHERE b.months BETWEEN a.months - 1 AND a.months), NULL)
        FROM m a""",
        "1", "3",
    ),
    Case(
        "moving_average_is_blank_beyond_the_elapsed_days_of_its_own_metric",
        {"metrics": [{"id": "order_count"},
                     {"id": "order_count", "name": "average",
                      "filters": [{"kind": "dimension", "op": "<=", "value": 40, "dimension": {
                          "elapsed": {"start": "purchase_date", "end": "delivered_date", "unit": "day"}}}],
                      "calc": [{"type": "moving_average", "along": "months", "n": 2}]}],
         "dimensions": [{"elapsed": {"start": "purchase_date", "end": "delivered_date", "unit": "month"},
                         "name": "months"}],
         "filters": [HALF]},
        """
        , e AS (SELECT DATE_DIFF('month', mon, DATE_TRUNC('month', delivered_at)) AS months,
                    delivered_at::DATE - purchased_at::DATE AS days
                FROM d WHERE purchased_at >= '2018-01-01' AND purchased_at < '2018-07-01'),
        m AS (SELECT months, COUNT(*) AS n, COUNT(*) FILTER (WHERE days <= 40) AS few
              FROM e GROUP BY 1)
        SELECT a.months, a.n, IF(a.months BETWEEN 1 AND {}, (SELECT AVG(b.few) FROM m b
                                                            WHERE b.months BETWEEN a.months - 1 AND a.months), NULL)
        FROM m a""",
        "2", "3",
    ),
    Case(
        "moving_average_is_blank_outside_the_year_of_its_own_metric",
        {"metrics": [{"id": "order_count"},
                     {"id": "order_count", "name": "average",
                      "filters": [{"kind": "dimension", "op": "=", "value": "2017-01-01",
                                   "dimension": {"id": "purchase_date", "grain": "year"}}],
                      "calc": [{"type": "moving_average", "along": "purchase_date", "n": 3}]}],
         "dimensions": [MONTH]},
        """
        , m AS (SELECT mon, COUNT(*) AS n FROM d GROUP BY 1 UNION ALL SELECT DATE '2016-11-01', 0)
        SELECT a.mon, a.n, (SELECT IF(a.mon >= '2017-03-01' AND a.mon < '{}', AVG(b.n), NULL) FROM m b
                            WHERE b.mon BETWEEN a.mon - INTERVAL 2 MONTH AND a.mon)
        FROM m a""",
        "2018-01-01", "2018-07-01",
    ),
    Case(
        "moving_average_is_blank_beyond_its_own_metric_along_binned_days",
        {"metrics": [{"id": "order_count"},
                     {"id": "order_count", "name": "average",
                      "filters": [{"kind": "dimension", "op": "<", "value": 20, "dimension": {
                          "elapsed": {"start": "purchase_date", "end": "delivered_date", "unit": "day"}}}],
                      "calc": [{"type": "moving_average", "along": "days", "n": 2}]}],
         "dimensions": [{"elapsed": {"start": "purchase_date", "end": "delivered_date", "unit": "day"},
                         "bins": [10, 20, 30], "labels": ["빠름", "보통", "느림", "아주 느림"], "name": "days"}],
         "filters": [HALF]},
        """
        , e AS (SELECT delivered_at::DATE - purchased_at::DATE AS days FROM d
                WHERE purchased_at >= '2018-01-01' AND purchased_at < '2018-07-01'),
        m AS (SELECT CASE WHEN days < 10 THEN '빠름' WHEN days < 20 THEN '보통' WHEN days < 30 THEN '느림'
                         WHEN days >= 30 THEN '아주 느림' END AS name, COUNT(*) AS n FROM e GROUP BY 1)
        SELECT name, n, CASE WHEN name IN ('보통'{}) THEN (SELECT SUM(n) / 2 FROM m WHERE name IN ('빠름', '보통')) END
        FROM m""",
        "", ", '느림'",
    ),
    Case(
        "moving_average_along_the_months_until_delivery",
        {"metrics": [{"id": "order_count", "calc": [{"type": "moving_average", "along": "months", "n": 2}]}],
         "dimensions": [{"elapsed": {"start": "purchase_date", "end": "delivered_date", "unit": "month"},
                         "name": "months"}],
         "filters": [HALF]},
        """
        , m AS (SELECT DATE_DIFF('month', mon, DATE_TRUNC('month', delivered_at)) AS months, COUNT(*) AS n FROM d
                WHERE purchased_at >= '2018-01-01' AND purchased_at < '2018-07-01' GROUP BY 1)
        SELECT a.months, IF(a.months IS NULL, NULL, (SELECT IF(COUNT(*) = {}, AVG(b.n), NULL) FROM m b
                                                     WHERE b.months BETWEEN a.months - 1 AND a.months)) FROM m a""",
        "2", "1",
    ),
    Case(
        "running_total_restarts_for_each_state",
        {"metrics": [{"id": "order_count", "calc": [RUNNING]}], "dimensions": [STATE, MONTH], "filters": [YEAR]},
        BY_STATE_MONTH + " SELECT a.s, a.mon, SUM(b.n) FROM m a JOIN m b ON {} GROUP BY 1, 2",
        "b.s = a.s AND b.mon <= a.mon", "b.mon <= a.mon",
    ),
    Case(
        "running_total_adds_empty_values_last",
        {"metrics": [{"id": "order_count", "calc": [{"type": "running_total", "along": "review_score"}]}],
         "dimensions": [{"id": "review_score"}]},
        """, m AS (SELECT review_score AS r, COUNT(*) AS n FROM d GROUP BY 1)
        SELECT a.r, (SELECT SUM(b.n) FROM m b WHERE {}) FROM m a""",
        "a.r IS NULL OR b.r <= a.r", "b.r IS NULL OR b.r <= a.r",
    ),
    Case(
        "running_total_follows_the_order_of_bins",
        {"metrics": [{"id": "order_count", "calc": [{"type": "running_total", "along": "group"}]}],
         "dimensions": [per_seller("product_amount", {"bins": [500, 10000]})]},
        f""", n AS (SELECT seller_id, SUM(price) AS c FROM i WHERE {IN_HALF} GROUP BY 1),
        m AS (SELECT CASE WHEN c IS NULL THEN 4 WHEN c < 500 THEN 1 WHEN c < 10000 THEN 2 ELSE 3 END AS g,
        COUNT(DISTINCT order_id) AS n FROM i LEFT JOIN n USING (seller_id) GROUP BY 1),
        w AS (SELECT *, ['500 미만', '500 이상 10000 미만', '10000 이상', '값 없음'][g] AS k FROM m)
        SELECT a.k, SUM(b.n) FROM w a JOIN w b ON {{}} GROUP BY 1""",
        "b.g <= a.g", "b.k <= a.k",
    ),
    Case(
        "change_moves_the_last_days_back_to_the_end_of_the_month",
        {"metrics": [{"id": "order_count", "calc": [CHANGE]}],
         "dimensions": [{"id": "purchase_date", "grain": "day"}], "filters": [during("2018-03-01", "2018-04-01")]},
        """, m AS (SELECT purchased_at::DATE AS k, COUNT(*) AS n FROM d GROUP BY 1)
        SELECT a.k, a.n - COALESCE(b.n, 0) FROM m a LEFT JOIN m b ON {}
        WHERE a.k >= '2018-03-01' AND a.k < '2018-04-01'""",
        "b.k = CAST(a.k - INTERVAL 1 MONTH AS DATE)", "CAST(b.k + INTERVAL 1 MONTH AS DATE) = a.k",
    ),
    Case(
        "change_between_rows_adds_no_rows",
        {"metrics": [{"id": "order_count", "calc": [CHANGE]}], "dimensions": [STATE, MONTH], "filters": [YEAR]},
        """, m AS (SELECT customer_state AS s, mon, COUNT(*) AS n FROM d GROUP BY 1, 2),
        a AS (SELECT * FROM m WHERE mon >= '2017-01-01' AND mon < '2018-01-01'),
        b AS (SELECT s, mon + INTERVAL 1 MONTH AS mon, n FROM m WHERE mon >= '2016-12-01' AND mon < '2017-12-01')
        SELECT COALESCE(a.s, b.s), COALESCE(a.mon, b.mon)::DATE, COALESCE(a.n, 0) - COALESCE(b.n, 0)
        FROM a {} JOIN b ON b.s = a.s AND b.mon = a.mon""",
        "LEFT", "FULL",
    ),
    Case(
        "change_of_a_ratio_compares_two_ratios",
        {"metrics": [{"id": "freight_amount", "calc": [{"type": "divide", "metric": "product_amount"}, CHANGE]}],
         "dimensions": [MONTH], "filters": [HALF]},
        BY_MONTH + """ SELECT a.k, {} FROM m a JOIN m b ON b.k = a.k - INTERVAL 1 MONTH
        WHERE a.k >= '2018-01-01' AND a.k < '2018-07-01'""",
        "a.f / a.p - b.f / b.p", "(a.f - b.f) / (a.p - b.p)",
    ),
    Case(
        "change_of_a_share_keeps_the_whole_when_rows_carry_the_time",
        {"metrics": [{"id": "order_count", "calc": [SHARE, CHANGE]}], "dimensions": [STATE, MONTH], "filters": [HALF]},
        HALF_SHARES.format(now=WHOLE.format("2018-01-01", "2018-07-01"), before="{}"),
        WHOLE.format("2018-01-01", "2018-07-01"), WHOLE.format("2017-12-01", "2018-06-01"),
    ),
    Case(
        "change_of_a_share_within_a_month_moves_the_month_too",
        {"metrics": [{"id": "order_count", "calc": [{**SHARE, "within": ["purchase_date"]}, CHANGE]}],
         "dimensions": [STATE, MONTH], "filters": [HALF]},
        HALF_SHARES.format(now="(SELECT n FROM t WHERE t.mon = a.mon)", before="(SELECT n FROM t WHERE t.mon = {})"),
        "a.mon - INTERVAL 1 MONTH", "a.mon",
    ),
    Case(
        "change_follows_the_time_that_the_metric_is_split_by",
        {"metrics": [{**SOLD, "split_by": {"purchase_date": "delivered_date"},
                      "calc": [DELIVERED_CHANGE]}],
         "dimensions": [MONTH], "having": IN_ROWS_OF_YEAR},
        BY_DELIVERED + """ SELECT a.k, a.n - COALESCE(b.n, 0) FROM m a LEFT JOIN m b ON {}
        WHERE a.k >= '2017-01-01' AND a.k < '2018-01-01'""",
        "b.k = a.k - INTERVAL 1 MONTH", "b.k = a.k",
    ),
    Case(
        "change_moves_the_divisor_by_its_own_time",
        {"metrics": [{**SOLD, "split_by": {"purchase_date": "delivered_date"},
                      "calc": [{"type": "divide", "metric": "order_count"}, DELIVERED_CHANGE]}],
         "dimensions": [MONTH], "having": IN_ROWS_OF_YEAR},
        BY_DELIVERED + """, p AS (SELECT mon AS k, COUNT(*) AS n FROM d GROUP BY 1)
        SELECT a.k, a.n / p.n - b.n / {} FROM m a JOIN p USING (k) JOIN m b ON b.k = a.k - INTERVAL 1 MONTH
        WHERE a.k >= '2017-01-01' AND a.k < '2018-01-01'""",
        "(SELECT n FROM p WHERE p.k = b.k)", "p.n",
    ),
    Case(
        "change_keeps_the_period_of_a_divisor_without_the_time",
        {"metrics": [{"id": "product_amount", "filters": [HALF], "calc": [{
            "type": "divide", "metric": "product_amount", "filters": [YEAR], "split_by": {"purchase_date": None},
            "each": {"dimension": MONTH["id"], "grain": MONTH["grain"], "stat": "avg"},
        }, CHANGE]}], "dimensions": [MONTH]},
        BY_MONTH + """, w AS (SELECT AVG(p) AS p FROM m WHERE k >= '2017-01-01' AND k < '2018-01-01'),
        o AS (SELECT SUM(p) / 12 AS p FROM m WHERE k >= '2016-12-01' AND k < '2017-12-01')
        SELECT a.k, a.p / w.p - b.p / {} FROM m a JOIN m b ON b.k = a.k - INTERVAL 1 MONTH, w, o
        WHERE a.k >= '2018-01-01' AND a.k < '2018-07-01'""",
        "w.p", "o.p",
    ),
    Case(
        "change_leaves_the_same_day_out_of_both_periods",
        {"metrics": [{"id": "order_count", "calc": [CHANGE]}], "dimensions": [MONTH], "filters": [YEAR, {
            "kind": "dimension", "dimension": {"id": "purchase_date", "grain": "day"}, "op": "!=",
            "value": "2017-11-24",
        }]},
        """, m AS (SELECT mon AS k, COUNT(*) AS n, COUNT(*) FILTER (WHERE purchased_at::DATE <> '2017-11-24') AS kept
            FROM d GROUP BY 1)
        SELECT a.k, a.kept - COALESCE(b.{}, 0) FROM m a LEFT JOIN m b ON b.k = a.k - INTERVAL 1 MONTH
        WHERE a.k >= '2017-01-01' AND a.k < '2018-01-01'""",
        "kept", "n",
    ),
    Case(
        "change_compares_the_same_chosen_entities",
        {"metrics": [{"id": "product_amount", "calc": [{**CHANGE, "unit": "year", "output": "previous"}]}],
         "filters": [HALF, {"kind": "metric", "metric": "order_count", "per": "seller", "op": ">=", "value": 20,
                            "filters": [HALF]}]},
        f""", c AS (SELECT seller_id FROM i WHERE {{}} GROUP BY 1 HAVING COUNT(DISTINCT order_id) >= 20)
        SELECT SUM(price) FROM i JOIN c USING (seller_id) WHERE {IN_HALF_BEFORE}""",
        IN_HALF, IN_HALF_BEFORE,
    ),
    Case(
        "minus_after_share_subtracts_shares",
        {"metrics": [{"id": "product_amount", "calc": [SHARE, FREIGHT]}], "dimensions": [STATE], "filters": [HALF]},
        BY_STATE + " SELECT k, p / SUM(p) OVER () - {} FROM m", "f / SUM(f) OVER ()", "f",
    ),
    Case(
        "minus_after_running_total_subtracts_running_totals",
        {"metrics": [{"id": "product_amount", "calc": [RUNNING, FREIGHT]}], "dimensions": [MONTH]},
        BY_MONTH + """ SELECT s.k, SUM(p) OVER (ORDER BY s.k) - {} FROM (
            SELECT CAST(UNNEST(GENERATE_SERIES(MIN(k), MAX(k), INTERVAL 1 MONTH)) AS DATE) AS k FROM m
        ) AS s LEFT JOIN m ON s.k = m.k""",
        "SUM(f) OVER (ORDER BY s.k)", "f",
    ),
    Case(
        "minus_after_divide_divides_both_the_same_way",
        {"metrics": [{"id": "freight_amount", "calc": [
            {"type": "divide", "metric": "product_amount"}, {**FREIGHT, "split_by": {"customer_state": None}},
        ]}], "dimensions": [STATE], "filters": [HALF]},
        BY_STATE + " SELECT k, f / p - (SELECT SUM(f) FROM m) / {} FROM m", "(SELECT SUM(p) FROM m)", "p",
    ),
    Case(
        "absolute_gap_between_buying_and_selling_states",
        {"metrics": [{"id": "product_amount", "calc": [{
            "type": "minus", "metric": "product_amount", "split_by": {"customer_state": "seller_state"},
            "absolute": True,
        }]}], "dimensions": [STATE], "filters": [HALF]},
        BY_STATE + f""", s AS (SELECT seller_state AS k, SUM(price) AS p FROM i WHERE {IN_HALF} GROUP BY 1)
        SELECT COALESCE(m.k, s.k), {{}}(COALESCE(m.p, 0) - COALESCE(s.p, 0)) FROM m FULL JOIN s ON m.k = s.k""",
        "ABS", "",
    ),
    Case(
        "average_divided_by_the_average_of_other_rows",
        {"metrics": [{**FREIGHT_PER_ITEM, "name": "times", "filters": [SAME_STATE], "calc": [
            {"type": "divide", "metric": FREIGHT_PER_ITEM, "filters": [{**SAME_STATE, "value": False}]}
        ]}], "dimensions": [STATE]},
        """SELECT customer_state, AVG(freight_value) FILTER (customer_state = seller_state)
        / AVG(freight_value) FILTER ({}) FROM i GROUP BY 1""",
        "customer_state <> seller_state", "TRUE",
    ),
    Case(
        "amount_divided_by_the_median_and_the_largest",
        {"metrics": [
            {"id": "freight_amount", "name": aggregate, "calc": [
                {"type": "divide", "metric": {**FREIGHT_PER_ITEM, "aggregate": aggregate}}
            ]} for aggregate in ("median", "max")
        ], "dimensions": [STATE]},
        """SELECT customer_state, SUM(freight_value) / {}(freight_value), SUM(freight_value) / MAX(freight_value)
        FROM i GROUP BY 1""",
        "MEDIAN", "AVG",
    ),
]


def having(dimension: str, op: str, value: str | int | list[str | int] | None = None) -> dict[str, Any]:
    return {
        "metrics": [{"id": "order_count"}], "dimensions": [{"id": dimension}],
        "having": [{"dimension": dimension, "op": op, "value": value}],
    }


STATUS = "CASE WHEN late IS NULL THEN '배송일 미기록' WHEN late THEN '{}' ELSE '{}' END"
SCORES = "SELECT review_score, COUNT(*) FROM d WHERE {} GROUP BY 1"
STATUSES = """SELECT CASE WHEN late THEN '지연' WHEN NOT late THEN '정시 도착' ELSE '배송일 미기록' END, COUNT(*)
FROM d WHERE {} GROUP BY 1"""
HAVING_CASES = [
    Case("empty_score_is_left_out", having("review_score", "is_not_null"), SCORES,
         "review_score IS NOT NULL", "TRUE"),
    Case("empty_status_is_left_out", having("late_delivery_status", "is_not_null"), STATUSES,
         "late IS NOT NULL", "TRUE"),
    Case("status_is_matched_by_its_meaning", having("late_delivery_status", "=", True), STATUSES,
         "late", "NOT late"),
    Case("empty_status_differs_from_late", having("late_delivery_status", "!=", True), STATUSES,
         "late IS DISTINCT FROM TRUE", "NOT late"),
    Case(
        "name_of_a_state_that_does_not_occur_matches_no_row",
        {**having("product_weight", "!=", "상품 없는 주문"), "metrics": [{"id": "order_item_count"}]},
        """SELECT product_weight_g, COUNT(*) FROM i JOIN silver.products USING (product_id)
        WHERE {} GROUP BY 1""",
        "TRUE", "product_weight_g IS NOT NULL",
    ),
    Case(
        "filter_leaves_out_empty_scores",
        {"metrics": [{"id": "order_count"}], "dimensions": [STATE],
         "filters": [{"kind": "dimension", "dimension": {"id": "review_score"}, "op": "is_not_null"}]},
        "SELECT customer_state, COUNT(*) FROM d WHERE {} GROUP BY 1", "review_score IS NOT NULL", "TRUE",
    ),
    Case("empty_score_differs_from_five", having("review_score", "!=", 5), SCORES,
         "review_score IS DISTINCT FROM 5", "review_score <> 5"),
    Case("empty_score_is_kept_by_its_name", having("review_score", "in", [5, "리뷰 없음"]), SCORES,
         "review_score = 5 OR review_score IS NULL", "review_score = 5"),
    Case("empty_status_is_null", having("late_delivery_status", "is_null"),
         "SELECT '배송일 미기록', COUNT(*) FROM d WHERE {}", "late IS NULL", "late IS NOT NULL"),
    Case(
        "calculation_sees_the_rows_that_having_drops",
        {"metrics": [{"id": "order_count", "calc": [RUNNING]}], "dimensions": [MONTH], "filters": [YEAR],
         "having": [{"dimension": "purchase_date", "op": ">=", "value": "2017-07-01"}]},
        """, m AS (SELECT mon, COUNT(*) AS n FROM d GROUP BY 1)
        SELECT a.mon, (SELECT SUM(b.n) FROM m b WHERE b.mon <= a.mon AND b.mon >= '{}') FROM m a
        WHERE a.mon >= '2017-07-01' AND a.mon < '2018-01-01'""",
        "2017-01-01", "2017-07-01",
    ),
]

TOTAL_CASES = [
    Case(
        "total_of_all_counts_again",
        {"metrics": [
            {"id": "customer_count"},
            {"id": "customer_count", "name": "part", "calc": [SHARE]},
            {"id": "customer_count", "name": "running", "calc": [RUNNING]},
            {"id": "order_count", "name": "each_one", "calc": [{"type": "divide", "metric": "customer_count"}]},
        ], "dimensions": [MONTH], "filters": [YEAR], "totals": "all"},
        f""", y AS (SELECT * FROM d WHERE {IN_YEAR}), t AS (SELECT COUNT(DISTINCT customer_unique_id) AS n FROM y),
        m AS (SELECT mon, COUNT(DISTINCT customer_unique_id) AS c, COUNT(*) AS n FROM y GROUP BY 1)
        SELECT mon, c, c / (SELECT n FROM t), SUM(c) OVER (ORDER BY mon), n / c FROM m
        UNION ALL SELECT NULL, {{}}, 1, NULL, (SELECT COUNT(*) FROM y) / (SELECT n FROM t)""",
        "(SELECT n FROM t)", "(SELECT SUM(c) FROM m)",
    ),
    Case(
        "total_of_shown_adds_the_visible_rows",
        {"metrics": [{"id": "order_count"}, {"id": "order_count", "name": "running", "calc": [RUNNING]}],
         "dimensions": [MONTH], "filters": [YEAR], "totals": "shown",
         "order_by": [{"by": "order_count", "direction": "desc"}], "limit": {"n": 3}},
        f""", m AS (SELECT mon, COUNT(*) AS n FROM d WHERE {IN_YEAR} GROUP BY 1),
        r AS (SELECT mon, n, SUM(n) OVER (ORDER BY mon) AS s FROM m), top AS (FROM r ORDER BY n DESC LIMIT 3)
        SELECT * FROM top UNION ALL SELECT NULL, (SELECT SUM(n) FROM {{}}), NULL""",
        "top", "m",
    ),
    Case(
        "total_names_text_columns_and_leaves_dates_empty",
        {"metrics": [{"id": "order_count"}], "dimensions": [STATE, MONTH, per_seller("order_count", {"bins": [10]})],
         "filters": [HALF], "totals": "all"},
        f""", h AS (SELECT * FROM i WHERE {IN_HALF}),
        s AS (SELECT seller_id, COUNT(DISTINCT order_id) AS n FROM h GROUP BY 1)
        SELECT customer_state, mon, CASE WHEN n < 10 THEN '10 미만' ELSE '10 이상' END, COUNT(DISTINCT order_id)
        FROM h JOIN s USING (seller_id) GROUP BY 1, 2, 3
        UNION ALL SELECT '합계', NULL, {{}}, (SELECT COUNT(DISTINCT order_id) FROM h)""",
        "'합계'", "NULL",
    ),
]

WEEKDAY = {"id": "purchase_date", "grain": "day_of_week"}
HOUR = {"id": "purchase_date", "grain": "hour"}
DAILY = {"id": "order_count", "each": {"dimension": "purchase_date", "grain": "day", "stat": "avg"}}
MARCH = during("2018-03-01", "2018-04-01")
IN_MARCH = "purchased_at >= '2018-03-01' AND purchased_at < '2018-04-01'"
WEEKDAY_NAME = "['월요일', '화요일', '수요일', '목요일', '금요일', '토요일', '일요일'][{}]"
LAST_WEEKS = {"kind": "time_range", "dimension": "purchase_date", "last": {"n": 8, "unit": "week"}}
TIME_CASES = [
    Case(
        "last_weeks_begin_on_the_monday_seven_weeks_before_the_week_of_the_reference_date",
        {"metrics": [{"id": "order_count"}], "dimensions": [{"id": "purchase_date", "grain": "week"}],
         "filters": [LAST_WEEKS]},
        """SELECT DATE_TRUNC('week', purchased_at), COUNT(*) FROM d
        WHERE purchased_at >= DATE '{}' AND purchased_at < DATE '2018-09-01' GROUP BY 1""",
        "2018-07-09", "2018-07-07",
    ),
    Case(
        "weekday_is_shown_by_its_name",
        {"metrics": [{"id": "order_count"}], "dimensions": [WEEKDAY], "totals": "all"},
        f"SELECT {WEEKDAY_NAME}, COUNT(*) FROM d GROUP BY 1 UNION ALL SELECT '합계', COUNT(*) FROM d",
        "ISODOW(purchased_at)", "DAYOFWEEK(purchased_at) + 1",
    ),
    Case(
        "weekday_condition_counts_from_monday",
        {"metrics": [{"id": "order_count"}], "dimensions": [STATE],
         "filters": [{"kind": "dimension", "dimension": WEEKDAY, "op": "in", "value": [6, 7]}]},
        "SELECT customer_state, COUNT(*) FROM d WHERE {} IN (6, 7) GROUP BY 1",
        "ISODOW(purchased_at)", "DAYOFWEEK(purchased_at) + 1",
    ),
    *(
        Case(
            f"weekday_of_the_result_is_compared_by_its_number_{name}",
            {"metrics": [{"id": "order_count"}], "dimensions": [WEEKDAY],
             "having": [{"dimension": "purchase_date", "op": op, "value": value}]},
            f"SELECT {WEEKDAY_NAME.format('ISODOW(purchased_at)')}, COUNT(*) FROM d WHERE {{}} GROUP BY 1",
            f"ISODOW(purchased_at) {where}", f"DAYOFWEEK(purchased_at) + 1 {where}",
        )
        for name, op, value, where in [("from", ">=", 6, ">= 6"), ("equal", "=", 7, "= 7"), ("except", "!=", 1, "<> 1")]
    ),
    Case(
        "each_weekday_counts_its_own_days",
        {"metrics": [DAILY], "dimensions": [WEEKDAY], "filters": [MARCH, IN_RR]},
        f"""SELECT {WEEKDAY_NAME.format('ISODOW(purchased_at)')}, COUNT(*) / {{}}
        FROM d WHERE {IN_MARCH} AND customer_state = 'RR' GROUP BY 1, ISODOW(purchased_at)""",
        "IF(ISODOW(purchased_at) IN (4, 5, 6), 5, 4)", "COUNT(DISTINCT CAST(purchased_at AS DATE))",
    ),
    Case(
        "days_are_counted_whatever_hours_are_picked",
        {"metrics": [DAILY], "filters": [
            MARCH, {"kind": "dimension", "dimension": HOUR, "op": "<", "value": 6}, IN_RR,
        ]},
        f"SELECT COUNT(*) / {{}} FROM d WHERE {IN_MARCH} AND HOUR(purchased_at) < 6 AND customer_state = 'RR'",
        "31", "COUNT(DISTINCT CAST(purchased_at AS DATE))",
    ),
]

PAIR_ROWS = """
SELECT v.a, v.b, {} FROM d JOIN (
    SELECT DISTINCT x.order_id, x.{c} AS a, y.{c} AS b
    FROM lines x JOIN lines y ON x.order_id = y.order_id AND x.{c} {{}} y.{c}
) v USING (order_id)"""
LINES = """, lines AS (
    SELECT order_id, product_id, seller_id, COALESCE(product_category_name_english, {}) AS category
    FROM silver.order_items JOIN gold.dim_products USING (product_id))"""
BY_CATEGORY = {"pair": "product_category", "name": "category"}
DEAR = {"kind": "dimension", "dimension": {"id": "item_price"}, "op": ">=", "value": 100}
PAIR_CASES = [
    *(
        Case(
            f"pairs_of_{pair}",
            {"metrics": [{"id": "order_count"}], "dimensions": [{"pair": pair, "name": "sold"}]},
            LINES.format("NULL") + PAIR_ROWS.format("COUNT(*)", c=column) + " GROUP BY 1, 2", "<", "<=",
        )
        for pair, column in [("product_category", "category"), ("product", "product_id"), ("seller", "seller_id")]
    ),
    Case(
        "products_without_a_category_are_left_out",
        {"metrics": [{"id": "order_count"}], "dimensions": [BY_CATEGORY]},
        LINES + PAIR_ROWS.format("COUNT(*)", c="category").replace("{}", "<") + " GROUP BY 1, 2", "NULL", "'없음'",
    ),
    Case(
        "each_order_counts_once_in_an_average",
        {"metrics": [{"id": "average_review_score"}, {"id": "customer_count"}], "dimensions": [BY_CATEGORY, STATE],
         "having": [{"metric": "order_count", "op": ">=", "value": 5}]},
        LINES.format("NULL") + """, pairs AS (
            SELECT {} x.order_id, x.category AS a, y.category AS b
            FROM lines x JOIN lines y ON x.order_id = y.order_id AND x.category < y.category)
        SELECT a, b, customer_state, AVG(review_score), COUNT(DISTINCT customer_unique_id)
        FROM d JOIN pairs USING (order_id) GROUP BY 1, 2, 3 HAVING COUNT(DISTINCT order_id) >= 5""",
        "DISTINCT", "",
    ),
    Case(
        "customers_count_once_in_a_median",
        {"metrics": [{"id": "median_days_to_second_purchase"}], "dimensions": [BY_CATEGORY]},
        LINES.format("NULL") + """
        SELECT a, b, MEDIAN(gap) FROM (
            SELECT {} customer_unique_id, x.category AS a, y.category AS b,
                CAST(second_purchase_at AS DATE) - CAST(first_purchase_at AS DATE) AS gap
            FROM lines x JOIN lines y USING (order_id) JOIN d USING (order_id)
            JOIN gold.dim_customers c USING (customer_unique_id)
            WHERE x.category < y.category AND c.purchase_date_count >= 2)
        GROUP BY 1, 2""",
        "DISTINCT", "",
    ),
    Case(
        "pairs_are_made_of_every_item_of_the_chosen_orders",
        {"metrics": [{"id": "order_count"}], "dimensions": [BY_CATEGORY], "filters": [
            {"kind": "metric", "metric": "order_count", "per": "order", "op": ">=", "value": 1,
             "filters": [{"kind": "dimension", "dimension": {"id": "product_category"}, "op": "=",
                          "value": "furniture_decor"}]}]},
        LINES.format("NULL") + """
        SELECT x.category, y.category, COUNT(DISTINCT order_id)
        FROM lines x JOIN lines y USING (order_id) JOIN d USING (order_id)
        WHERE x.category < y.category AND {} GROUP BY 1, 2""",
        "order_id IN (SELECT order_id FROM lines WHERE category = 'furniture_decor')",
        "'furniture_decor' IN (x.category, y.category)",
    ),
    Case(
        "pairs_of_canceled_orders",
        {"metrics": [{"id": "order_count", "orders": "all"}], "dimensions": [BY_CATEGORY],
         "filters": [{"kind": "dimension", "dimension": {"id": "order_status"}, "op": "=", "value": "canceled"}]},
        LINES.format("NULL") + """
        SELECT x.category, y.category, COUNT(DISTINCT order_id)
        FROM lines x JOIN lines y USING (order_id) JOIN gold.fact_orders o USING (order_id)
        WHERE x.category < y.category AND o.order_status {} GROUP BY 1, 2""",
        "= 'canceled'", "= 'delivered'",
    ),
    Case(
        "share_of_orders_with_a_pair",
        {"metrics": [{"id": "order_count", "calc": [SHARE]}], "dimensions": [BY_CATEGORY]},
        LINES.format("NULL") + """, pairs AS (
            SELECT DISTINCT x.order_id, x.category AS a, y.category AS b
            FROM lines x JOIN lines y ON x.order_id = y.order_id AND x.category < y.category
            WHERE x.order_id IN (SELECT order_id FROM d))
        SELECT a, b, COUNT(*) / (SELECT COUNT({} order_id) FROM pairs) FROM pairs GROUP BY 1, 2""",
        "DISTINCT", "",
    ),
    Case(
        "a_condition_on_items_holds_for_both_sides",
        {"metrics": [{"id": "order_count"}, {"id": "order_count", "name": "part", "calc": [SHARE]}],
         "dimensions": [{"pair": "product", "name": "sold"}], "filters": [DEAR]},
        """, pairs AS (
            SELECT DISTINCT x.order_id, x.product_id AS a, y.product_id AS b
            FROM i x JOIN i y ON x.order_id = y.order_id AND x.product_id < y.product_id
            WHERE x.price >= 100 {} y.price >= 100)
        SELECT a, b, COUNT(*), COUNT(*) / (SELECT COUNT(DISTINCT order_id) FROM pairs) FROM pairs GROUP BY 1, 2""",
        "AND", "OR",
    ),
    Case(
        "both_sides_come_from_the_same_seller",
        {"metrics": [{"id": "order_count"}],
         "dimensions": [{"pair": "product", "same": ["seller"], "name": "sold"}]},
        """SELECT x.product_id, y.product_id, COUNT(DISTINCT x.order_id)
        FROM i x JOIN i y ON x.order_id = y.order_id AND x.product_id < y.product_id {} GROUP BY 1, 2""",
        "AND x.seller_id = y.seller_id", "",
    ),
]
TOP_MONTHS = {"order_by": [{"by": "n", "direction": "desc"}], "limit": {"n": 3}}
HIDDEN_COUNT = {"id": "order_count", "name": "n", "hidden": True}
CHANGE_BY_MONTH = {"type": "change", "time_dimension": "purchase_date", "shift": 1, "unit": "month"}
HIDDEN_CASES = [
    Case(
        "hidden_metric_orders_rows_without_being_shown",
        {"metrics": [HIDDEN_COUNT, {"id": "customer_count"}], "dimensions": [MONTH], "filters": [YEAR], **TOP_MONTHS},
        f"""SELECT mon, COUNT(DISTINCT customer_unique_id) FROM d WHERE {IN_YEAR}
        GROUP BY 1 ORDER BY {{}} DESC LIMIT 3""",
        "COUNT(*)", "-COUNT(*)",
    ),
    Case(
        "total_adds_the_rows_a_hidden_metric_picked",
        {"metrics": [HIDDEN_COUNT, {"id": "freight_amount"}], "dimensions": [MONTH], "filters": [YEAR],
         "totals": "shown", **TOP_MONTHS},
        f""", m AS (SELECT mon, COUNT(DISTINCT order_id) AS n, SUM(freight_value) AS f
        FROM i WHERE {IN_YEAR} GROUP BY 1),
        top AS (FROM m ORDER BY n DESC LIMIT 3)
        SELECT mon, f FROM top UNION ALL SELECT NULL, (SELECT SUM(f) FROM {{}})""",
        "top", "m",
    ),
    Case(
        "hidden_average_can_pick_the_rows_a_total_adds",
        {"metrics": [{"id": "average_review_score", "hidden": True}, {"id": "order_count"}], "dimensions": [STATE],
         "totals": "shown", "order_by": [{"by": "average_review_score", "direction": "desc"}], "limit": {"n": 5}},
        """, s AS (SELECT customer_state, COUNT(*) AS n, AVG(review_score) AS score FROM d GROUP BY 1),
        top AS (FROM s ORDER BY score DESC, customer_state LIMIT 5)
        SELECT customer_state, n FROM top UNION ALL SELECT '합계', (SELECT SUM(n) FROM {})""",
        "top", "s",
    ),
    Case(
        "hidden_change_picks_rows_without_being_shown",
        {"metrics": [{"id": "order_count"}, {"id": "order_count", "name": "growth", "hidden": True, "calc": [
            {**CHANGE_BY_MONTH, "output": "difference"}]}],
         "dimensions": [MONTH], "filters": [YEAR], "having": [{"column": "growth", "op": ">", "value": 0}]},
        f""", m AS (SELECT mon, COUNT(*) AS n FROM d GROUP BY 1),
        r AS (SELECT mon, n, n - COALESCE((SELECT p.n FROM m p WHERE p.mon = m.mon - INTERVAL 1 MONTH), 0) AS g
        FROM m)
        SELECT mon, n FROM r WHERE {IN_YEAR.replace("purchased_at", "mon")} AND {{}}""",
        "g > 0", "TRUE",
    ),
]
BUSY = {"kind": "metric", "per": "seller", "metric": "order_count", "filters": [YEAR], "op": ">=", "value": 50}
SELLERS_IN_YEAR = f""", s AS (
    SELECT seller_id, SUM(price) AS amount, COUNT(DISTINCT order_id) AS orders FROM i WHERE {IN_YEAR} GROUP BY 1)"""
FREIGHT_RANK = {"id": "freight_amount", "name": "place", "calc": [
    {"type": "divide", "metric": "order_count"}, {"type": "rank", "after_having": True}]}
TIERS = {"metric": "product_amount", "per": "seller", "top_percent": [5, 20], "filters": [YEAR], "name": "tier"}
SELLERS_BY_TIER = f"""WITH graded AS (
    SELECT seller_id, ROW_NUMBER() OVER (ORDER BY SUM(price) DESC, seller_id) AS n, COUNT(*) OVER () AS total
    FROM gold.fact_order_items WHERE order_status = 'delivered' AND {IN_YEAR} GROUP BY 1
), sold AS (
    SELECT DISTINCT seller_id FROM gold.fact_order_items
    WHERE order_status = 'delivered' AND purchased_at >= '2017-01-01' AND purchased_at < '2018-07-01'
)
SELECT CASE WHEN n IS NULL THEN 4 WHEN n <= CEIL(total * 0.05) THEN 1 WHEN n <= CEIL(total * 0.2) THEN 2 ELSE 3 END,
    COUNT(*) FROM sold LEFT JOIN graded USING (seller_id) GROUP BY 1 ORDER BY 1"""


class TierCase(NamedTuple):
    change: dict[str, Any]
    places: list[int]


@pytest.mark.parametrize("case", [
    TierCase({"order_by": [{"by": "tier"}]}, [1, 2, 3, 4]),
    TierCase({"order_by": [{"by": "tier", "direction": "desc"}]}, [3, 2, 1, 4]),
    TierCase({"having": [{"dimension": "tier", "op": "=", "value": "상위 5~20%"}]}, [2]),
], ids=["largest_first", "smallest_first", "one_tier"])
def test_tiers_are_sorted_by_size_and_keep_sellers_without_the_value(
    case: TierCase, con: duckdb.DuckDBPyConnection
) -> None:
    names = ["상위 5%", "상위 5~20%", "나머지", "값 없음"]
    counts = dict(con.execute(SELLERS_BY_TIER).fetchall())
    raw = {"metrics": [{"id": "seller_count"}], "dimensions": [TIERS],
           "filters": [during("2017-01-01", "2018-07-01")], **case.change}
    compiled = compile_ir(IR.model_validate(raw), ONTOLOGY)
    rows = compiled.shown(con.execute(compiled.sql()).fetchall())[1]
    label = compiled.null_labels.get("tier")
    assert [(tier or label, n) for tier, n in rows] == [(names[place - 1], counts[place]) for place in case.places]


CHOSEN_CASES = [
    Case(
        "tiers_of_different_sizes_round_up",
        {"metrics": [{"id": "seller_count"}], "filters": [YEAR],
         "dimensions": [per_seller("product_amount", {"top_percent": [5, 20], "filters": [YEAR]})]},
        SELLERS_IN_YEAR + """, r AS (
            SELECT ROW_NUMBER() OVER (ORDER BY amount DESC, seller_id) AS n, COUNT(*) OVER () AS total FROM s)
        SELECT CASE WHEN n <= {0}(total * 0.05) THEN '상위 5%' WHEN n <= {0}(total * 0.2) THEN '상위 5~20%'
            ELSE '나머지' END, COUNT(*) FROM r GROUP BY 1""",
        "CEIL", "FLOOR",
    ),
    Case(
        "grades_among_chosen_sellers",
        {"metrics": [{"id": "seller_count"}], "filters": [YEAR],
         "dimensions": [per_seller("product_amount", {"ntile": 4, "filters": [YEAR, BUSY]})]},
        SELLERS_IN_YEAR + """, r AS (
            SELECT orders, NTILE(4) OVER (ORDER BY amount DESC, seller_id) AS grade FROM s WHERE {})
        SELECT grade, COUNT(*) FROM r WHERE orders >= 50 GROUP BY 1""",
        "orders >= 50", "TRUE",
    ),
    Case(
        "rank_of_a_ratio_among_rows_kept_by_having",
        {"metrics": [FREIGHT_RANK], "dimensions": [STATE], "filters": [YEAR],
         "having": [{"metric": "order_count", "op": ">=", "value": 1000}]},
        f""", m AS (
            SELECT customer_state AS s, SUM(freight_value) / COUNT(DISTINCT order_id) AS f,
                COUNT(DISTINCT order_id) AS n FROM i WHERE {IN_YEAR} GROUP BY 1),
        r AS (SELECT s, n, RANK() OVER (ORDER BY f DESC) AS place FROM m WHERE {{}})
        SELECT s, place FROM r WHERE n >= 1000""",
        "n >= 1000", "TRUE",
    ),
    Case(
        "product_attribute_averaged_over_orders_of_every_status",
        {"metrics": [{"aggregate": "avg", "of": {"id": "product_photo_count"}, "per": "product", "orders": "all",
                      "name": "photos"}], "filters": [HALF]},
        f"""SELECT AVG(product_photos_qty) FROM gold.dim_products WHERE product_id IN (
            SELECT product_id FROM gold.fact_order_items WHERE {IN_HALF} AND {{}})""",
        "TRUE", "order_status = 'delivered'",
    ),
]
HOURS = {"aggregate": "avg", "per": "order", "of": {
    "elapsed": {"start": "carrier_date", "end": "delivered_date", "unit": "hour"}}}
ROW_CATEGORY = """, c AS (
    SELECT i.*, COALESCE(p.product_category_name_english, '-') AS category
    FROM i JOIN gold.dim_products p USING (product_id))"""
EVERY_ORDER_CATEGORY = """, m AS (
    SELECT IF(i.order_id IS NULL, '상품 없는 주문', COALESCE(p.product_category_name_english, '카테고리 없음')) AS c,
        COUNT(DISTINCT order_id) AS n
    FROM silver.orders LEFT JOIN silver.order_items i USING (order_id)
    LEFT JOIN gold.dim_products p ON p.product_id = i.product_id GROUP BY 1)
"""
BY_VALUE_CASES = [
    Case(
        "customers_of_states_chosen_by_amount",
        {"metrics": [{"id": "customer_count"}], "filters": [
            {"kind": "metric", "metric": "product_amount", "per": "customer_state", "op": "<", "value": 100000}]},
        """SELECT COUNT(DISTINCT customer_unique_id) FROM d WHERE customer_state {} IN (
            SELECT customer_state FROM i GROUP BY 1 HAVING SUM(price) < 100000)""",
        "", "NOT",
    ),
    Case(
        "named_tiers_of_categories",
        {"metrics": [{"id": "product_amount"}], "dimensions": [
            {"metric": "product_amount", "per": "product_category", "top_percent": [10, 30], "name": "tier",
             "labels": ["주력", "보조", "기타"]}]},
        ROW_CATEGORY + """, m AS (
            SELECT category, SUM(price) AS v, ROW_NUMBER() OVER (ORDER BY SUM(price) DESC) AS k,
                COUNT(*) OVER () AS n FROM c GROUP BY 1)
        SELECT CASE WHEN k <= CEIL(n * 0.1) THEN '주력' WHEN k <= CEIL(n * {}) THEN '보조' ELSE '기타' END, SUM(v)
        FROM m GROUP BY 1""",
        "0.3", "0.2",
    ),
    Case(
        "city_is_chosen_together_with_its_state",
        {"metrics": [{"id": "order_count"}], "filters": [
            {"kind": "metric", "metric": "order_count", "per": "customer_city", "op": "between", "value": [20, 60]}]},
        """, k AS (SELECT customer_city AS city, {} AS state FROM d GROUP BY ALL HAVING COUNT(*) BETWEEN 20 AND 60)
        SELECT COUNT(*) FROM d WHERE (customer_city, {}) IN (SELECT city, state FROM k)""".replace("{}", "{0}"),
        "customer_state", "'-'",
    ),
    Case(
        "categories_graded_by_ratio_keep_products_without_a_category",
        {"metrics": [{"id": "order_item_count"}], "filters": [YEAR], "dimensions": [
            {"metric": "freight_amount", "divide": {"metric": "product_amount"}, "per": "product_category", "ntile": 3,
             "filters": [YEAR], "name": "grade"}]},
        ROW_CATEGORY + f""", m AS (
            SELECT category, NTILE(3) OVER (ORDER BY SUM(freight_value) / SUM(price) DESC) AS grade
            FROM c WHERE {IN_YEAR} AND {{}} GROUP BY 1)
        SELECT grade, COUNT(*) FROM c JOIN m USING (category) WHERE {IN_YEAR} GROUP BY 1""",
        "TRUE", "category <> '-'",
    ),
    Case(
        "orders_without_products_are_not_graded_as_a_category",
        {"metrics": [{"id": "order_count", "orders": "all"}], "dimensions": [
            {"metric": "order_count", "orders": "all", "per": "product_category", "ntile": 20, "name": "grade"}]},
        """, k AS (
            SELECT order_id, IF(i.order_id IS NULL, {}, COALESCE(p.product_category_name_english, '-')) AS category
            FROM silver.orders LEFT JOIN silver.order_items i USING (order_id)
            LEFT JOIN gold.dim_products p ON p.product_id = i.product_id),
        g AS (
            SELECT category, NTILE(20) OVER (ORDER BY COUNT(DISTINCT order_id) DESC, category) AS grade
            FROM k WHERE category IS NOT NULL GROUP BY 1)
        SELECT grade, COUNT(DISTINCT order_id) FROM k LEFT JOIN g USING (category) GROUP BY 1""",
        "NULL", "'-'",
    ),
    Case(
        "orders_without_products_get_no_rank",
        {"metrics": [{"id": "order_count", "orders": "all"}, {"id": "order_count", "orders": "all", "name": "place",
                     "calc": [{"type": "rank"}]}], "dimensions": [{"id": "product_category"}]},
        EVERY_ORDER_CATEGORY + """
        SELECT c, n, IF(c = '상품 없는 주문', NULL, RANK() OVER (PARTITION BY {} ORDER BY n DESC)) FROM m""",
        "c = '상품 없는 주문'", "TRUE",
    ),
    Case(
        "largest_categories_leave_out_orders_without_products",
        {"metrics": [{"id": "order_count", "orders": "all"}], "dimensions": [{"id": "product_category"}],
         "order_by": [{"by": "order_count", "direction": "desc"}], "limit": {"n": 25}},
        EVERY_ORDER_CATEGORY + "SELECT c, n FROM m WHERE {} ORDER BY n DESC LIMIT 25",
        "c <> '상품 없는 주문'", "TRUE",
    ),
    Case(
        "rows_kept_by_having_leave_out_orders_without_products",
        {"metrics": [{"id": "order_count", "orders": "all"}], "dimensions": [{"id": "product_category"}],
         "having": [{"metric": "order_count", "orders": "all", "op": ">", "value": 500}]},
        EVERY_ORDER_CATEGORY + "SELECT c, n FROM m WHERE n > 500 AND {}",
        "c <> '상품 없는 주문'", "TRUE",
    ),
    Case(
        "excluding_one_category_still_leaves_out_orders_without_products",
        {"metrics": [{"id": "order_count", "orders": "all"}], "dimensions": [{"id": "product_category"}],
         "having": [{"dimension": "product_category", "op": "!=", "value": "bed_bath_table"}],
         "order_by": [{"by": "order_count", "direction": "desc"}], "limit": {"n": 25}},
        EVERY_ORDER_CATEGORY + "SELECT c, n FROM m WHERE c <> 'bed_bath_table' AND {} ORDER BY n DESC LIMIT 25",
        "c <> '상품 없는 주문'", "TRUE",
    ),
    Case(
        "orders_without_products_asked_by_name_are_kept",
        {"metrics": [{"id": "order_count", "orders": "all"}], "dimensions": [{"id": "product_category"}],
         "filters": [{"kind": "dimension", "dimension": {"id": "product_category"}, "op": "in",
                      "value": ["toys", "상품 없는 주문"]}],
         "order_by": [{"by": "order_count", "direction": "desc"}], "limit": {"n": 5}},
        EVERY_ORDER_CATEGORY + "SELECT c, n FROM m WHERE c IN ('toys', {})",
        "'상품 없는 주문'", "'없음'",
    ),
    Case(
        "orders_without_reviews_are_one_value_of_the_order",
        {"metrics": [{"id": "order_count", "orders": "all"}], "dimensions": [{"id": "review_score"}],
         "having": [{"metric": "order_count", "orders": "all", "op": ">", "value": 500}]},
        """SELECT review_score, COUNT(*) FROM gold.fact_orders GROUP BY 1 HAVING COUNT(*) > 500 AND {}""",
        "TRUE", "review_score IS NOT NULL",
    ),
    Case(
        "months_without_orders_stay_when_choosing_in_each_month",
        {"metrics": [{"id": "order_count", "orders": "all"}],
         "dimensions": [{"id": "purchase_date", "grain": "month"}, {"id": "payment_installments"}],
         "order_by": [{"by": "order_count", "direction": "desc"}], "limit": {"n": 1, "per": ["purchase_date"]}},
        """
        , n AS (SELECT DATE_TRUNC('month', purchased_at)::DATE AS m, payment_installments AS i,
                    COUNT(DISTINCT order_id) AS n
                FROM silver.orders JOIN silver.order_payments USING (order_id) GROUP BY ALL),
        months AS (SELECT UNNEST(GENERATE_SERIES(MIN(m), MAX(m), INTERVAL 1 MONTH))::DATE AS m FROM n)
        SELECT m, i, COALESCE(n, 0) FROM months LEFT JOIN n USING (m) WHERE {}
        QUALIFY ROW_NUMBER() OVER (PARTITION BY m ORDER BY n DESC, i) = 1""",
        "TRUE", "i IS NOT NULL",
    ),
    Case(
        "orders_without_products_asked_by_name_are_ranked",
        {"metrics": [{"id": "order_count", "orders": "all", "name": "place", "calc": [{"type": "rank"}]}],
         "dimensions": [{"id": "product_category"}],
         "having": [{"dimension": "product_category", "op": "in", "value": ["toys", "상품 없는 주문"]}]},
        EVERY_ORDER_CATEGORY + """
        SELECT c, RANK() OVER (ORDER BY n DESC) FROM m WHERE {} QUALIFY c IN ('toys', '상품 없는 주문')""",
        "TRUE", "c <> '상품 없는 주문'",
    ),
    Case(
        "asked_by_name_in_a_renamed_dimension",
        {"metrics": [{"id": "order_count", "orders": "all"}],
         "dimensions": [{"id": "product_category", "name": "category"}],
         "filters": [{"kind": "dimension", "dimension": {"id": "product_category"}, "op": "in",
                      "value": ["toys", "상품 없는 주문"]}],
         "order_by": [{"by": "order_count", "direction": "desc"}], "limit": {"n": 5}},
        EVERY_ORDER_CATEGORY + "SELECT c, n FROM m WHERE c IN ('toys', {})",
        "'상품 없는 주문'", "'없음'",
    ),
    Case(
        "asked_by_name_in_the_filters_of_a_metric",
        {"metrics": [{"id": "order_count", "orders": "all",
                      "filters": [{"kind": "dimension", "dimension": {"id": "product_category"}, "op": "in",
                      "value": ["toys", "상품 없는 주문"]}]}],
         "dimensions": [{"id": "product_category"}],
         "order_by": [{"by": "order_count", "direction": "desc"}], "limit": {"n": 5}},
        EVERY_ORDER_CATEGORY + "SELECT c, n FROM m WHERE c IN ('toys', {})",
        "'상품 없는 주문'", "'없음'",
    ),
    Case(
        "asked_by_name_in_a_binned_dimension",
        {"metrics": [{"id": "order_count", "orders": "all"}],
         "dimensions": [{"id": "payment_installments", "bins": [2, 6]}],
         "filters": [{"kind": "dimension", "dimension": {"id": "payment_installments"}, "op": "=",
                      "value": "결제 기록 없음"}],
         "order_by": [{"by": "order_count", "direction": "desc"}], "limit": {"n": 5}},
        """SELECT '결제 기록 없음', COUNT(*) FROM silver.orders
        WHERE order_id {} IN (SELECT order_id FROM silver.order_payments)""",
        "NOT", "",
    ),
    Case(
        "asked_by_name_in_a_city_keeps_the_state_that_comes_with_it",
        {"metrics": [{"id": "order_count", "orders": "all"}], "dimensions": [{"id": "seller_city"}],
         "having": [{"dimension": "seller_city", "op": "in", "value": ["curitiba", "상품 없는 주문"]}],
         "order_by": [{"by": "order_count", "direction": "desc"}], "limit": {"n": 5}},
        """
        SELECT COALESCE(s.seller_city, '상품 없는 주문'), COALESCE(s.seller_state, '상품 없는 주문'),
            COUNT(DISTINCT order_id)
        FROM silver.orders LEFT JOIN silver.order_items i USING (order_id)
        LEFT JOIN gold.dim_sellers s USING (seller_id)
        WHERE (s.seller_id IS NULL AND {}) OR s.seller_city = 'curitiba' GROUP BY 1, 2""",
        "TRUE", "FALSE",
    ),
    Case(
        "empty_city_means_orders_without_products",
        {"metrics": [{"id": "order_count", "orders": "all"}], "dimensions": [{"id": "seller_city"}],
         "having": [{"dimension": "seller_city", "op": "is_null"}],
         "order_by": [{"by": "order_count", "direction": "desc"}], "limit": {"n": 5}},
        """SELECT '상품 없는 주문', '상품 없는 주문', COUNT(*) FROM silver.orders
        WHERE order_id NOT IN (SELECT order_id FROM silver.order_items) {}""",
        "", "AND order_status = 'delivered'",
    ),
    Case(
        "empty_category_does_not_mean_orders_without_products",
        {"metrics": [{"id": "order_count", "orders": "all"}], "dimensions": [{"id": "product_category"}],
         "having": [{"dimension": "product_category", "op": "is_null"}]},
        EVERY_ORDER_CATEGORY + "SELECT c, n FROM m WHERE c IN ('카테고리 없음', {})",
        "'없음'", "'상품 없는 주문'",
    ),
    Case(
        "spread_columns_of_orders_without_products_get_no_rank",
        {"metrics": [{"id": "order_count", "orders": "all", "name": "place",
                      "calc": [{"type": "rank", "within": ["customer_state"]}]}],
         "dimensions": [STATE, {"id": "product_category"}], "spread": {"dimension": "product_category"}},
        """
        , m AS (SELECT customer_state AS s, IF(i.order_id IS NULL, '상품 없는 주문',
                    COALESCE(p.product_category_name_english, '카테고리 없음')) AS c, COUNT(DISTINCT order_id) AS n
                FROM gold.fact_orders LEFT JOIN silver.order_items i USING (order_id)
                LEFT JOIN gold.dim_products p USING (product_id) GROUP BY 1, 2)
        SELECT s, c, IF(c = '상품 없는 주문', NULL, RANK() OVER (PARTITION BY s, {} ORDER BY n DESC)),
            DENSE_RANK() OVER (ORDER BY c) FROM m""",
        "c = '상품 없는 주문'", "TRUE",
    ),
    Case(
        "categories_chosen_by_count_leave_out_orders_without_products",
        {"metrics": [{"id": "order_count", "orders": "all"}], "dimensions": [{"id": "product_category"}], "filters": [
            {"kind": "metric", "metric": "order_count", "orders": "all", "per": "product_category", "op": "<",
             "value": 1000}]},
        """, k AS (
            SELECT order_id, IF(i.order_id IS NULL, {}, COALESCE(p.product_category_name_english, '카테고리 없음')) AS c
            FROM silver.orders LEFT JOIN silver.order_items i USING (order_id)
            LEFT JOIN gold.dim_products p ON p.product_id = i.product_id)
        SELECT c, COUNT(DISTINCT order_id) AS n FROM k WHERE c IS NOT NULL GROUP BY 1 HAVING n < 1000""",
        "NULL", "'상품 없는 주문'",
    ),
    Case(
        "sellers_graded_from_the_shortest_average_hours",
        {"metrics": [{"id": "order_item_count"}], "filters": [HALF], "dimensions": [
            {"metric": HOURS, "per": "seller", "ntile": 4, "smallest_first": True, "filters": [HALF],
             "name": "grade"}]},
        f""", o AS (SELECT DISTINCT seller_id, order_id, handed_to_carrier_at AS a, delivered_at AS b
            FROM i WHERE {IN_HALF}),
        s AS (SELECT seller_id, AVG({{}}) AS spent FROM o GROUP BY 1),
        g AS (SELECT seller_id, NTILE(4) OVER (ORDER BY spent, seller_id) AS grade FROM s WHERE spent IS NOT NULL)
        SELECT grade, COUNT(*) FROM i LEFT JOIN g USING (seller_id) WHERE {IN_HALF} GROUP BY 1""",
        "DATE_DIFF('second', a, b)", "DATE_DIFF('day', a, b)",
    ),
]
CASES = [*PAIR_CASES, *ENTITY_CASES, *SPLIT_CASES, *EACH_CASES, *CALC_CASES, *HAVING_CASES, *TOTAL_CASES, *TIME_CASES,
         *HIDDEN_CASES, *CHOSEN_CASES, *BY_VALUE_CASES]


@pytest.mark.parametrize("case", CASES, ids=[case.name for case in CASES])
def test_result_follows_the_rule(case: Case, con: duckdb.DuckDBPyConnection) -> None:
    result = compiled(case.ir)
    expected = con.sql(FACTS + case.sql.format(case.right)).fetchall()
    assert expected
    assert not same_result(expected, con.sql(FACTS + case.sql.format(case.wrong)).fetchall(), result.dimensions)
    assert same_result(expected, con.sql(result.sql()).fetchall(), result.dimensions)


class TieCase(NamedTuple):
    """`sql`의 `{}`에 `right`를 넣으면 기대하는 행과 순서, `wrong`을 넣으면 동점을 틀리게 놓은 것이다."""

    ir: dict[str, Any]
    sql: str
    right: str
    wrong: str


def by_order_count(
    dimensions: list[dict[str, Any]], direction: str, limit: dict[str, Any] | None = None
) -> dict[str, Any]:
    return {
        "metrics": [{"id": "order_count"}], "dimensions": dimensions,
        "order_by": [{"by": "order_count", "direction": direction}], "limit": limit,
    }


STATE_WEEKDAYS = f""", t AS (SELECT customer_state AS s, ISODOW(purchased_at) AS w, COUNT(*) AS n FROM d GROUP BY 1, 2)
SELECT s, {WEEKDAY_NAME.format('w')}, n FROM t """
PAIRS_BY_MONTH = LINES.format("NULL") + """, t AS (
    SELECT x.category AS a, y.category AS b, mon, COUNT(DISTINCT order_id) AS n
    FROM lines x JOIN lines y USING (order_id) JOIN d USING (order_id) WHERE x.category < y.category GROUP BY 1, 2, 3)
"""
TIE_CASES = {
    "dimensions_in_the_order_of_the_ir": TieCase(
        by_order_count([STATE, WEEKDAY], "desc"), STATE_WEEKDAYS + "ORDER BY n DESC, {}", "s, w", "w, s",
    ),
    "weekday_first": TieCase(
        by_order_count([WEEKDAY, STATE], "desc"),
        STATE_WEEKDAYS.replace("SELECT s, ", "SELECT ").replace(", n FROM t", ", s, n FROM t") + "ORDER BY n DESC, {}",
        "w, s", "s, w",
    ),
    "rows_kept_by_the_limit": TieCase(
        by_order_count([STATE, WEEKDAY], "asc", limit={"n": 5}),
        STATE_WEEKDAYS + "ORDER BY n, {} LIMIT 5", "s, w", "s DESC, w DESC",
    ),
    "rows_kept_in_each_group": TieCase(
        by_order_count([STATE, WEEKDAY], "asc", limit={"n": 1, "per": ["customer_state"]}),
        STATE_WEEKDAYS + "QUALIFY ROW_NUMBER() OVER (PARTITION BY s ORDER BY n, {}) = 1 ORDER BY s", "w", "w DESC",
    ),
    "groups_of_weekdays_begin_on_monday": TieCase(
        by_order_count([WEEKDAY, STATE], "desc", limit={"n": 3, "per": ["purchase_date"]}),
        STATE_WEEKDAYS.replace("SELECT s, ", "SELECT ").replace(", n FROM t", ", s, n FROM t")
        + "QUALIFY ROW_NUMBER() OVER (PARTITION BY w ORDER BY n DESC, s) <= 3 ORDER BY {}, n DESC, s", "w", "1",
    ),
    "both_values_of_a_pair": TieCase(
        by_order_count([BY_CATEGORY], "desc", limit={"n": 30}),
        PAIRS_BY_MONTH + "SELECT a, b, SUM(n)::BIGINT AS s FROM t GROUP BY 1, 2 ORDER BY s DESC, {} LIMIT 30",
        "1, 2", "2, 1",
    ),
    "rows_kept_for_each_pair": TieCase(
        by_order_count([BY_CATEGORY, MONTH], "desc", limit={"n": 1, "per": ["category"]}),
        PAIRS_BY_MONTH + """SELECT a, b, mon, n FROM t
        QUALIFY ROW_NUMBER() OVER (PARTITION BY {} ORDER BY n DESC, a, b, mon) = 1 ORDER BY a, b""", "a, b", "a",
    ),
    "dimension_that_always_goes_together": TieCase(
        by_order_count([{"id": "customer_city"}], "asc", limit={"n": 50}),
        "SELECT customer_city, customer_state, COUNT(*) FROM d GROUP BY 1, 2 ORDER BY 3, {} LIMIT 50", "1, 2", "2, 1",
    ),
}


@pytest.mark.parametrize("case", TIE_CASES.values(), ids=TIE_CASES)
def test_rows_with_the_same_value_follow_the_dimensions(case: TieCase, con: duckdb.DuckDBPyConnection) -> None:
    expected = con.sql(FACTS + case.sql.format(case.right)).fetchall()
    assert expected != con.sql(FACTS + case.sql.format(case.wrong)).fetchall()
    assert con.sql(compiled(case.ir).sql()).fetchall() == expected


def test_weekdays_are_sorted_from_monday(con: duckdb.DuckDBPyConnection) -> None:
    result = compiled({
        "metrics": [{"id": "order_count"}], "dimensions": [WEEKDAY], "order_by": [{"by": "purchase_date"}],
    })
    names = [name for name, _ in con.sql(result.sql()).fetchall()]
    assert names == ["월요일", "화요일", "수요일", "목요일", "금요일", "토요일", "일요일"]


@pytest.mark.parametrize("totals", ["all", "shown"])
def test_total_row_comes_last_and_is_reported(totals: str, con: duckdb.DuckDBPyConnection) -> None:
    raw = {
        "metrics": [{"id": "order_count"}], "dimensions": [{"id": "review_score"}],
        "order_by": [{"by": "order_count", "direction": "desc"}],
    }
    assert not compiled(raw).has_total
    result = compiled({**raw, "totals": totals})
    *rows, total = con.sql(result.sql()).fetchall()
    assert result.has_total
    assert total == (None, sum(count for _, count in rows))
    assert [count for _, count in rows] == sorted((count for _, count in rows), reverse=True)


def test_empty_group_of_entities_is_named() -> None:
    raw = {"metrics": [{"id": "order_count"}], "dimensions": [per_seller("order_count", {"ntile": 4})]}
    assert compiled(raw).null_labels == {"group": "값 없음"}
    amount = {"metric": "product_amount", "per": "product", "orders": "all", "name": "amount"}
    raw = {"metrics": [{"id": "order_count", "orders": "all"}], "dimensions": [amount]}
    assert compiled(raw).null_labels == {"amount": "값 없음"}


def test_order_without_products_keeps_an_empty_count_with_its_name(con: duckdb.DuckDBPyConnection) -> None:
    result = compiled({"metrics": [{"id": "order_count", "orders": "all"}], "dimensions": [
        {"metric": "order_count", "per": "product", "orders": "all", "name": "times"}
    ]})
    ((expected,),) = con.execute(
        "SELECT COUNT(*) FROM silver.orders ANTI JOIN silver.order_items USING (order_id)"
    ).fetchall()
    counts = dict(con.sql(result.sql()).fetchall())
    assert result.null_labels == {"times": "상품 없는 주문"}
    assert counts[None] == expected and 0 not in counts


def counted(of: str, per: str) -> dict[str, Any]:
    return {"aggregate": "count_distinct", "of": {"id": of}, "per": per, "name": "value_count"}


def test_cities_with_the_same_name_in_two_states_are_counted_apart(con: duckdb.DuckDBPyConnection) -> None:
    cities = {(city, state) for city, state in con.execute(
        "SELECT c.customer_city, c.customer_state FROM silver.orders JOIN silver.customers c USING (customer_id)"
        " WHERE order_status = 'delivered'"
    ).fetchall()}
    assert con.sql(compiled({"metrics": [counted("customer_city", "order")]}).sql()).fetchall() == [(len(cities),)]
    assert len({city for city, _ in cities}) < len(cities)


def test_empty_values_are_not_counted_and_repeated_rows_count_once(con: duckdb.DuckDBPyConnection) -> None:
    rows = con.execute(
        "SELECT COALESCE(pay.payment_type, '결제 기록 없음'), p.product_category_name"
        " FROM silver.orders JOIN silver.order_items USING (order_id) JOIN silver.products p USING (product_id)"
        " LEFT JOIN silver.order_payments pay USING (order_id)"
        " WHERE order_status = 'delivered'"
    ).fetchall()
    found: dict[str, set[str | None]] = {}
    for payment, category in rows:
        found.setdefault(payment, set()).add(category)
    result = compiled({"metrics": [counted("product_category", "order_item")], "dimensions": [{"id": "payment_type"}]})
    assert dict(con.sql(result.sql()).fetchall()) == {name: len(values - {None}) for name, values in found.items()}
    assert any(None in values for values in found.values())


class EmptyCase(NamedTuple):
    label: str
    ir: dict[str, Any]
    per: str
    sql: str
    name: str = "value_count"
    before: str | None = None


EMPTY_ITEMS = (
    "SELECT COUNT(*) FROM silver.order_items JOIN silver.orders USING (order_id)"
    " JOIN silver.products USING (product_id) WHERE product_category_name IS NULL AND order_status = 'delivered'"
)
AND_IN_2017 = " AND purchased_at >= '2017-01-01' AND purchased_at < '2018-01-01'"
BY_ITEM = counted("product_category", "order_item")
OF_ITEMS = {"type": "divide", "metric": {key: value for key, value in BY_ITEM.items() if key != "name"}}
YEARLY = {**CHANGE, "unit": "year"}
EMPTY_CASES = [
    EmptyCase(
        "상품 전체", {"metrics": [counted("product_category", "product")]}, "product",
        "SELECT COUNT(*) FROM silver.products WHERE product_category_name IS NULL",
    ),
    EmptyCase("팔린 상품 항목", {"metrics": [BY_ITEM]}, "order_item", EMPTY_ITEMS),
    EmptyCase(
        "달마다 나눠도 전체에서 한 번",
        {
            "metrics": [BY_ITEM], "dimensions": [{"id": "purchase_date", "grain": "month"}],
            "filters": [during("2017-01-01", "2018-01-01")],
        },
        "order_item", EMPTY_ITEMS + AND_IN_2017,
    ),
    EmptyCase(
        "달마다 나눈 상품은 팔린 것만",
        {
            "metrics": [counted("product_category", "product")],
            "dimensions": [{"id": "purchase_date", "grain": "month"}],
        },
        "product", EMPTY_ITEMS.replace("COUNT(*)", "COUNT(DISTINCT product_id)"),
    ),
    EmptyCase(
        "나눌 가짓수", {"metrics": [{"id": "order_count", "calc": [OF_ITEMS]}]}, "order_item", EMPTY_ITEMS,
        name="product_category의 가짓수",
    ),
    EmptyCase(
        "통째로 옮긴 비교 기간",
        {"metrics": [{**BY_ITEM, "calc": [YEARLY]}], "filters": [HALF]},
        "order_item", f"{EMPTY_ITEMS} AND {IN_HALF}", before=f"{EMPTY_ITEMS} AND {IN_HALF_BEFORE}",
    ),
    EmptyCase(
        "달마다 앞 달과 비교하면 한 달 앞의 범위",
        {"metrics": [{**BY_ITEM, "calc": [CHANGE]}], "dimensions": [MONTH], "filters": [HALF]},
        "order_item", f"{EMPTY_ITEMS} AND {IN_HALF}",
        before=f"{EMPTY_ITEMS} AND purchased_at >= '2017-12-01' AND purchased_at < '2018-06-01'",
    ),
    EmptyCase(
        "기간을 걸지 않으면 비교 기간도 같은 범위라 한 번",
        {"metrics": [{**BY_ITEM, "calc": [CHANGE]}], "dimensions": [MONTH]}, "order_item", EMPTY_ITEMS,
    ),
    EmptyCase(
        "나눌 가짓수의 비교 기간",
        {"metrics": [{"id": "order_count", "name": "value_count", "calc": [OF_ITEMS, YEARLY]}], "filters": [HALF]},
        "order_item", f"{EMPTY_ITEMS} AND {IN_HALF}", name="product_category의 가짓수",
        before=f"{EMPTY_ITEMS} AND {IN_HALF_BEFORE}",
    ),
    EmptyCase(
        "비중의 분모와 합계 행은 다시 세지 않음",
        {"metrics": [{**BY_ITEM, "calc": [SHARE, YEARLY]}], "dimensions": [STATE], "filters": [HALF], "totals": "all"},
        "order_item", f"{EMPTY_ITEMS} AND {IN_HALF}", before=f"{EMPTY_ITEMS} AND {IN_HALF_BEFORE}",
    ),
    EmptyCase(
        "뺄 지표를 나눌 가짓수는 다시 세지 않음",
        {"metrics": [{"id": "product_amount", "name": "value_count", "calc": [
            OF_ITEMS, {**FREIGHT, "split_by": {"customer_state": None}},
        ]}], "dimensions": [STATE]},
        "order_item", EMPTY_ITEMS, name="product_category의 가짓수",
    ),
]


@pytest.mark.parametrize("case", EMPTY_CASES, ids=lambda case: case.label)
def test_entities_without_the_counted_value_are_reported(case: EmptyCase, con: duckdb.DuckDBPyConnection) -> None:
    found = compiled(case.ir).without_values
    queries = [case.sql] if case.before is None else [case.sql, case.before]
    expected = [con.execute(query).fetchall() for query in queries]
    assert [con.sql(empty.query.sql(dialect="duckdb")).fetchall() for empty in found] == expected
    assert [empty.change is not None for empty in found] == [False, True][: len(queries)]
    assert {(empty.name, empty.label, empty.per) for empty in found} == {(case.name, "카테고리 없음", case.per)}
    assert all(rows[0][0] > 0 for rows in expected)
    assert len({rows[0][0] for rows in expected}) == len(expected)


def test_counts_with_the_same_name_are_told_apart_by_their_column() -> None:
    found = compiled({"metrics": [
        {"id": "order_count", "calc": [OF_ITEMS]},
        {"id": "order_count", "name": "in_2017", "calc": [{**OF_ITEMS, "filters": [YEAR]}], "filters": [YEAR]},
    ]}).without_values
    assert [empty.column for empty in found] == ["order_count", "in_2017"]


def test_values_that_are_never_empty_are_not_reported() -> None:
    assert compiled({"metrics": [counted("customer_city", "order")]}).without_values == []


ALL_ORDERS = {"id": "order_count", "orders": "all"}
DELIVERED_ORDERS = {"id": "order_count", "name": "delivered"}
CANCELED = {"kind": "dimension", "dimension": {"id": "order_status"}, "op": "=", "value": "canceled"}
DELIVERED = {**CANCELED, "value": "delivered"}
IN_PROGRESS = {"kind": "segment", "rule": "in_progress"}
SOLD_A_LOT = {"kind": "metric", "metric": "order_item_count", "per": "product", "op": ">=", "value": 100}


class BasisCase(NamedTuple):
    metrics: list[dict[str, Any]]
    basis: list[str]
    dimensions: list[dict[str, Any]] = []


BASIS_CASES = {
    "several_metrics": BasisCase(
        [{"id": "customer_count"}, {"id": "average_order_value"}, {"id": "median_days_to_second_purchase"}],
        ["배송 완료 주문"],
    ),
    "every_status": BasisCase([ALL_ORDERS, {"id": "customer_count", "orders": "all"}], ["모든 상태의 주문"]),
    "both": BasisCase([ALL_ORDERS, DELIVERED_ORDERS], ["order_count: 모든 상태의 주문", "delivered: 배송 완료 주문"]),
    "minus_another_basis": BasisCase(
        [{**ALL_ORDERS, "calc": [{"type": "minus", "metric": "order_count"}]}],
        ["order_count: 모든 상태의 주문과 배송 완료 주문"],
    ),
    "cities_of_orders": BasisCase([counted("customer_city", "order")], ["배송 완료 주문"]),
    "products_in_the_catalog": BasisCase([{"id": "product_count"}], []),
    "catalog_beside_orders": BasisCase(
        [{"id": "product_count"}, {"id": "order_count"}], ["order_count: 배송 완료 주문"],
    ),
    "chosen_status": BasisCase([{**ALL_ORDERS, "filters": [CANCELED]}], ["조건으로 고른 상태의 주문"]),
    "chosen_rule": BasisCase([{**ALL_ORDERS, "filters": [IN_PROGRESS]}], ["조건으로 고른 상태의 주문"]),
    "chosen_status_is_delivered": BasisCase([{**ALL_ORDERS, "filters": [DELIVERED]}], ["배송 완료 주문"]),
    "share_of_a_status": BasisCase(
        [{**ALL_ORDERS, "filters": [CANCELED], "calc": [{"type": "divide", "metric": "order_count", "orders": "all"}]}],
        ["order_count: 조건으로 고른 상태의 주문과 모든 상태의 주문"],
    ),
    "value_computed_from_orders": BasisCase([
        {"aggregate": "avg", "of": {"id": "purchase_date_count"}, "per": "customer", "name": "purchase_dates"},
        {"aggregate": "avg", "of": {"id": "seller_longest_streak"}, "per": "seller", "name": "streak"},
    ], ["배송 완료 주문"]),
    "products_chosen_by_sales": BasisCase([{"id": "product_count", "filters": [SOLD_A_LOT]}], ["배송 완료 주문"]),
    "products_that_were_ordered": BasisCase([{"id": "product_count"}], ["배송 완료 주문"], [{"id": "customer_state"}]),
}


def test_order_count_says_it_counts_delivered_orders() -> None:
    result = compiled({"metrics": [{"id": "order_count"}]})
    assert (result.basis, result.notes) == (["배송 완료 주문"], [])


@pytest.mark.parametrize("case", BASIS_CASES.values(), ids=BASIS_CASES)
def test_result_tells_which_orders_were_counted(case: BasisCase) -> None:
    result = compiled({"metrics": case.metrics, "dimensions": case.dimensions})
    assert result.basis == case.basis


@pytest.mark.parametrize("dimension", [
    "customer_state", "first_purchase_date", "late_delivery_status", "payment_type", "product_category",
    "purchase_date", "review_record_score", "seller_state",
])
@pytest.mark.parametrize("metric", [
    {"id": "customer_count"}, {"id": "order_count"}, {"id": "seller_count"}, counted("customer_city", "order"),
], ids=["customer_count", "order_count", "seller_count", "city_count"])
def test_overlap_is_noted_when_rows_add_up_to_more_than_the_whole(
    metric: dict[str, Any], dimension: str, con: duckdb.DuckDBPyConnection
) -> None:
    by_year = {"grain": "year"} if dimension.endswith("_date") else {}
    whole = {"metrics": [metric]}
    rows = {**whole, "dimensions": [{"id": dimension, **by_year}]}
    ((total,),) = con.sql(compiled(whole).sql()).fetchall()
    result = compiled(rows)
    added = sum(count for _, count in con.sql(result.sql()).fetchall())
    assert not compiled(whole).notes
    assert bool(result.notes) == (added > total)


class NoteCase(NamedTuple):
    metric: dict[str, Any]
    dimension: dict[str, Any]
    noted: bool


BY_ORDERS = {"metric": "order_count", "per": "customer", "name": "group"}
NOTE_CASES = {
    "share": NoteCase({"id": "order_count", "calc": [SHARE]}, {"id": "product_category"}, True),
    "divide": NoteCase(
        {"id": "order_count", "calc": [{"type": "divide", "metric": "seller_count"}]}, {"id": "product_category"}, False
    ),
    "amount": NoteCase({"id": "product_amount"}, {"id": "product_category"}, False),
    "own_entity": NoteCase({"id": "customer_count"}, BY_ORDERS, False),
    "other_entity": NoteCase({"id": "seller_count"}, BY_ORDERS, True),
    "orders_of_a_pair": NoteCase({"id": "order_count"}, BY_CATEGORY, True),
    "average_of_a_pair": NoteCase({"id": "average_review_score"}, BY_CATEGORY, False),
    "review_of_two_orders": NoteCase({"id": "review_count"}, {"id": "late_delivery_status"}, True),
    "review_of_one_score": NoteCase({"id": "review_count"}, {"id": "review_record_score"}, False),
    "split": NoteCase(
        {"id": "order_count", "split_by": {"customer_state": "seller_state"}, "name": "sold"}, STATE, True
    ),
}


@pytest.mark.parametrize("case", NOTE_CASES.values(), ids=NOTE_CASES)
def test_only_columns_that_count_are_noted(case: NoteCase) -> None:
    plain = {"id": "average_review_score", "name": "plain"}
    result = compiled({"metrics": [plain, case.metric], "dimensions": [case.dimension]})
    assert bool(result.notes) == case.noted


def test_a_review_has_one_score(con: duckdb.DuckDBPyConnection) -> None:
    """점수로 나눈 리뷰 수에 합계 안내가 없는 근거다."""
    query = "SELECT review_id FROM silver.order_reviews GROUP BY 1 HAVING COUNT(DISTINCT review_score) > 1"
    assert not con.sql(query).fetchall()


class MonthEndCase(NamedTuple):
    grain: str | None
    unit: str
    period: dict[str, Any] | None
    noted: bool


MONTH_END_CASES = {
    "range_ends_on_a_day_that_february_lacks": MonthEndCase(None, "month", during("2018-03-01", "2018-03-31"), True),
    "range_starts_on_a_day_that_february_lacks": MonthEndCase(None, "month", during("2018-03-30", "2018-04-10"), True),
    "whole_month": MonthEndCase(None, "month", during("2018-03-01", "2018-04-01"), False),
    "range_in_february": MonthEndCase(None, "month", during("2018-03-01", "2018-03-20"), False),
    "march_has_days_that_february_lacks": MonthEndCase("day", "month", during("2018-03-01", "2018-04-01"), True),
    "every_day_is_in_february": MonthEndCase("day", "month", during("2018-03-01", "2018-03-29"), False),
    "leap_day": MonthEndCase("day", "year", during("2016-02-01", "2016-03-01"), True),
    "no_leap_day": MonthEndCase("day", "year", YEAR, False),
    "november_to_august": MonthEndCase("day", "quarter", during("2017-11-01", "2017-12-01"), False),
    "may_to_february": MonthEndCase("day", "quarter", during("2018-05-01", "2018-06-01"), True),
    "no_period": MonthEndCase("day", "month", None, True),
    "week_before": MonthEndCase("day", "week", during("2018-03-01", "2018-04-01"), False),
    "months": MonthEndCase("month", "month", during("2018-03-01", "2018-04-01"), False),
}


@pytest.mark.parametrize("case", MONTH_END_CASES.values(), ids=MONTH_END_CASES)
def test_comparison_with_the_last_day_is_noted(case: MonthEndCase) -> None:
    result = compiled({
        "metrics": [{"id": "order_count", "calc": [{**CHANGE, "unit": case.unit}]}],
        "dimensions": [{"id": "purchase_date", "grain": case.grain}] if case.grain else [],
        "filters": [case.period] if case.period else [],
    })
    expected = ["비교할 달에 같은 날이 없으면 그 달의 말일과 비교했다."] if case.noted else []
    assert result.notes == expected


class WeekCase(NamedTuple):
    query: dict[str, Any]
    filters: list[dict[str, Any]]
    notes: list[str]


ORDERS = {"id": "order_count"}
BY_WEEK = {"metrics": [ORDERS], "dimensions": [{"id": "purchase_date", "grain": "week"}]}
WEEKLY = {"metrics": [{**ORDERS, "each": {"dimension": "purchase_date", "grain": "week", "stat": "avg"}}]}
CUT_LAST_WEEK = "2018-08-27에 시작하는 주는 2018-08-31까지의 값이라 한 주가 다 차지 않았다."


def month_is(op: str, value: str | list[str]) -> dict[str, Any]:
    return {"kind": "dimension", "dimension": MONTH, "op": op, "value": value}


def day_is(op: str, value: str | list[str]) -> dict[str, Any]:
    return {"kind": "dimension", "dimension": {"id": "purchase_date", "grain": "day"}, "op": op, "value": value}


CUT_MARCH = [
    "2018-02-26에 시작하는 주는 2018-03-01부터의 값이라 한 주가 다 차지 않았다.",
    "2018-03-26에 시작하는 주는 2018-03-31까지의 값이라 한 주가 다 차지 않았다.",
]
WEEK_CASES = {
    "last_weeks": WeekCase(BY_WEEK, [LAST_WEEKS], [CUT_LAST_WEEK]),
    "average_of_last_weeks": WeekCase(WEEKLY, [LAST_WEEKS], [CUT_LAST_WEEK]),
    "sum_of_last_weeks": WeekCase({"metrics": [ORDERS]}, [LAST_WEEKS], [CUT_LAST_WEEK]),
    "both_ends": WeekCase(BY_WEEK, [MARCH], CUT_MARCH),
    "whole_weeks": WeekCase(BY_WEEK, [during("2018-03-05", "2018-04-02")], []),
    "month": WeekCase({"metrics": [ORDERS]}, [MARCH], []),
    "weeks_of_another_time": WeekCase(
        BY_WEEK, [during("2018-03-01", "2018-04-01", "delivered_date")], [],
    ),
    "weeks_of_a_month": WeekCase(
        BY_WEEK, [month_is("=", "2018-03-01")], CUT_MARCH,
    ),
    "weeks_of_two_months": WeekCase(BY_WEEK, [month_is("in", ["2018-01-01", "2018-03-01"])], [
        "2018-01-29에 시작하는 주는 2018-01-31까지의 값이라 한 주가 다 차지 않았다.", *CUT_MARCH,
    ]),
    "weeks_of_months_in_a_row": WeekCase(BY_WEEK, [month_is("in", ["2018-03-01", "2018-02-01"])], [
        "2018-01-29에 시작하는 주는 2018-02-01부터의 값이라 한 주가 다 차지 않았다.", CUT_MARCH[1],
    ]),
    "weeks_from_a_month": WeekCase(BY_WEEK, [month_is(">=", "2018-02-10")], [CUT_MARCH[0], CUT_LAST_WEEK]),
    "weeks_after_a_month": WeekCase(BY_WEEK, [month_is(">", "2018-02-01")], [CUT_MARCH[0], CUT_LAST_WEEK]),
    "weeks_to_a_month": WeekCase(BY_WEEK, [month_is("<=", "2018-03-01")], [CUT_MARCH[1]]),
    "weeks_before_a_month": WeekCase(BY_WEEK, [month_is("<", "2018-04-01")], [CUT_MARCH[1]]),
    "weeks_between_months": WeekCase(BY_WEEK, [month_is("between", ["2018-03-01", "2018-03-15"])], CUT_MARCH),
    "weeks_without_a_month": WeekCase(BY_WEEK, [month_is("!=", "2018-08-01")], [
        "2018-07-30에 시작하는 주는 2018-07-31까지의 값이라 한 주가 다 차지 않았다.",
    ]),
    "weeks_outside_two_months": WeekCase(BY_WEEK, [month_is("not_in", ["2018-02-01", "2018-03-01"])], [
        "2018-01-29에 시작하는 주는 2018-01-31까지의 값이라 한 주가 다 차지 않았다.",
        "2018-03-26에 시작하는 주는 2018-04-01부터의 값이라 한 주가 다 차지 않았다.",
        CUT_LAST_WEEK,
    ]),
    "weeks_without_a_day": WeekCase(BY_WEEK, [during("2017-11-20", "2017-12-04"), day_is("!=", "2017-11-24")], [
        "2017-11-20에 시작하는 주는 2017-11-24 하루를 뺀 값이라 한 주가 다 차지 않았다.",
    ]),
    "weeks_without_days_in_a_row": WeekCase(
        BY_WEEK, [during("2017-11-20", "2017-12-04"), day_is("not_in", ["2017-11-23", "2017-11-24"])],
        ["2017-11-20에 시작하는 주는 2017-11-23부터 2017-11-24까지를 뺀 값이라 한 주가 다 차지 않았다."],
    ),
    "weeks_without_a_monday": WeekCase(BY_WEEK, [during("2017-11-20", "2017-12-04"), day_is("!=", "2017-11-20")], [
        "2017-11-20에 시작하는 주는 2017-11-21부터의 값이라 한 주가 다 차지 않았다.",
    ]),
    "last_weeks_of_another_time_without_the_last_month": WeekCase(
        {"metrics": [ORDERS, {**ORDERS, "name": "delivered", "split_by": {"purchase_date": "delivered_date"},
                              "filters": [{**LAST_WEEKS, "dimension": "delivered_date"}]}],
         "dimensions": [MONTH],
         "having": [{"dimension": "purchase_date", "op": "<", "value": "2018-08-01"}]}, [], [],
    ),
    "mondays_of_weeks": WeekCase(BY_WEEK, [
        {"kind": "dimension", "dimension": {"id": "purchase_date", "grain": "day_of_week"}, "op": "=", "value": 1},
    ], []),
    "weeks_of_a_state": WeekCase(
        BY_WEEK, [{"kind": "dimension", "dimension": {"id": "customer_state"}, "op": "=", "value": "SP"}],
        [CUT_LAST_WEEK],
    ),
    "weeks_of_early_orders_of_customers": WeekCase(
        BY_WEEK,
        [{"kind": "dimension", "op": "<=", "value": 3,
          "dimension": {"elapsed": {"start": "first_purchase_date", "end": "purchase_date", "unit": "month"}}}], [],
    ),
    "rows_of_early_weeks": WeekCase(
        {**BY_WEEK, "having": [{"dimension": "purchase_date", "op": "<", "value": "2018-03-01"}]}, [], [],
    ),
    "last_weeks_without_the_last_row": WeekCase(
        {**BY_WEEK, "having": [{"dimension": "purchase_date", "op": "<", "value": "2018-08-27"}]}, [LAST_WEEKS], [],
    ),
    "rows_without_one_week": WeekCase(
        {**BY_WEEK, "having": [{"dimension": "purchase_date", "op": "!=", "value": "2018-08-27"}]}, [], [],
    ),
    "rows_of_weekdays": WeekCase(
        {"metrics": [ORDERS], "dimensions": [WEEKDAY],
         "having": [{"dimension": "purchase_date", "op": "=", "value": 1}]}, [LAST_WEEKS], [],
    ),
    "last_weeks_without_the_last_month": WeekCase(
        {"metrics": [ORDERS], "dimensions": [MONTH],
         "having": [{"dimension": "purchase_date", "op": "<", "value": "2018-08-01"}]}, [LAST_WEEKS], [],
    ),
    "rows_after_the_first_week": WeekCase(
        {**BY_WEEK, "having": [{"dimension": "purchase_date", "op": ">=", "value": "2018-03-05"}]},
        [MARCH], [CUT_MARCH[1]],
    ),
    "last_weeks_of_another_time": WeekCase(
        BY_WEEK, [LAST_WEEKS, during("2018-08-01", "2018-08-15", "approved_date")], [],
    ),
    "period_after_the_data": WeekCase(BY_WEEK, [during("2018-09-01", "2018-10-01")], []),
    "no_period": WeekCase(BY_WEEK, [], [CUT_LAST_WEEK]),
    "period_beyond_the_data": WeekCase(BY_WEEK, [during("2018-01-01", "2019-01-01")], [CUT_LAST_WEEK]),
    "orders_that_go_beyond_the_data": WeekCase({**BY_WEEK, "metrics": [{**ORDERS, "orders": "all"}]}, [], []),
    "period_of_the_metric_is_narrower": WeekCase(
        {**BY_WEEK, "metrics": [{**ORDERS, "filters": [during("2018-03-05", "2018-03-26")]}]}, [MARCH], [],
    ),
    "weeks_of_the_subtracted_metric": WeekCase(
        {"metrics": [{**ORDERS, "calc": [{"type": "minus", "metric": "order_count", "filters": [LAST_WEEKS]}]}]},
        [], [CUT_LAST_WEEK],
    ),
    "last_weeks_of_each_customer": WeekCase(
        {"metrics": [ORDERS]},
        [{"kind": "metric", "metric": "order_count", "per": "customer", "op": ">=", "value": 2,
          "filters": [LAST_WEEKS]}],
        [CUT_LAST_WEEK],
    ),
}


@pytest.mark.parametrize("case", WEEK_CASES.values(), ids=WEEK_CASES)
def test_weeks_cut_by_the_period_are_noted(case: WeekCase) -> None:
    assert compiled({**case.query, "filters": case.filters}).notes == case.notes


def elapsed(start: str, end: str) -> dict[str, Any]:
    return {"elapsed": {"start": start, "end": end, "unit": "day"}, "name": "days"}


class OrderCase(NamedTuple):
    metric: str
    dimension: dict[str, Any]
    names: str | None


ORDER_CASES = [
    OrderCase("order_count", elapsed("approved_date", "carrier_date"), "승인 시점, 인계 시점"),
    OrderCase("order_count", elapsed("carrier_date", "delivered_date"), "인계 시점, 수령 시점"),
    OrderCase("order_count", elapsed("purchase_date", "carrier_date"), "구매 시점, 인계 시점"),
    OrderCase("order_count", elapsed("approved_date", "delivered_date"), "승인 시점, 수령 시점"),
    OrderCase("order_count", elapsed("purchase_date", "delivered_date"), None),
    OrderCase("review_count", elapsed("purchase_date", "review_created_date"), "구매 시점, 리뷰 작성 시점"),
    OrderCase("order_item_count", elapsed("approved_date", "shipping_limit_date"), "승인 시점, 발송 기한"),
    OrderCase("order_item_count", elapsed("shipping_limit_date", "estimated_date"), "발송 기한, 예정일"),
    OrderCase("order_count", elapsed("purchase_date", "approved_date"), None),
    OrderCase("review_count", elapsed("review_created_date", "review_answered_date"), None),
    OrderCase("order_count", {"id": "carrier_date", "grain": "month"}, None),
]


@pytest.mark.parametrize("case", ORDER_CASES)
def test_times_recorded_out_of_order_are_noted(case: OrderCase) -> None:
    notes = compiled({"metrics": [{"id": case.metric}], "dimensions": [case.dimension]}).notes
    found = [note for note in notes if "순서" in note]
    assert found == ([f"{case.names}: 기록된 순서가 뒤바뀐 경우가 섞여 있을 수 있다."] if case.names else [])


class SpreadCase(NamedTuple):
    ir: dict[str, Any]
    sql: str
    names: list[str]


TOP_STATES = f"""
SELECT mon, COUNT(*) FILTER (customer_state = 'SP'), COUNT(*) FILTER (customer_state = 'RJ')
FROM d WHERE {IN_HALF} GROUP BY 1 ORDER BY 1"""
ORDERS_BY_MONTH: dict[str, Any] = {
    "metrics": [{"id": "order_count"}], "dimensions": [MONTH, STATE], "filters": [HALF],
    "order_by": [{"by": "purchase_date"}],
}


REVIEWS_BY_STATE: dict[str, Any] = {
    "metrics": [{"id": "order_count"}], "dimensions": [STATE, {"id": "review_score"}],
    "filters": [HALF, {
        "kind": "dimension", "dimension": "review_score", "op": "not_in", "value": [1.5, 2.5, 10 / 3, 3.5, 4.5]}],
    "order_by": [{"by": "customer_state"}],
}


def by_review(*scores: str | None) -> str:
    """리뷰 점수를 열로 놓은 표. `None`은 리뷰가 없는 주문의 열이다."""
    counts = [f"COUNT(*) FILTER (review_score {f'= {score}' if score else 'IS NULL'})" for score in scores]
    return f"SELECT customer_state, {', '.join(counts)} FROM d WHERE {IN_HALF} GROUP BY 1 ORDER BY 1"


@pytest.mark.parametrize("case", [
    SpreadCase({**ORDERS_BY_MONTH, "spread": {"dimension": "customer_state", "n": 2}}, TOP_STATES,
               ["purchase_date", "SP", "RJ"]),
    SpreadCase(
        {**ORDERS_BY_MONTH, "metrics": [{"id": "order_count", "calc": [{**SHARE, "within": ["purchase_date"]}]}],
         "spread": {"dimension": "customer_state", "n": 2}},
        TOP_STATES.replace("SP')", "SP') / COUNT(*)").replace("RJ')", "RJ') / COUNT(*)"),
        ["purchase_date", "SP", "RJ"]),
    SpreadCase(
        {**ORDERS_BY_MONTH, "dimensions": [STATE, MONTH], "order_by": [{"by": "customer_state"}],
         "filters": [during("2018-01-01", "2018-03-01")], "spread": {"dimension": "purchase_date"}},
        """SELECT customer_state, COUNT(*) FILTER (mon = '2018-01-01'), COUNT(*) FILTER (mon = '2018-02-01')
        FROM d WHERE purchased_at >= '2018-01-01' AND purchased_at < '2018-03-01' GROUP BY 1 ORDER BY 1""",
        ["customer_state", "2018-01-01", "2018-02-01"]),
    SpreadCase(
        {**ORDERS_BY_MONTH, "having": [{"metric": "order_count", "op": ">=", "value": 850}],
         "spread": {"dimension": "customer_state", "n": 2}},
        f"""SELECT mon, CASE WHEN sp >= 850 THEN sp END, CASE WHEN rj >= 850 THEN rj END
        FROM ({TOP_STATES.replace("SP')", "SP') AS sp").replace("RJ')", "RJ') AS rj")}) ORDER BY 1""",
        ["purchase_date", "SP", "RJ"]),
    SpreadCase(
        {**ORDERS_BY_MONTH, "having": [{"dimension": "customer_state", "op": "!=", "value": "SP"}],
         "spread": {"dimension": "customer_state", "n": 1}},
        f"SELECT mon, COUNT(*) FILTER (customer_state = 'RJ') FROM d WHERE {IN_HALF} GROUP BY 1 ORDER BY 1",
        ["purchase_date", "RJ"]),
    SpreadCase(
        {**ORDERS_BY_MONTH, "filters": [during("2016-10-01", "2017-02-01")],
         "spread": {"dimension": "customer_state", "n": 1}},
        """SELECT m.mon, COUNT(d.mon) FROM (
            VALUES (DATE '2016-10-01'), (DATE '2016-11-01'), (DATE '2016-12-01'), (DATE '2017-01-01')
        ) AS m(mon) LEFT JOIN d ON d.mon = m.mon AND d.customer_state = 'SP' GROUP BY 1 ORDER BY 1""",
        ["purchase_date", "SP"]),
    SpreadCase(
        {**ORDERS_BY_MONTH, "filters": [during("2016-10-01", "2017-02-01")], "metrics": [
            {"id": "order_count", "calc": [{**SHARE, "within": ["purchase_date"]}]}],
         "spread": {"dimension": "customer_state", "n": 1}},
        """SELECT m.mon, COUNT(*) FILTER (d.customer_state = 'SP') / NULLIF(COUNT(d.mon), 0) FROM (
            VALUES (DATE '2016-10-01'), (DATE '2016-11-01'), (DATE '2016-12-01'), (DATE '2017-01-01')
        ) AS m(mon) LEFT JOIN d ON d.mon = m.mon GROUP BY 1 ORDER BY 1""",
        ["purchase_date", "SP"]),
    SpreadCase(
        {**ORDERS_BY_MONTH, "filters": [HALF, {
            "kind": "dimension", "dimension": "customer_state", "op": "in", "value": ["AC", "SP"]}],
         "metrics": [{"id": "order_count", "calc": [{"type": "divide", "metric": "order_count"}], "filters": [
             {"kind": "dimension", "dimension": "review_score", "op": "=", "value": 1}]}],
         "spread": {"dimension": "customer_state"}},
        f"""SELECT mon, COUNT(*) FILTER (customer_state = 'AC' AND review_score = 1)
                / NULLIF(COUNT(*) FILTER (customer_state = 'AC'), 0),
            COUNT(*) FILTER (customer_state = 'SP' AND review_score = 1) / COUNT(*) FILTER (customer_state = 'SP')
        FROM d WHERE {IN_HALF} GROUP BY 1 ORDER BY 1""",
        ["purchase_date", "AC", "SP"]),
    SpreadCase(REVIEWS_BY_STATE | {"spread": {"dimension": "review_score", "n": 9}},
               by_review("5", "4", "1", "3", "2"), ["customer_state", "5.0", "4.0", "1.0", "3.0", "2.0"]),
    SpreadCase(REVIEWS_BY_STATE | {"spread": {"dimension": "review_score"}},
               by_review("1", "2", "3", "4", "5", None),
               ["customer_state", "1.0", "2.0", "3.0", "4.0", "5.0", "리뷰 없음"]),
], ids=[
    "top_values", "share_before_choosing_columns", "every_value", "cells_cut_by_a_condition_are_blank",
    "columns_are_chosen_after_a_condition_on_them", "periods_without_rows",
    "share_is_zero_when_only_other_columns_have_rows", "ratio_is_zero_without_the_value",
    "blank_is_never_chosen", "blank_has_its_name",
])
def test_spread_puts_values_in_columns(con: duckdb.DuckDBPyConnection, case: SpreadCase) -> None:
    result = compiled(case.ir)
    names, rows = result.shown(con.sql(result.sql()).fetchall())
    assert names == case.names
    assert same_result(con.sql(FACTS + case.sql).fetchall(), rows, 1, [0])


class BlankCell(NamedTuple):
    calc: list[dict[str, Any]]
    metric: str
    blank: int | None


BLANK_CELLS = {
    "count": BlankCell([], "payment_count", 0),
    "sum": BlankCell([], "payment_amount", 0),
    "share_of_row": BlankCell([{**SHARE, "within": ["customer_state"]}], "payment_amount", 0),
    "share_of_column": BlankCell([{**SHARE, "within": ["payment_type"]}], "payment_amount", 0),
    "ratio": BlankCell([{"type": "divide", "metric": "order_count"}], "payment_amount", None),
}


@pytest.mark.parametrize("case", BLANK_CELLS.values(), ids=BLANK_CELLS.keys())
def test_cells_without_rows_follow_the_metric(con: duckdb.DuckDBPyConnection, case: BlankCell) -> None:
    result = compiled({
        "metrics": [{"id": case.metric, "name": "value", "calc": case.calc}],
        "dimensions": [STATE, {"id": "payment_type"}], "spread": {"dimension": "payment_type"},
    })
    names, rows = result.shown(con.sql(result.sql()).fetchall())
    (roraima,) = [dict(zip(names, row, strict=True)) for row in rows if row[0] == "RR"]
    assert roraima["voucher"] == case.blank
    assert roraima["credit_card"]


def test_share_is_blank_when_its_denominator_is_zero() -> None:
    result = compiled({
        "metrics": [{"id": "payment_amount", "name": "value", "calc": [{**SHARE, "within": ["customer_state"]}]}],
        "dimensions": [STATE, {"id": "payment_type"}], "spread": {"dimension": "payment_type"},
    })
    _, rows = result.shown([("A", "x", None, 1), ("B", "x", 0.4, 1), ("B", "y", 0.6, 2)])
    assert rows == [("A", None, None), ("B", 0.4, 0.6)]


class SameDayCase(NamedTuple):
    query: dict[str, Any]
    noted: bool


SAME_DAY_CASES = [
    SameDayCase({"metrics": [{"id": "repeat_customer_rate"}]}, True),
    SameDayCase({"metrics": [{"id": "median_days_to_second_purchase"}]}, True),
    SameDayCase({"metrics": [{"id": "customer_count"}], "dimensions": [{"id": "purchase_date_count"}]}, True),
    SameDayCase({"metrics": [{"id": "product_amount"}], "filters": [FIRST]}, True),
    SameDayCase(
        {"metrics": [{"id": "customer_count"}], "dimensions": [{"id": "first_purchase_date", "grain": "month"}]}, False
    ),
    SameDayCase({"metrics": [{"id": "order_count"}]}, False),
]


@pytest.mark.parametrize("case", SAME_DAY_CASES)
def test_merging_orders_of_a_day_is_noted(case: SameDayCase) -> None:
    assert (SAME_DAY_NOTE in compiled(case.query).notes) == case.noted


class JudgedCase(NamedTuple):
    query: dict[str, Any]
    noted: bool


JUDGED_CASES = {
    "rate": JudgedCase({"metrics": [{"id": "repeat_rate_within", "params": {"days": 90}}]}, True),
    "count": JudgedCase({"metrics": [{"id": "repeat_customer_count_within", "params": {"days": 90}}]}, True),
    "filter": JudgedCase(
        {"metrics": [{"id": "product_amount"}],
         "filters": [{"kind": "segment", "rule": "repeat_within", "params": {"days": 90}}]}, True),
    "late_orders": JudgedCase({"metrics": [{"id": "late_order_count"}]}, False),
}


@pytest.mark.parametrize("case", JUDGED_CASES.values(), ids=JUDGED_CASES.keys())
def test_customers_a_rule_can_judge_are_noted(case: JudgedCase) -> None:
    assert any("관측 종료일" in note for note in compiled(case.query).notes) == case.noted


def test_repeat_count_and_rate_use_the_same_customers(con: duckdb.DuckDBPyConnection) -> None:
    days = {"days": 90}
    result = compiled({"metrics": [
        {"id": "repeat_customer_count_within", "params": days}, {"id": "observable_customer_count", "params": days},
        {"id": "repeat_rate_within", "params": days},
        {"id": "customer_count", "name": "chosen", "filters": [
            {"kind": "segment", "rule": "repeat_within", "params": days}]},
    ]})
    ((repeated, observable, rate, chosen),) = con.sql(result.sql()).fetchall()
    assert rate == repeated / observable
    assert chosen == repeated


def test_notes_of_the_dimension_are_shown_once() -> None:
    dimension = {"id": "seller_longest_streak"}
    texts = {note.text for note in ONTOLOGY.dimensions["seller_longest_streak"].result_notes}
    noted = compiled({"metrics": [{"id": "product_amount"}, {"id": "order_item_count"}], "dimensions": [dimension]})
    assert noted.notes == list(texts)
    assert not compiled({"metrics": [{"id": "seller_count"}], "dimensions": [dimension]}).notes


@pytest.mark.parametrize("raw", [
    {"metrics": [{"id": "order_item_count", "orders": "all",
                  "calc": [{"type": "divide", "metric": "order_count", "orders": "all"}]}]},
    {"metrics": [{"id": "order_item_count", "orders": "all"}],
     "having": [{"metric": "order_count", "orders": "all", "op": ">", "value": 0}]},
], ids=["divisor", "having"])
def test_empty_rows_of_a_second_metric_are_named(raw: dict[str, Any]) -> None:
    assert compiled({**raw, "dimensions": [{"id": "item_price"}]}).null_labels == {"item_price": "상품 없는 주문"}


def test_split_city_needs_a_city_with_its_own_state() -> None:
    ir = IR.model_validate({
        "metrics": [{"id": "order_count"}, {**SOLD, "split_by": {"customer_city": "product_category"}}],
        "dimensions": [{"id": "customer_city"}],
    })
    assert validate(ir, ONTOLOGY).rejected


def test_rows_keep_the_order_of_a_hidden_metric(con: duckdb.DuckDBPyConnection) -> None:
    ir: dict[str, Any] = {
        "metrics": [{"id": "order_count"}, {"id": "customer_count"}], "dimensions": [MONTH], "filters": [YEAR],
        "order_by": [{"by": "order_count", "direction": "desc"}], "limit": {"n": 3},
    }
    hidden = compiled({**ir, "metrics": [{"id": "order_count", "hidden": True}, {"id": "customer_count"}]})
    assert hidden.columns == ["purchase_date", "customer_count"]
    assert hidden.conditions == compiled(ir).conditions
    expected = con.sql(FACTS + f"""SELECT mon, COUNT(DISTINCT customer_unique_id) FROM d WHERE {IN_YEAR}
        GROUP BY 1 ORDER BY COUNT(*) DESC, mon LIMIT 3""").fetchall()
    assert con.sql(hidden.sql()).fetchall() == expected


def test_month_without_orders_stays_when_split_by_entity_groups(con: duckdb.DuckDBPyConnection) -> None:
    raw = {"metrics": [{"id": "order_count"}], "filters": [during("2016-09-01", "2017-02-01")],
           "dimensions": [{"id": "purchase_date", "grain": "month"}, per_seller("product_amount", {"ntile": 2})]}
    rows = con.sql(compiled(raw).sql()).fetchall()
    november = date(2016, 11, 1)
    assert con.sql("SELECT COUNT(*) FROM gold.fact_orders WHERE order_status = 'delivered' "
                   "AND DATE_TRUNC('month', purchased_at) = DATE '2016-11-01'").fetchall() == [(0,)]
    assert [row for row in rows if row[0] == november] == [(november, None, 0)]


def test_cell_of_a_share_is_blank_when_its_denominator_has_no_rows() -> None:
    result = compiled({
        "metrics": [{"id": "order_count", "calc": [{**SHARE, "within": ["purchase_date", "customer_state"]}]}],
        "dimensions": [MONTH, {"id": "payment_type"}, STATE], "spread": {"dimension": "customer_state"},
    })
    rows = [("1월", "boleto", "SP", 1.0, 1), ("2월", "boleto", "SP", 1.0, 1), ("2월", "voucher", "RJ", 1.0, 2)]
    assert result.shown(rows)[1] == [
        ("1월", "boleto", 1.0, None), ("2월", "boleto", 1.0, 0), ("2월", "voucher", 0, 1.0),
    ]


class Totaled(NamedTuple):
    dimension: dict[str, Any]
    condition: dict[str, Any]
    totals: str
    is_kept: bool


TOP_SELLER = {"metric": "product_amount", "per": "seller", "top_percent": 10, "name": "top"}
TOTALED = {
    "보이는 한 행의 합계": Totaled(TOP_SELLER, {"dimension": "top", "op": "=", "value": True}, "shown", False),
    "전체의 합계": Totaled(TOP_SELLER, {"dimension": "top", "op": "=", "value": True}, "all", True),
    "여러 행일 수 있음": Totaled(TOP_SELLER, {"dimension": "top", "op": "!=", "value": True}, "shown", True),
    "이름이 같은 도시가 여러 주에 있음": Totaled(
        {"id": "customer_city"}, {"dimension": "customer_city", "op": "=", "value": "santa rita"}, "shown", True),
}


@pytest.mark.parametrize("case", TOTALED.values(), ids=TOTALED.keys())
def test_total_of_a_single_row_is_dropped(case: Totaled) -> None:
    result = compiled({
        "metrics": [{"id": "order_count"}], "dimensions": [case.dimension], "having": [case.condition],
        "totals": case.totals,
    })
    assert result.has_total == case.is_kept


class Labeled(NamedTuple):
    dimension: dict[str, Any]
    plain: list[Any]
    labels: list[str]


BY_SALES = {"metric": "product_amount", "per": "seller", "name": "group"}
LABELED = {
    "같은 수의 등급": Labeled({**BY_SALES, "ntile": 3}, [1, 2, 3], ["큼", "중간", "작음"]),
    "작은 쪽이 1등급": Labeled({**BY_SALES, "ntile": 2, "smallest_first": True}, [1, 2], ["작음", "큼"]),
    "상위 비율 하나": Labeled({**BY_SALES, "top_percent": 10}, [True, False], ["우수", "일반"]),
    "비율 구간": Labeled({**BY_SALES, "top_percent": [5, 20]}, ["상위 5%", "상위 5~20%", "나머지"], ["다", "나", "가"]),
    "누적 비중": Labeled({**BY_SALES, "cumulative_share": [50, 80]}, ["A", "B", "C"], ["다", "나", "가"]),
    "개체의 구간": Labeled({**BY_SALES, "bins": [100, 1000]}, ["100 미만", "100 이상 1000 미만", "1000 이상"],
                          ["다", "나", "가"]),
}


@pytest.mark.parametrize("case", LABELED.values(), ids=LABELED)
def test_labels_rename_the_groups_and_keep_their_order(con: duckdb.DuckDBPyConnection, case: Labeled) -> None:
    def rows(dimension: dict[str, Any], **parts: object) -> list[tuple[Any, ...]]:
        ir = IR.model_validate({"metrics": [{"id": "seller_count"}, {"id": "product_amount"}],
                                "dimensions": [dimension], "order_by": [{"by": "group"}], **parts})
        assert validate(ir, ONTOLOGY) == Problems(missing=[], rejected=[])
        return con.execute(compile_ir(ir, ONTOLOGY).sql()).fetchall()

    names = dict(zip(case.plain, case.labels, strict=True))
    labeled = {**case.dimension, "labels": case.labels}
    by_name = {row[0]: row[1:] for row in rows(labeled)}
    assert by_name == {names.get(row[0], row[0]): row[1:] for row in rows(case.dimension)}
    assert [name for name in by_name if name in case.labels] == case.labels
    if "bins" not in case.dimension:
        first = case.labels[0]
        chosen = rows(labeled, having=[{"dimension": "group", "op": "=", "value": first}])
        assert chosen == [(first, *by_name[first])]
