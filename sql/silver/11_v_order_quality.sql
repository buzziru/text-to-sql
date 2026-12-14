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
        SUM(payment_value) AS order_paid_amount
    FROM silver.order_payments
    GROUP BY order_id
)
SELECT
    o.order_id,
    o.order_status,

    -- Temporal Consistency
    CASE
        WHEN o.order_purchase_timestamp IS NULL
            OR o.order_approved_at IS NULL
        THEN NULL
        ELSE o.order_purchase_timestamp > o.order_approved_at
    END AS invalid_purchase_approval,

    CASE
        WHEN o.order_approved_at IS NULL
            OR o.order_delivered_carrier_date IS NULL
        THEN NULL
        ELSE o.order_approved_at > o.order_delivered_carrier_date
    END AS invalid_approval_carrier,

    CASE
        WHEN o.order_delivered_carrier_date IS NULL
            OR o.order_delivered_customer_date IS NULL
        THEN NULL
        ELSE o.order_delivered_carrier_date > o.order_delivered_customer_date
    END AS invalid_carrier_customer,

    -- Completeness
    CASE
        WHEN o.order_status = 'delivered'
        THEN o.order_delivered_customer_date IS NULL
        ELSE FALSE
    END AS delivered_without_customer_date,

    CASE
        WHEN o.order_status = 'delivered'
        THEN o.order_approved_at IS NULL
        ELSE FALSE
    END AS delivered_without_approved_date,

    CASE
        WHEN o.order_status = 'delivered'
        THEN o.order_delivered_carrier_date IS NULL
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
    END AS payment_amount_below_order

FROM silver.orders o

LEFT JOIN order_amounts a
    ON o.order_id = a.order_id

LEFT JOIN payments p
    ON o.order_id = p.order_id;
