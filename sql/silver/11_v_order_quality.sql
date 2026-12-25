CREATE OR REPLACE VIEW silver.v_order_quality AS
WITH order_amounts AS (
    SELECT
        order_id,
        SUM(price) + SUM(freight_value) AS order_total_amount
    FROM silver.order_items
    GROUP BY order_id
),
payments AS (
    SELECT
        order_id,
        SUM(payment_value) AS order_paid_amount,
        MIN(payment_installments) < 1 AS has_invalid_installments,
        MIN(payment_sequential) != 1
            OR MAX(payment_sequential) != COUNT(*) AS has_sequence_gap
    FROM silver.order_payments
    GROUP BY order_id
)
SELECT
    o.order_id,
    o.order_status,

    -- Temporal Consistency
    CASE
        WHEN o.purchased_at IS NULL
            OR o.approved_at IS NULL
        THEN NULL
        ELSE o.purchased_at > o.approved_at
    END AS invalid_purchase_approval,

    CASE
        WHEN o.approved_at IS NULL
            OR o.handed_to_carrier_at IS NULL
        THEN NULL
        ELSE o.approved_at > o.handed_to_carrier_at
    END AS invalid_approval_carrier,

    CASE
        WHEN o.handed_to_carrier_at IS NULL
            OR o.delivered_at IS NULL
        THEN NULL
        ELSE o.handed_to_carrier_at > o.delivered_at
    END AS invalid_carrier_customer,

    -- Completeness
    CASE
        WHEN o.order_status = 'delivered'
        THEN o.delivered_at IS NULL
        ELSE FALSE
    END AS delivered_without_customer_date,

    CASE
        WHEN o.order_status = 'delivered'
        THEN o.approved_at IS NULL
        ELSE FALSE
    END AS delivered_without_approved_date,

    CASE
        WHEN o.order_status = 'delivered'
        THEN o.handed_to_carrier_at IS NULL
        ELSE FALSE
    END AS delivered_without_carrier_date,

    CASE
        WHEN o.order_status = 'delivered'
        THEN p.order_id IS NULL
        ELSE FALSE
    END AS delivered_without_payment,

    CASE
        WHEN o.order_status = 'delivered'
        THEN a.order_id IS NULL
        ELSE FALSE
    END AS delivered_without_order_items,

    -- Payment Amount Consistency
    CASE
        WHEN o.order_status != 'delivered'
            OR p.order_id IS NULL
            OR a.order_id IS NULL
        THEN NULL
        ELSE ABS(a.order_total_amount - p.order_paid_amount) > 0.01
    END AS payment_amount_mismatch,

    CASE
        WHEN o.order_status != 'delivered'
            OR p.order_id IS NULL
            OR a.order_id IS NULL
        THEN NULL
        ELSE p.order_paid_amount > a.order_total_amount + 0.01
    END AS payment_amount_exceeds_order,

    CASE
        WHEN o.order_status != 'delivered'
            OR p.order_id IS NULL
            OR a.order_id IS NULL
        THEN NULL
        ELSE p.order_paid_amount < a.order_total_amount - 0.01
    END AS payment_amount_below_order,

    -- Payment Domain Validity
    p.has_invalid_installments AS invalid_payment_installments,

    -- Payment Completeness
    p.has_sequence_gap AS payment_sequence_incomplete

FROM silver.orders o

LEFT JOIN order_amounts a
    ON o.order_id = a.order_id

LEFT JOIN payments p
    ON o.order_id = p.order_id;
