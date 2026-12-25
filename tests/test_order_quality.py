import duckdb

from text_to_sql.config import DB_PATH


def test_payment_problems_are_marked_on_their_orders() -> None:
    con = duckdb.connect(str(DB_PATH), read_only=True)
    rows = con.execute("""
        SELECT payments.numbers = range(1, len(payments.numbers) + 1) AS is_continuous,
               payments.installments >= 1 AS is_valid,
               quality.payment_sequence_incomplete,
               quality.invalid_payment_installments
        FROM silver.v_order_quality quality
        LEFT JOIN (
            SELECT order_id,
                   list_sort(list(payment_sequential)) numbers,
                   list_min(list(payment_installments)) installments
            FROM bronze.order_payments GROUP BY 1
        ) payments USING (order_id)
    """).fetchall()
    assert all(
        (gap, invalid) == ((None, None) if continuous is None else (not continuous, not valid))
        for continuous, valid, gap, invalid in rows
    )
    assert any(gap for _, _, gap, _ in rows)
    assert any(invalid for *_, invalid in rows)
