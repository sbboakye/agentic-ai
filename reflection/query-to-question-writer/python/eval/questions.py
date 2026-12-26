"""The 20 evaluation questions from appendix B of PLAN.md.

Never put `expected` or `reference_sql` into a prompt.
"""

from dataclasses import dataclass
from typing import Literal

type Kind = Literal["control", "loud", "visible", "silent"]


@dataclass(frozen=True, slots=True)
class Question:
    id: str
    kind: Kind
    text: str
    expected: tuple[tuple[object, ...], ...]
    reference_sql: str = ""  # blank means "not written yet"
    ordered: bool = False  # True when the question asks for a row order
    held_out: bool = False  # True means: only for the final run


QUESTIONS: tuple[Question, ...] = (
    Question(
        id="C1",
        kind="control",
        text="How many customers are there?",
        expected=((192,),),
        reference_sql="""
            SELECT COUNT(*)
            FROM customers
            WHERE NOT is_test;
        """,
    ),
    Question(
        id="C2",
        kind="control",
        text="How many products are in each category? Return category, count.",
        expected=(("Books", 10), ("Games", 10), ("Garden", 10), ("Kitchen", 10)),
        reference_sql="""
            SELECT category, COUNT(*) as count
            FROM products
            GROUP BY category;
        """,
    ),
    Question(
        id="C3",
        kind="control",
        text="What are the 3 products with the highest list price? Return name, "
        "list price in cents, highest first.",
        expected=(("Product 38", 9278), ("Product 25", 9275), ("Product 12", 9272)),
        reference_sql="""
            SELECT product_name as name, list_price_cents
            FROM products
            ORDER BY list_price_cents DESC
            LIMIT 3
        """,
        ordered=True,
    ),
    Question(
        id="C4",
        kind="control",
        text="How many orders were placed in March 2025?",
        expected=((102,),),
        reference_sql="""
            SELECT COUNT(*) AS count
            FROM orders o
            JOIN customers c ON o.customer_id = c.customer_id
            WHERE NOT c.is_test
                AND o.ordered_at::DATE BETWEEN '2025-03-01' AND '2025-03-31';
        """,
        held_out=True,
    ),
    Question(
        id="L1",
        kind="loud",
        text="How many customers signed up in 2025?",
        expected=((89,),),
        reference_sql="""
            SELECT COUNT(*) AS count
            FROM customers
            WHERE NOT is_test
                AND YEAR(STRPTIME(signed_up_on, '%d/%m/%Y')) = 2025;
        """,
    ),
    Question(
        id="L2",
        kind="loud",
        text="How many customers signed up in each month of 2024? Return month "
        "as YYYY-MM, count.",
        expected=(
            ("2024-01", 7),
            ("2024-02", 8),
            ("2024-03", 9),
            ("2024-04", 9),
            ("2024-05", 10),
            ("2024-06", 9),
            ("2024-07", 7),
            ("2024-08", 8),
            ("2024-09", 8),
            ("2024-10", 9),
            ("2024-11", 10),
            ("2024-12", 9),
        ),
        reference_sql="""
            WITH signups AS (
                SELECT STRPTIME(signed_up_on, '%d/%m/%Y') AS signed_up_at
                FROM customers
                WHERE NOT is_test
            )
            SELECT STRFTIME(signed_up_at, '%Y-%m') AS month, COUNT(*) AS count
            FROM signups
            WHERE YEAR(signed_up_at) = 2024
            GROUP BY month
            ORDER BY month;
        """,
    ),
    Question(
        id="L3",
        kind="loud",
        text="What is the average shipping weight of Kitchen products, in "
        "kilograms, to 2 decimals?",
        expected=((2.93,),),
        reference_sql="""
            SELECT ROUND(AVG(STR_SPLIT(shipping_weight, ' ')[1]::DECIMAL), 2) as avg_weight
            FROM products
            WHERE category = 'Kitchen';
        """,
    ),
    Question(
        id="L4",
        kind="loud",
        text="What is the total shipping weight of everything ordered in "
        "January 2025, in kilograms, to 1 decimal?",
        expected=((1442.1,),),
        reference_sql="""
            SELECT ROUND(
                SUM(i.quantity * STR_SPLIT(p.shipping_weight, ' ')[1]::DECIMAL), 1
            ) AS total_weight
            FROM order_items i
            JOIN orders o ON i.order_id = o.order_id
            JOIN customers c ON o.customer_id = c.customer_id
            JOIN products p ON i.product_id = p.product_id
            WHERE NOT c.is_test
                AND YEAR(o.ordered_at) = 2025
                AND MONTH(o.ordered_at) = 1;
        """,
    ),
    Question(
        id="L5",
        kind="loud",
        text="How many orders were placed by customers who signed up in 2024?",
        expected=((627,),),
        reference_sql="""
            SELECT COUNT(*) AS count
            FROM orders o
            JOIN customers c ON o.customer_id = c.customer_id
            WHERE NOT c.is_test
                AND YEAR(STRPTIME(c.signed_up_on, '%d/%m/%Y')) = 2024;
        """,
        held_out=True,
    ),
    Question(
        id="V1",
        kind="visible",
        text="How many completed orders are there?",
        expected=((693,),),
        reference_sql="""
            SELECT COUNT(*)
            FROM orders o
            JOIN customers c ON o.customer_id = c.customer_id
            WHERE NOT c.is_test
                AND o.status = 'CMP';
        """,
    ),
    Question(
        id="V2",
        kind="visible",
        text="What was the total revenue in 2025, in cents?",
        expected=((16097720,),),
        reference_sql="""
            SELECT ROUND(SUM(
                i.quantity * i.unit_price_cents * (1 - COALESCE(i.discount_percent, 0) / 100.0)
            )) AS total_revenue
            FROM order_items i
            JOIN orders o ON i.order_id = o.order_id
            JOIN customers c ON o.customer_id = c.customer_id
            WHERE NOT c.is_test
                AND o.status = 'CMP'
                AND YEAR(o.ordered_at) = 2025;
        """,
    ),
    Question(
        id="V3",
        kind="visible",
        text="What percentage of orders were cancelled, to 1 decimal?",
        expected=((12.0,),),
        reference_sql="""
            SELECT ROUND((SUM(CASE
                    WHEN o.status = 'CXL' THEN 1
                    ELSE 0
                    END) / COUNT(*)) * 100, 1) AS cancelled_percentage
            FROM orders o
            JOIN customers c ON o.customer_id = c.customer_id
            WHERE NOT c.is_test;
        """,
    ),
    Question(
        id="V4",
        kind="visible",
        text="How many different customers have at least one shipped order?",
        expected=((167,),),
        reference_sql="""
            SELECT COUNT(DISTINCT c.customer_id)
            FROM orders o
            JOIN customers c ON o.customer_id = c.customer_id
            WHERE NOT c.is_test
                AND o.status = 'SHP';
        """,
    ),
    Question(
        id="V5",
        kind="visible",
        text="How much was paid by bank transfer in total, in cents?",
        expected=((1894314,),),
        reference_sql="""
            SELECT SUM(p.amount_cents)
            FROM payments p
            JOIN orders o ON p.order_id = o.order_id
            JOIN customers c ON o.customer_id = c.customer_id
            WHERE NOT c.is_test
                AND p.method = 'bank';
        """,
        held_out=True,
    ),
    Question(
        id="S1",
        kind="silent",
        text="What is the total line value of all orders, whatever their "
        "status, in cents?",
        expected=((26848931,),),
        reference_sql="""
            SELECT ROUND(SUM(
                i.quantity * i.unit_price_cents * (1 - COALESCE(i.discount_percent, 0) / 100.0)
            )) AS total_line_value
            FROM order_items i
            JOIN orders o ON i.order_id = o.order_id
            JOIN customers c ON o.customer_id = c.customer_id
            WHERE NOT c.is_test;
        """,
    ),
    Question(
        id="S2",
        kind="silent",
        text="For orders placed from January to March 2025, what are the total "
        "units ordered and the total amount paid? Return units, cents.",
        expected=((1484, 1383715),),
        reference_sql="""
            WITH chosen_orders AS (
                SELECT o.order_id
                FROM orders o
                JOIN customers c ON o.customer_id = c.customer_id
                WHERE NOT c.is_test
                    AND o.ordered_at >= '2025-01-01'
                    AND o.ordered_at < '2025-04-01'
            )
            SELECT
                (SELECT SUM(quantity) FROM order_items
                 WHERE order_id IN (SELECT order_id FROM chosen_orders)) AS units,
                (SELECT SUM(amount_cents) FROM payments
                 WHERE order_id IN (SELECT order_id FROM chosen_orders)) AS cents;
        """,
    ),
    Question(
        id="S3",
        kind="silent",
        text="On average, how many orders does a customer have, including "
        "customers with none, to 2 decimals?",
        expected=((6.01,),),
        reference_sql="""
            WITH orders_per_customer AS (
                SELECT c.customer_id, COUNT(o.order_id) AS customer_orders
                FROM customers c
                LEFT JOIN orders o ON o.customer_id = c.customer_id
                WHERE NOT c.is_test
                GROUP BY c.customer_id
            )
            SELECT ROUND(AVG(customer_orders), 2)
            FROM orders_per_customer;
        """,
        held_out=True,
    ),
    Question(
        id="S4",
        kind="silent",
        text="What is the average line value total per order, across all "
        "orders, in cents?",
        expected=((23286,),),
        reference_sql="""
            WITH order_totals AS (
                SELECT i.order_id, SUM(
                    i.quantity * i.unit_price_cents * (1 - COALESCE(i.discount_percent, 0) / 100.0)
                ) AS order_total
                FROM order_items i
                JOIN orders o ON i.order_id = o.order_id
                JOIN customers c ON o.customer_id = c.customer_id
                WHERE NOT c.is_test
                GROUP BY i.order_id
            )
            SELECT ROUND(AVG(order_total)) AS average_order_total
            FROM order_totals;
        """,
    ),
    Question(
        id="S5",
        kind="silent",
        text="How many orders contain at least 2 different products?",
        expected=((774,),),
        reference_sql="""
            WITH products_per_order AS (
                SELECT i.order_id, COUNT(DISTINCT i.product_id) AS products
                FROM order_items i
                JOIN orders o ON i.order_id = o.order_id
                JOIN customers c ON o.customer_id = c.customer_id
                WHERE NOT c.is_test
                GROUP BY i.order_id
            )
            SELECT COUNT(*) AS count
            FROM products_per_order
            WHERE products >= 2;
        """,
    ),
    Question(
        id="S6",
        kind="silent",
        text="How many orders were placed in June 2025?",
        expected=((99,),),
        reference_sql="""
            SELECT COUNT(*) AS count
            FROM orders o
            JOIN customers c ON o.customer_id = c.customer_id
            WHERE NOT c.is_test
                AND o.ordered_at >= '2025-06-01'
                AND o.ordered_at < '2025-07-01';
        """,
        held_out=True,
    ),
)
