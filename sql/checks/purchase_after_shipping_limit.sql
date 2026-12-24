SELECT i.order_id, i.order_item_id
FROM silver.order_items i
JOIN silver.orders o USING (order_id)
WHERE i.shipping_limit_at < o.purchased_at;
