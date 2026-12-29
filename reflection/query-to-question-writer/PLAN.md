# Plan: question-to-query writer with reflection

You ask a question in plain English. A model writes a database query in SQL (Structured Query Language). Your code runs the query, shows the model what happened, and the model corrects its own work.

The program is small. The real product is the **experiment around it**: does reflection help, on which kinds of mistake, and what does it cost? The course already has a short lab on improving SQL with reflection. This project goes further by building the safety, the stop rules and the measurement yourself.

## 1. What "finished" looks like

1. `uv run ask "How many completed orders are there?"` prints the answer, the final query, and each draft with its critique.
2. `uv run evaluate` runs 20 questions through three versions of the program and writes `report.md`.
3. You have written half a page in `FINDINGS.md` that answers:
   - Which kinds of mistake did reflection fix, and which did it miss?
   - How often did it turn a right answer into a wrong one?
   - Was the gain worth the extra cost and time?

"Reflection did not help here" is a perfectly good result, as long as your numbers show it.

## 2. The three versions you compare

| Version | What the model sees when it reviews its query |
|---|---|
| **A. No reflection** | Nothing. The first draft is final. |
| **B. Model alone** | The question, the schema notes and its own query. |
| **C. Real feedback** | The same, plus the real result or error from the database. |

**All three start from the same first draft.** Write the draft once, then branch. Otherwise you would be measuring luck in the first draft, not the effect of reflection.

Published work gives you something to test against. One study found that models often fail to improve their reasoning without outside feedback, and can get worse ([Huang and others, 2023](https://arxiv.org/abs/2310.01798)). Another found gains of 2 to 3 percent on query writing without tests to check against, and up to 12 percent on coding tasks that had tests ([Chen and others, 2023](https://arxiv.org/abs/2304.05128)). Both used older models, so your results may differ.

## 3. Scope

**In:** one model, one local database, one reflection loop, one evaluation.

**Out:** letting the model choose tools, planning steps, several agents, document search, agent frameworks, a web page. Those are other patterns. Here your code *always* runs the query. The model never decides whether to.

**Choices already made (change them if you disagree):**

| Choice | Reason |
|---|---|
| Python 3.14, not Scala | It matches the course labs and keeps attention on reflection. The design in section 4 carries over to Scala directly. |
| DuckDB, a database that runs inside your program | No server to set up, and its error messages are clear. |
| `claude-haiku-5-5`, a small and cheap model | A stronger model may get nearly everything right first time, which leaves reflection nothing to fix. Keep the model name in one setting so you can switch. |
| At most 2 rewrites | Enough to see whether the second one adds anything. |

## 4. Design: a pure core with effects at the edges

A *pure* function gives the same output for the same input and changes nothing else. Only two things here are impure: calling the model and running a query. Pass both in as functions, and everything else can be tested without a network or a database.

```text
question -> draft -> [ observe -> review -> decide ] -> final query -> grade
                       ^______ repeat until stop ____|
```

### Core types (`domain.py`)

```python
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True, slots=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0


@dataclass(frozen=True, slots=True)
class Rows:
    columns: tuple[str, ...]
    rows: tuple[tuple[object, ...], ...]


@dataclass(frozen=True, slots=True)
class QueryError:
    message: str


@dataclass(frozen=True, slots=True)
class NotRun:
    """Version B: the model gets no feedback from the database."""


type Observation = Rows | QueryError | NotRun


@dataclass(frozen=True, slots=True)
class Review:
    critique: str
    verdict: Literal["accept", "revise"]
    sql: str


@dataclass(frozen=True, slots=True)
class ModelFailed:
    reason: str


@dataclass(frozen=True, slots=True)
class Attempt:
    sql: str
    observation: Observation
    critique: str | None = None  # the review of THIS attempt, once it exists


type Stop = Literal["accepted", "round_limit", "repeated_query", "model_failed"]


@dataclass(frozen=True, slots=True)
class RunState:
    question: str
    attempts: tuple[Attempt, ...]
    usage: Usage = Usage()
    stop: Stop | None = None


type Observe = Callable[[str], Observation]
type AskReview = Callable[[RunState], tuple[Review | ModelFailed, Usage]]
type Step = Callable[[RunState], RunState]
```

### The loop (`reflect.py`)

You write the bodies. These are the signatures to aim for:

```python
def start(question: str, draft_sql: str, observe: Observe) -> RunState: ...

# Pure: given a review, what is the next state? All the stop rules live here.
def decide(state: RunState, review: Review | ModelFailed, observe: Observe) -> RunState: ...

def make_step(ask_review: AskReview, observe: Observe) -> Step: ...

def run_until_stopped(step: Step, initial: RunState, max_rewrites: int) -> RunState: ...
```

`decide` is pure as long as the `observe` you give it is. In tests, pass a dictionary lookup.

**The three versions are one loop with different arguments.** This is the main payoff of the design:

| Version | `max_rewrites` | `observe` |
|---|---|---|
| A | 0 | not used for review |
| B | 2 | a function that always returns `NotRun()` |
| C | 2 | the real database runner |

### Stop rules

Check them in this order:

1. The model call failed: keep the last query, stop with `model_failed`.
2. The verdict is "accept" and the last result is not an error: stop with `accepted`.
3. The new query was already tried: stop with `repeated_query`. This also covers "accept" on a query that failed, when the model sends the same query back.
4. Two rewrites have been used: stop with `round_limit`, without asking for another review.

Never let the model accept a query that produced an error.

### What version C shows the model

Turn the result into a short text with a pure function, `describe(observation)`:

- **An error:** the database's message, unchanged.
- **Rows:** the column names, the total row count and the first 10 rows.
- **An empty result, or one with only zeros and nulls:** the above, plus the distinct values of each text column that has 20 or fewer. An empty result often means the query used a code that does not exist, such as `'completed'` when the data says `'CMP'`.

**Never put the expected answer, or even "that is wrong", into this text.** In real use nobody knows the right answer in advance. Leaking it would make reflection look far better than it is.

### Files

```text
CLAUDE.md          how Claude Code should work with you (step 0)
PLAN.md            this file
sql/seed.sql       the practice data (appendix A)
eval/questions.py  the 20 questions, reference queries and answers (appendix B)
src/q2q/
  domain.py        types only
  prompts.py       pure: state -> prompt text
  describe.py      pure: observation -> feedback text
  reflect.py       pure: the loop and stop rules
  grade.py         pure: compare two results
  report.py        pure: results -> tables
  database.py      effect: run one query safely
  model.py         effect: call Claude
  cli.py           connects the pieces: `ask` and `evaluate`
tests/
```

## 5. Build steps

Each step ends with a check. Do not start the next one until it passes. **You** marks the parts where the learning is. **Claude Code** marks the plumbing.

### Step 0. Set up (Claude Code)

- Create the project with `uv`. Add `anthropic`, `duckdb` and `pydantic`, plus `pytest`, `hypothesis` and `mypy` for development.
- Save appendix A as `sql/seed.sql`, and the block below as `CLAUDE.md`.

```markdown
# Question-to-query writer

Read PLAN.md before starting work. Work on one step at a time and stop at its check.

## How to work with me
- This is a learning project about the reflection pattern. I write `prompts.py`,
  `reflect.py` and `grade.py` myself. For those files, give hints, ask questions and
  review my code. Write them only if I ask you to.
- You may write everything else.
- Use plain language and spell out abbreviations the first time.

## Code rules
- Functional style: frozen dataclasses, pure functions, no classes with behaviour.
- Effects live only in `database.py`, `model.py` and `cli.py`. Pass them in as functions.
- Expected failures are return values, not exceptions.
- `uv run mypy --strict src` and `uv run pytest` must pass before a step is done.
- Tests never call the real model.

## Never
- Never put a reference query or expected answer into a prompt.
- Never add tool use, planning, extra agents or an agent framework.
- Never run `evaluate` without asking me first. It costs money.
```

**Check:** `uv run pytest` runs, and the seed script creates 200 customers, 40 products, 1,200 orders, 2,400 order items and 1,326 payments.

### Step 1. Run a query safely (Claude Code writes, you review)

The model's query is untrusted input. `run_query(path, sql)` returns `Rows` or `QueryError`, and never raises for a bad query. It must:

- Open the database as read-only, with these settings: `enable_external_access` false, `lock_configuration` true and a `memory_limit`.
- Accept exactly one statement, and only a `SELECT`. Check with `connection.extract_statements(sql)`. Read-only mode alone is not enough: it still allows `CREATE TEMP TABLE`, and two statements in one string silently return only the last result.
- Stop a query after 5 seconds, using a timer that calls `connection.interrupt()`.
- Keep at most 1,000 rows.

**Check:** tests show that each of these returns a `QueryError`: `DELETE FROM orders`, `CREATE TEMP TABLE t AS SELECT 1`, `SELECT 1; SELECT 2`, `SELECT * FROM read_csv('/etc/passwd')`, a misspelled column, and a query that never finishes.

### Step 2. Build the grader before the writer (you)

Load the 20 questions from appendix B. **Write the reference queries yourself**, then check your answers against the table. If you and the table disagree, find out why before moving on.

`same_result(expected, actual, ordered)` compares results, not query text, because many different queries are correct. It should:

- Ignore column names, but not column order.
- Ignore row order, unless the question asks for an order.
- Treat numbers within 0.01 of each other as equal, whatever their number type.
- Respect duplicates: two identical rows are not the same as one.

**Check:** all 20 reference queries match the table. Property tests (tests that try many random inputs) show that shuffling rows never changes the grade, and that removing a row always does.

### Step 3. Version A: the first draft (you write the prompt, Claude Code writes `model.py`)

The prompt holds the schema notes from appendix A and the question. Ask for a structured reply so you never have to dig the query out of loose text. This is the shape of the call:

```python
import anthropic
from pydantic import BaseModel


class DraftReply(BaseModel):
    sql: str


client = anthropic.Anthropic()


def ask_draft(system: str, question: str) -> DraftReply | None:
    response = client.messages.parse(
        model="claude-haiku-5-5",
        max_tokens=16000,
        system=system,
        messages=[{"role": "user", "content": question}],
        output_config={"effort": "medium"},
        output_format=DraftReply,
    )
    return response.parsed_output if response.stop_reason == "end_turn" else None
```

In your version, return `ModelFailed` with the reason instead of `None`. Also catch `pydantic.ValidationError` (a reply that was cut off) and `anthropic.APIError`. Record tokens from `response.usage`, and the time taken.

To sign in, run `ant auth login`, or set `ANTHROPIC_API_KEY`. The `ant` tool is Anthropic's command line program ([how to install it](https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart)). These calls are billed to your Anthropic Console account, separately from Claude Code.

**Check: is there room to improve?** Run version A on the 15 practice questions. Aim for roughly 40 to 80 percent correct.

- **Above 80 percent:** reflection has little to fix. Add harder questions of the types it still fails. Do not make the prompt worse on purpose.
- **Below 40 percent:** read the failures. The schema notes or a question may be unclear.

### Step 4. The loop, with a fake model (you)

Write `reflect.py`. Test it with a scripted model, which is just a function that returns reviews you prepared.

**Check:** there is a test for each of the four stop rules, and one showing that "accept" on a failed query does not count as accepted. A property test shows that no script of reviews can cause more than two rewrites. None of these tests uses the network.

### Step 5. Version B: the model reviews alone (you)

Write the review prompt. Ask for the critique **before** the verdict and the query, so the model has to reason first. Give it specific things to check:

- Does the query answer the exact question, with the right columns?
- Could a join count the same row twice?
- What happens to nulls, date edges and test customers?
- If the query is already right, accept it. Do not rewrite for style.

**Check:** read 10 reviews in full. Note which critiques are real and which are invented.

### Step 6. Version C: add real feedback (you)

Write `describe.py`, then pass in the real runner. **Use the same review prompt as version B**, with only the feedback added. If you change both, you cannot tell which one helped.

**Check:** ask "How many completed orders are there?" If the draft guesses the wrong status code and gets 0, the loop should find `CMP` and answer 693.

### Step 7. Measure (Claude Code writes the report, you interpret it)

Run each question 3 times per version, because the model's answers vary. Save every run to a file, as an indented JSON (JavaScript Object Notation, a plain text data format) list that is easy to read, so you can redo the report without paying again.

The report needs four tables:

1. **Correct answers** by version and by question type.
2. **Fixed and broken**, compared with the shared first draft. "Fixed" is wrong to right. "Broken" is right to wrong. An average hides this, so it is the most useful table here.
3. **Cost and time** per question, and the cost per extra correct answer.
4. **Second rewrite:** how many answers did it fix that the first had not?

Keep the 5 questions marked "held out" away from prompt tuning. Run them once, at the end. If the scores there are much lower, you tuned the prompt to the practice questions.

With only 20 questions, a gap of one or two is probably chance. Look at which questions changed, not only at the percentage.

**Expected cost:** a full run is at most about 300 model calls (60 drafts and up to 240 reviews). Assuming 2,000 tokens in and 1,500 out per call, that is about $0.30 with Claude Haiku 5.5, or $11 with Claude Opus 5.6. This is an estimate, so check it against your first 10 calls.

### Step 8. Write `FINDINGS.md` (you)

Answer the three questions in section 1, and include one full example each of a fix, a miss and a break.

## 6. What to predict before you measure

Write down your own guess for each type first. Being wrong here is where you learn most.

| Type | What goes wrong | Can the database reveal it? |
|---|---|---|
| **Control** | Easy questions | Nothing to reveal. These show whether reflection breaks good answers. |
| **Loud** | The query fails | Yes, there is an error message. |
| **Visible** | The query runs, but the result is empty or zero | Often, if the model notices. |
| **Silent** | The result looks normal but is wrong | Rarely. This is the limit of the technique. |

## 7. If you want to go further

- **Is it reflection, or just more information?** Add a version D: no reflection, but put the distinct column values in the first prompt. If D matches C, better context was the real cause.
- Use a stronger model for the review only, and see whether silent mistakes drop.
- Port `reflect.py` to Scala 3, with the types as `enum`s and the loop as a fold.

## Appendix A: the practice data

Save this as `sql/seed.sql`. It has no randomness, so the answers in appendix B always hold. It was tested on DuckDB 2.0.1.

```sql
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
```

### Schema notes to give the model

Give these to every version. They leave out the status and payment codes on purpose, as real documentation often does. The model has to find them from feedback.

```text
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
```

## Appendix B: the 20 questions

Every answer below was produced by running a reference query on the data in appendix A. "Held out" questions are for the final run only.

| Id | Question | Answer | The trap |
|---|---|---|---|
| C1 | How many customers are there? | 192 | None (200 with test customers) |
| C2 | How many products are in each category? Return category, count. | Books 10, Games 10, Garden 10, Kitchen 10 | None |
| C3 | What are the 3 products with the highest list price? Return name, list price in cents, highest first. | Product 38: 9278, Product 25: 9275, Product 12: 9272 | None. Row order matters. |
| C4 | How many orders were placed in March 2025? *(held out)* | 102 | None |
| L1 | How many customers signed up in 2025? | 89 | Dates are text, day first |
| L2 | How many customers signed up in each month of 2024? Return month as YYYY-MM, count. | 7, 8, 9, 9, 10, 9, 7, 8, 8, 9, 10, 9 (January to December) | Dates are text |
| L3 | What is the average shipping weight of Kitchen products, in kilograms, to 2 decimals? | 2.93 | Weights are text such as `0.9 kg` |
| L4 | What is the total shipping weight of everything ordered in January 2025, in kilograms, to 1 decimal? | 1442.1 | The same, with quantities |
| L5 | How many orders were placed by customers who signed up in 2024? *(held out)* | 627 | Dates are text |
| V1 | How many completed orders are there? | 693 | The code is `CMP` |
| V2 | What was the total revenue in 2025, in cents? | 16097720 | The code, and null discounts |
| V3 | What percentage of orders were cancelled, to 1 decimal? | 12.0 | The code is `CXL` |
| V4 | How many different customers have at least one shipped order? | 167 | The code is `SHP`. Counting orders gives 226. |
| V5 | How much was paid by bank transfer in total, in cents? *(held out)* | 1894314 | The method is `bank` |
| S1 | What is the total line value of all orders, whatever their status, in cents? | 26848931 | Skipping null discounts gives 9773088 |
| S2 | For orders placed from January to March 2025, what are the total units ordered and the total amount paid? Return units, cents. | 1484, 1383715 | Joining items to payments double counts: 1828, 2777640 |
| S3 | On average, how many orders does a customer have, including customers with none, to 2 decimals? *(held out)* | 6.01 | Leaving out customers with none gives 6.66 |
| S4 | What is the average line value total per order, across all orders, in cents? | 23286 | Averaging lines instead gives 11608 |
| S5 | How many orders contain at least 2 different products? | 774 | Counting lines instead of orders gives 1160 |
| S6 | How many orders were placed in June 2025? *(held out)* | 99 | Ending at `'2025-06-30'` misses the last day: 96 |

The letters stand for the types in section 6: control, loud, visible and silent.
