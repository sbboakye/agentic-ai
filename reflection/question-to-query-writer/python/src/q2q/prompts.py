"""Pure: build the text we send to the model.

Never put a reference query, an expected answer, or a status or payment code here.
"""

from dataclasses import dataclass

from q2q.describe import describe, describe_text_columns
from q2q.domain import RunState, Table, TextColumn


@dataclass(frozen=True, slots=True)
class Briefing:
    """What the model is told about one database."""

    dialect: str  # the kind of SQL to write, such as "DuckDB"
    notes: str  # the tables and the business rules
    edge_cases: str  # completes the check "Does it handle ... correctly?"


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

SHOP = Briefing(
    dialect="DuckDB",
    notes=SCHEMA_NOTES,
    edge_cases="nulls, the first and last day of a date range, and test customers",
)


def describe_table(table: Table) -> str:
    """One line for a table, such as: visits(id BIGINT, day DATE)"""
    columns = ", ".join(f"{column.name} {column.type}" for column in table.columns)
    return f"{table.name}({columns})"


def brief(dialect: str, tables: tuple[Table, ...], rules: str) -> Briefing:
    """Describe any database. The rules are the facts that its tables cannot show."""
    lines = [f"Database: {dialect}.", ""]
    for table in tables:
        lines.append(describe_table(table))
    if rules.strip():
        lines.extend(["", "Rules:", rules.strip()])
    return Briefing(
        dialect=dialect,
        notes="\n".join(lines) + "\n",
        edge_cases="nulls, and the first and last day of a date range,",
    )


def draft_prompt(
    briefing: Briefing, text_columns: tuple[TextColumn, ...] = ()
) -> str:
    """The system prompt for the first draft. The question is sent separately.

    Only version D passes text columns. It lists the same values that version C
    shows after an empty result, in the same words.
    """
    values = f"\n{describe_text_columns(text_columns)}\n" if text_columns else ""
    return f"""\
Write a {briefing.dialect} SQL query that answers the user's question about the database below.
Write exactly one SELECT statement. It may start with WITH or CTE.

{briefing.notes}{values}"""


def review_prompt(briefing: Briefing) -> str:
    """The system prompt for a review. Versions B and C must use the same one."""
    return f"""\
Review a {briefing.dialect} SQL query that was written to answer the user's question about the
database below. The user message has the question and every query tried so far.
Review the last query.

Reply in this order:
1. critique: go through the checks below and say what you find. Be specific and brief.
2. verdict: "accept" if the query is right, "revise" if it is wrong.
3. sql: if you accept, the same query, unchanged. If you revise, a complete corrected
   query that has not been tried yet. It must be exactly one SELECT statement, which
   may start with WITH.

Checks:
- Does the query answer the exact question, with the right columns in the right order?
- Could a join count the same row twice?
- Does it handle {briefing.edge_cases}
  correctly?

If the query is already right, accept it. Do not rewrite it for style, and do not
invent problems.

{briefing.notes}"""


def review_message(
    state: RunState, text_columns: tuple[TextColumn, ...] = ()
) -> str:
    """The user message for a review: the question, then every attempt in order.

    Version C has a result for each attempt. Version B has none, so none is shown.
    """
    parts = [f"Question: {state.question}"]
    for number, attempt in enumerate(state.attempts, start=1):
        parts.append(f"Query {number}:\n{attempt.sql}")
        feedback = describe(attempt.observation, text_columns)
        if feedback:
            parts.append(f"Result of query {number}:\n{feedback}")
        if attempt.critique is not None:
            parts.append(f"Critique of query {number}:\n{attempt.critique}")
    return "\n\n".join(parts)
