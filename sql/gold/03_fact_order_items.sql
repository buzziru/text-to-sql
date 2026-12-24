CREATE OR REPLACE TABLE gold.fact_order_items AS
SELECT
    oi.order_id,
    oi.order_item_id,
    o.order_status,
    o.purchased_at,
    o.customer_id,
    o.customer_unique_id,
    o.customer_state,
    oi.product_id,
    oi.seller_id,
    oi.shipping_limit_at,
    oi.price,
    oi.freight_value,
    -- 지구 평균 반지름 6,371km로 구한 두 대표 좌표 사이의 지표면 최단 거리(haversine)
    2 * 6371 * ASIN(SQRT(
        POWER(SIN(RADIANS(sl.latitude - cl.latitude) / 2), 2)
        + COS(RADIANS(cl.latitude)) * COS(RADIANS(sl.latitude))
        * POWER(SIN(RADIANS(sl.longitude - cl.longitude) / 2), 2)
    )) AS distance_km,
    o.customer_state = s.seller_state AS shipped_within_state
FROM silver.order_items oi

INNER JOIN gold.fact_orders o
    ON oi.order_id = o.order_id

INNER JOIN silver.customers c
    ON o.customer_id = c.customer_id

INNER JOIN silver.sellers s
    ON oi.seller_id = s.seller_id

LEFT JOIN gold.dim_locations cl
    ON c.customer_zip_code_prefix = cl.zip_code_prefix

LEFT JOIN gold.dim_locations sl
    ON s.seller_zip_code_prefix = sl.zip_code_prefix;

ALTER TABLE gold.fact_order_items
ADD PRIMARY KEY (order_id, order_item_id);
