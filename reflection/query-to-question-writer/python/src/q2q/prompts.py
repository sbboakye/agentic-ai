"""Pure: build the text we send to the model.

Never put a reference query, an expected answer, or a status or payment code here.
"""

# From appendix A of PLAN.md. Every version of the program gets the same notes.
SCHEMA_NOTES = """\
Database: DuckDB. Online shop. All orders are from 2025.

customers(customer_id, full_name, country_code, signed_up_on VARCHAR, is_test BOOLEAN)
products(product_id, product_name, category, list_price_cents, shipping_weight VARCHAR)
orders(order_id, customer_id, ordered_at TIMESTAMP, status VARCHAR)
order_items(order_id, line_number, product_id, quantity, unit_price_cents,
            discount_percent INTEGER, may be null)
payments(payment_id, order_id, method VARCHAR, amount_cents)

Rules:
- Ignore test customers, and everything they ordered or paid.
- status is a short code for: completed, shipped, cancelled, returned.
- An order can have several items and several payments.
- Line value = quantity * unit_price_cents, less discount_percent if there is one.
- Revenue = the total line value of completed orders.
- Return exactly the columns the question asks for, in that order.
- Amounts are in cents. Round them to the nearest whole cent.
"""


def draft_prompt() -> str:
    """The system prompt for the first draft. The question is sent separately."""
    return f"""\
Write a DuckDB SQL query that answers the user's question about the database below.
Write exactly one SELECT statement. It may start with WITH or CTE.

{SCHEMA_NOTES}"""
