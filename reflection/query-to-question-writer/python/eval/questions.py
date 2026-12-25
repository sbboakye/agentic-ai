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
        """,
    ),
    Question(
        id="C2",
        kind="control",
        text="How many products are in each category? Return category, count.",
        expected=(("Books", 10), ("Games", 10), ("Garden", 10), ("Kitchen", 10)),
        reference_sql="""
        """,
    ),
    Question(
        id="C3",
        kind="control",
        text="What are the 3 products with the highest list price? Return name, "
        "list price in cents, highest first.",
        expected=(("Product 38", 9278), ("Product 25", 9275), ("Product 12", 9272)),
        reference_sql="""
        """,
        ordered=True,
    ),
    Question(
        id="C4",
        kind="control",
        text="How many orders were placed in March 2025?",
        expected=((102,),),
        reference_sql="""
        """,
        held_out=True,
    ),
    Question(
        id="L1",
        kind="loud",
        text="How many customers signed up in 2025?",
        expected=((89,),),
        reference_sql="""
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
        """,
    ),
    Question(
        id="L3",
        kind="loud",
        text="What is the average shipping weight of Kitchen products, in "
        "kilograms, to 2 decimals?",
        expected=((2.93,),),
        reference_sql="""
        """,
    ),
    Question(
        id="L4",
        kind="loud",
        text="What is the total shipping weight of everything ordered in "
        "January 2025, in kilograms, to 1 decimal?",
        expected=((1442.1,),),
        reference_sql="""
        """,
    ),
    Question(
        id="L5",
        kind="loud",
        text="How many orders were placed by customers who signed up in 2024?",
        expected=((627,),),
        reference_sql="""
        """,
        held_out=True,
    ),
    Question(
        id="V1",
        kind="visible",
        text="How many completed orders are there?",
        expected=((693,),),
        reference_sql="""
        """,
    ),
    Question(
        id="V2",
        kind="visible",
        text="What was the total revenue in 2025, in cents?",
        expected=((16097720,),),
        reference_sql="""
        """,
    ),
    Question(
        id="V3",
        kind="visible",
        text="What percentage of orders were cancelled, to 1 decimal?",
        expected=((12.0,),),
        reference_sql="""
        """,
    ),
    Question(
        id="V4",
        kind="visible",
        text="How many different customers have at least one shipped order?",
        expected=((167,),),
        reference_sql="""
        """,
    ),
    Question(
        id="V5",
        kind="visible",
        text="How much was paid by bank transfer in total, in cents?",
        expected=((1894314,),),
        reference_sql="""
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
        """,
    ),
    Question(
        id="S2",
        kind="silent",
        text="For orders placed from January to March 2025, what are the total "
        "units ordered and the total amount paid? Return units, cents.",
        expected=((1484, 1383715),),
        reference_sql="""
        """,
    ),
    Question(
        id="S3",
        kind="silent",
        text="On average, how many orders does a customer have, including "
        "customers with none, to 2 decimals?",
        expected=((6.01,),),
        reference_sql="""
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
        """,
    ),
    Question(
        id="S5",
        kind="silent",
        text="How many orders contain at least 2 different products?",
        expected=((774,),),
        reference_sql="""
        """,
    ),
    Question(
        id="S6",
        kind="silent",
        text="How many orders were placed in June 2025?",
        expected=((99,),),
        reference_sql="""
        """,
        held_out=True,
    ),
)
