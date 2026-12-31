CREATE TABLE customers AS
SELECT i AS customer_id,
       'Customer ' || lpad(i::VARCHAR, 3, '0') AS full_name,
       (['DE','FR','GH','NL','US'])[1 + (i * 7) % 5] AS country_code,
       strftime(DATE '2024-01-10' + ((i * 37) % 700)::INTEGER, '%d/%m/%Y') AS signed_up_on,
       i % 25 = 0 AS is_test
FROM range(1, 201) r(i);

CREATE TABLE products AS
SELECT i AS product_id,
       'Product ' || lpad(i::VARCHAR, 2, '0') AS product_name,
       (['Books','Games','Garden','Kitchen'])[1 + i % 4] AS category,
       500 + (i * 731) % 9500 AS list_price_cents,
       printf('%.1f kg', 0.2 + (i % 9) * 0.7) AS shipping_weight
FROM range(1, 41) r(i);

CREATE TABLE orders AS
SELECT i AS order_id,
       1 + (i * 17) % 180 AS customer_id,
       TIMESTAMP '2025-01-01 00:30:00' + INTERVAL 1 HOUR * ((i * 7) % 8760) AS ordered_at,
       (['CMP','CMP','CMP','CMP','CMP','CMP','SHP','SHP','CXL','RTN'])[1 + (i * 3 + i // 7) % 10] AS status
FROM range(1, 1201) r(i);

CREATE TABLE order_items AS
SELECT o.order_id,
       n AS line_number,
       1 + (o.order_id * 11 + n * 13) % 38 AS product_id,
       1 + (o.order_id + n) % 4 AS quantity,
       500 + ((1 + (o.order_id * 11 + n * 13) % 38) * 731) % 9500 AS unit_price_cents,
       CASE (o.order_id + n) % 5 WHEN 0 THEN 10 WHEN 1 THEN 25 END AS discount_percent
FROM orders o, range(1, 4) r(n)
WHERE n <= 1 + o.order_id % 3;

CREATE TABLE payments AS
SELECT row_number() OVER (ORDER BY o.order_id, part) AS payment_id,
       o.order_id,
       (['card','bank','wallet'])[1 + (o.order_id + part) % 3] AS method,
       (100 + (o.order_id * 97) % 9000) AS amount_cents
FROM orders o, range(1, 3) r(part)
WHERE o.status <> 'CXL' AND part <= 1 + (o.order_id % 4 = 0)::INTEGER;
