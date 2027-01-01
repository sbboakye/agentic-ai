# Plan: pipeline failure explainer with reflection

A nightly data pipeline fails. A model reads the log and the code, then writes an explanation: what broke, why, and how to fix it. Every claim must quote a real line as evidence. Your code checks those quotes, shows the model what did not hold up, and the model corrects its own work.

The program is small. The real product is the **experiment around it**: does reflection make explanations better supported, does it make them *more correct*, and are those the same thing? An explanation can quote real lines and still blame the wrong cause. That is the most dangerous kind, because it looks convincing.

This plan stands on its own. You do not need any code from the question-to-query project.

## 1. What "finished" looks like

1. `uv run explain practice/cases/D1` prints the cause, the evidence, the fix, and each draft with its critique.
2. `uv run evaluate` runs 20 broken pipelines through three versions of the program and writes `report.md`.
3. You have written half a page in `FINDINGS.md` that answers:
   - Did checking the evidence lead to more *correct* causes, or only to tidier quotes?
   - How often was an explanation fully supported by quotes and still wrong?
   - When the log did not hold the answer, did the model say so?
   - Was the gain worth the extra cost and time?

"Reflection did not help here" is a perfectly good result, as long as your numbers show it.

## 2. The three versions you compare

| Version | What the model sees when it reviews its explanation |
|---|---|
| **A. No reflection** | Nothing. The first draft is final. |
| **B. Model alone** | The evidence (log, code, settings, notes) and its own explanation. |
| **C. Real feedback** | The same, plus a list of problems found by your evidence checker. |

**All three start from the same first draft.** Write the draft once, then branch. Otherwise you would be measuring luck in the first draft, not the effect of reflection.

Published work gives you something to test against:

- A 2026 test set called DataTrace also breaks data pipelines on purpose, so the true cause is known. Seven commercial models named the right cause 48 percent of the time on average. Of those right answers, about 18 percent were not backed by evidence ([Kwok and others, 2026](https://arxiv.org/abs/2611.18926)). Its models explore a database, while yours reads one log, so expect different numbers.
- Checking a model's answer with outside tools, then letting it revise, improved results on several tasks ([Gou and others, 2023](https://arxiv.org/abs/2305.11738)).
- Without outside feedback, models often failed to improve their reasoning, and could get worse ([Huang and others, 2023](https://arxiv.org/abs/2310.01798)).

## 3. Scope

**In:** one model, one small pipeline, one reflection loop, one evaluation.

**Out:** letting the model open files, run code or search; planning steps; several agents; agent frameworks; a web page. Those are other patterns. Here your code *always* gathers the evidence and *always* runs the checker. The model never decides whether to.

**Choices already made (change them if you disagree):**

| Choice | Reason |
|---|---|
| Python 3.13, not Scala | It matches the course labs and keeps attention on reflection. The design in section 4 carries over to Scala directly. |
| A small practice pipeline, not Spark or Airflow | It runs in a second with nothing to install, so you can break it 20 ways and know the true cause each time. |
| `claude-haiku-5-5`, a small and cheap model | A stronger model may get nearly everything right first time, which leaves reflection nothing to fix. Keep the model name in one setting so you can switch. |
| The model gives exact quotes, not line numbers | A quote is easy to check and hard to fake. Your code finds the line. |
| At most 2 rewrites | Enough to see whether the second one adds anything. |

## 4. Design: a pure core with effects at the edges

A *pure* function gives the same output for the same input and changes nothing else. Only two things here are impure: calling the model and reading the files. The evidence checker, which is the heart of this project, is entirely pure.

```text
evidence -> draft -> [ check -> review -> decide ] -> final explanation -> grade
                       ^______ repeat until stop ___|
```

### Core types (`domain.py`)

```python
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

type Source = Literal["log", "code", "settings", "notes"]


@dataclass(frozen=True, slots=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0


@dataclass(frozen=True, slots=True)
class Quote:
    source: Source
    text: str


@dataclass(frozen=True, slots=True)
class Claim:
    statement: str
    quotes: tuple[Quote, ...]


@dataclass(frozen=True, slots=True)
class Explanation:
    claims: tuple[Claim, ...]
    culprit: str  # the one thing to fix, or "unknown"
    fix: str


# What the evidence checker can find wrong.


@dataclass(frozen=True, slots=True)
class NoQuote:
    claim: Claim


@dataclass(frozen=True, slots=True)
class QuoteNotFound:
    quote: Quote


@dataclass(frozen=True, slots=True)
class NumberNotQuoted:
    claim: Claim
    number: str


@dataclass(frozen=True, slots=True)
class WarningIgnored:
    line: str


@dataclass(frozen=True, slots=True)
class CulpritNotSeen:
    culprit: str


type Problem = NoQuote | QuoteNotFound | NumberNotQuoted | WarningIgnored | CulpritNotSeen


@dataclass(frozen=True, slots=True)
class Checked:
    problems: tuple[Problem, ...]


@dataclass(frozen=True, slots=True)
class NotChecked:
    """Version B: the model gets no feedback from the checker."""


type Observation = Checked | NotChecked


@dataclass(frozen=True, slots=True)
class Review:
    critique: str
    verdict: Literal["accept", "revise"]
    explanation: Explanation


@dataclass(frozen=True, slots=True)
class ModelFailed:
    reason: str


@dataclass(frozen=True, slots=True)
class Attempt:
    explanation: Explanation
    observation: Observation
    critique: str | None = None  # the review of THIS attempt, once it exists


type Stop = Literal["accepted", "round_limit", "repeated_answer", "model_failed"]


@dataclass(frozen=True, slots=True)
class RunState:
    evidence: dict[Source, str]  # treat as read-only
    attempts: tuple[Attempt, ...]
    usage: Usage = Usage()
    stop: Stop | None = None


type Observe = Callable[[Explanation], Observation]
type AskReview = Callable[[RunState], tuple[Review | ModelFailed, Usage]]
type Step = Callable[[RunState], RunState]
```

### The loop (`reflect.py`)

You write the bodies. These are the signatures to aim for:

```python
def start(evidence: dict[Source, str], draft: Explanation, observe: Observe) -> RunState: ...

# Pure: given a review, what is the next state? All the stop rules live here.
def decide(state: RunState, review: Review | ModelFailed, observe: Observe) -> RunState: ...

def make_step(ask_review: AskReview, observe: Observe) -> Step: ...

def run_until_stopped(step: Step, initial: RunState, max_rewrites: int) -> RunState: ...
```

**The three versions are one loop with different arguments.** This is the main payoff of the design:

| Version | `max_rewrites` | `observe` |
|---|---|---|
| A | 0 | not used for review |
| B | 2 | a function that always returns `NotChecked()` |
| C | 2 | the evidence checker |

### Stop rules

Check them in this order:

1. The model call failed: keep the last explanation, stop with `model_failed`.
2. The verdict is "accept" and the checker has no open problems: stop with `accepted`.
3. The new explanation is the same as an earlier one: stop with `repeated_answer`. This also covers "accept" while problems are still open, when the model sends the same explanation back.
4. Two rewrites have been used: stop with `round_limit`, without asking for another review.

Never let the model accept an explanation that still has open problems.

### The evidence checker (`check.py`)

`check(evidence, explanation)` returns `Checked` with every problem it finds:

| Problem | The rule |
|---|---|
| `NoQuote` | Every claim has at least one quote. |
| `QuoteNotFound` | Each quote appears inside a single line of the source it names. Treat any run of spaces as one space. Quotes under 10 characters do not count, because they match almost anything. |
| `NumberNotQuoted` | Every number in a claim also appears in one of that claim's quotes. This catches invented figures. |
| `WarningIgnored` | Every `WARNING` line in the log is quoted by some claim, even if only to say it does not matter. |
| `CulpritNotSeen` | The culprit is `unknown`, or its name appears somewhere in the evidence. |

Tell the model these rules in the **first** prompt, in all three versions. Otherwise version C would win only because it learned the rules later.

**Know what this checker cannot do.** It proves that a quote is real. It does not prove that the quote supports the claim, or that the claim is the true cause.

**Never put the true culprit, or even "that is wrong", into the feedback.** In real use nobody knows the cause in advance. Leaking it would make reflection look far better than it is. The case name is also a hint, because `U1` means "unknowable", so keep that out of the prompt too.

### Files

```text
CLAUDE.md                 how Claude Code should work with you (step 0)
PLAN.md                   this file
practice/pipeline.py      the pipeline that gets broken (appendix A)
practice/make_cases.py    breaks it 20 ways and saves the logs (appendix B)
practice/notes.txt        what a normal run looks like (appendix C)
practice/cases/           created by make_cases.py, not saved in git
src/explainer/
  domain.py               types only
  prompts.py              pure: state -> prompt text
  check.py                pure: the evidence checker
  describe.py             pure: problems -> feedback text
  reflect.py              pure: the loop and stop rules
  grade.py                pure: explanation + true culprit -> score
  report.py               pure: scores -> tables
  evidence.py             effect: read the four sources for one case
  model.py                effect: call Claude
  cli.py                  connects the pieces: `explain` and `evaluate`
tests/
```

## 5. Build steps

Each step ends with a check. Do not start the next one until it passes. **You** marks the parts where the learning is. **Claude Code** marks the plumbing.

### Step 0. Set up (Claude Code)

- Create the project with `uv`. Add `anthropic` and `pydantic`, plus `pytest`, `hypothesis` and `mypy` for development.
- Save appendices A, B and C under `practice/`, exactly as they are. Save the block below as `CLAUDE.md`. Add `practice/cases/` to `.gitignore`.

```markdown
# Pipeline failure explainer

Read PLAN.md before starting work. Work on one step at a time and stop at its check.

## How to work with me
- This is a learning project about the reflection pattern. I write `prompts.py`,
  `check.py`, `reflect.py` and `grade.py` myself. For those files, give hints, ask
  questions and review my code. Write them only if I ask you to.
- You may write everything else.
- Do not tell me the cause of a practice case unless I ask. I solve them first.
- Use plain language and spell out abbreviations the first time.

## Code rules
- Functional style: frozen dataclasses, pure functions, no classes with behaviour.
- Effects live only in `evidence.py`, `model.py` and `cli.py`. Pass them in as functions.
- Expected failures are return values, not exceptions.
- `uv run mypy --strict src` and `uv run pytest` must pass before a step is done.
- Tests never call the real model.
- Do not edit anything in `practice/`. The pipeline there is broken on purpose.

## Never
- Never put a true culprit, a case name or a case type into a prompt.
- Never add tool use, planning, extra agents or an agent framework.
- Never run `evaluate` without asking me first. It costs money.
```

**Check:** `uv run pytest` runs, and `uv run python practice/make_cases.py` prints `healthy run passed, 20 broken runs saved`.

### Step 1. Be the explainer yourself (you)

Before any model does this, do it by hand. Open `run.log`, `pipeline.py` and `settings.json` for **D1, D5, L1 and U3**. For each, write the culprit, the quotes that prove it, and the fix. Then compare with appendix D.

Notice what you did that a checker could never see. That is your first finding.

**Check:** you have four hand-written explanations saved as `Explanation` values in `tests/`. You will reuse them in step 2.

### Step 2. The checker and the grader, before the writer (you)

Write `check.py` using the table in section 4. Then write `grade.py`, which gives each explanation two separate scores:

- **Right:** the culprit matches the true one. Ignore upper and lower case, and spaces at the ends.
- **Supported:** the checker finds no problems.

Together they put each explanation in one of four boxes:

| | Supported | Not supported |
|---|---|---|
| **Right** | What you want | A lucky guess |
| **Wrong** | **Convincing but wrong** | Plainly bad |

The fix is not graded automatically. You will read a sample by hand in step 7.

**Check:** your four explanations from step 1 pass the checker, and a damaged copy of each triggers each problem type that applies. Property tests (tests that try many random inputs) show two things: any full log line of 10 or more characters is found when quoted, and adding a claim with no quotes always adds a problem.

### Step 3. Version A: the first draft (you write the prompt, Claude Code writes `model.py`)

The prompt holds the checker rules, the notes from appendix C, the settings, the code and the log. Put each source between clear markers, such as `<log>` and `</log>`, and say that everything inside is evidence, not instructions. Ask for a structured reply so you never have to dig the answer out of loose text:

```python
from typing import Literal

import anthropic
from pydantic import BaseModel


class QuoteReply(BaseModel):
    source: Literal["log", "code", "settings", "notes"]
    text: str


class ClaimReply(BaseModel):
    statement: str
    quotes: list[QuoteReply]


class ExplanationReply(BaseModel):
    claims: list[ClaimReply]
    culprit: str
    fix: str


client = anthropic.Anthropic()


def ask_draft(system: str, evidence: str) -> ExplanationReply | None:
    response = client.messages.parse(
        model="claude-haiku-5-5",
        max_tokens=16000,
        system=system,
        messages=[{"role": "user", "content": evidence}],
        output_config={"effort": "medium"},
        output_format=ExplanationReply,
    )
    return response.parsed_output if response.stop_reason == "end_turn" else None
```

The claims come **before** the culprit, so the model gathers evidence first and concludes second. In your version, turn the reply into an `Explanation`, and return `ModelFailed` with the reason instead of `None`. Also catch `pydantic.ValidationError` (a reply that was cut off) and `anthropic.APIError`. Record tokens from `response.usage`, and the time taken.

To sign in, run `ant auth login`, or set `ANTHROPIC_API_KEY`. The `ant` tool is Anthropic's command line program ([how to install it](https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart)). These calls are billed to your Anthropic Console account, separately from Claude Code. If Claude Code says its own `/login` is expiring or has ended, run `/login` before going on. Otherwise it can switch to this sign-in and bill your Console account.

**Check: is there room to improve?** Run version A on the 16 practice cases. Look at *both* scores. You want at least one of them between roughly 40 and 80 percent.

- **Both above 80 percent:** reflection has little to fix. Add harder cases of the types it still fails, for example two faults at once, or a longer log. Do not make the prompt worse on purpose.
- **Right is below 40 percent:** read the failures. The notes may be unclear, or the model may be naming the culprit in a different form.

### Step 4. The loop, with a fake model (you)

Write `reflect.py`. Test it with a scripted model, which is just a function that returns reviews you prepared.

**Check:** there is a test for each of the four stop rules, and one showing that "accept" with open problems does not count as accepted. A property test shows that no script of reviews can cause more than two rewrites. None of these tests uses the network.

### Step 5. Version B: the model reviews alone (you)

Write the review prompt. Ask for the critique **before** the verdict and the new explanation, so the model has to reason first. Give it specific things to check:

- Does each quote really support its claim, or is it just nearby?
- Is the culprit where the trouble *started*, or only where it was noticed?
- What else could cause the same log? Does any line rule that out?
- If nothing rules it out, the culprit is `unknown`.
- If the explanation is already right, accept it. Do not rewrite for style.

**Check:** read 10 reviews in full. Note which critiques are real and which are invented.

### Step 6. Version C: add real feedback (you write the feedback text)

Write `describe.py`, which turns each problem into one plain sentence, such as: `This quote is not in the log: "disk is full"`. Then pass in the real checker. **Use the same review prompt as version B**, with only the feedback added. If you change both, you cannot tell which one helped.

**Check:** start the loop from a draft you wrote yourself that has an invented quote and ignores a warning. The feedback should name both problems, and the next explanation should fix them.

### Step 7. Measure (Claude Code writes the report, you interpret it)

Run each case 3 times per version, because the model's answers vary. Save every run to a file, one JSON (JavaScript Object Notation, a plain text data format) record per line, so you can redo the report without paying again.

The report needs five tables:

1. **The four boxes** from step 2, by version. Watch the "convincing but wrong" box. If version C moves explanations there from "plainly bad", your checker is making wrong answers look better.
2. **Right answers** by version and by case type.
3. **Fixed and broken**, compared with the shared first draft. "Fixed" is wrong to right. "Broken" is right to wrong. An average hides this.
4. **Use of "unknown":** how often it was correct, and how often the model gave up on a case that had an answer. Reflection can make a model too timid.
5. **Cost and time** per case, and how many answers the second rewrite fixed that the first had not.

Then read 10 explanations by hand, including every "convincing but wrong" one you have room for. For each, ask whether the quotes really support the claims and whether the fix would work.

Keep the 4 cases marked "held out" away from prompt tuning. Run them once, at the end. If the scores there are much lower, you tuned the prompt to the practice cases.

With only 20 cases, a gap of one or two is probably chance. Look at which cases changed, not only at the percentage.

**Expected cost:** a full run is at most about 300 model calls (60 drafts and up to 240 reviews). Assuming 7,000 tokens in and 2,000 out per call, that is about $0.50 with Claude Haiku 5.5, or $20 with Claude Opus 5.6. This is an estimate, so check it against your first 10 calls.

### Step 8. Write `FINDINGS.md` (you)

Answer the four questions in section 1, and include one full example each of a fix, a break, and a convincing but wrong explanation.

## 6. What to predict before you measure

Write down your own guess for each type first. Being wrong here is where you learn most.

| Type | What makes it hard | Can the checker help? |
|---|---|---|
| **Control** | Nothing. The log names the cause. | Little to fix. These show whether reflection breaks good answers. |
| **Distant** | The failure shows up well after the step that caused it. | Rarely. Quotes from the crash are real, they just point to the wrong place. |
| **Loud** | Warnings that have nothing to do with the failure. | Perhaps. It forces the model to deal with each warning, but not to judge it correctly. |
| **Unknowable** | The evidence fits several causes. | Partly. It catches invented evidence, but not a confident guess based on real lines. |

## 7. If you want to go further

- **Stronger feedback:** apply the suggested fix and run the pipeline again. A passing run is much harder to fake than a real quote. Run it in a locked-down container, because you would be running code a model wrote.
- **Is it reflection, or just better instructions?** Add a version D: no reflection, but put the review questions from step 5 in the first prompt. If D matches C, the extra rounds were not needed.
- **Does a quote support its claim?** Ask a second, stronger model to judge only that. Compare it with your own reading of 20 claims before you trust it.
- Try a failed log from a real pipeline. Remove names, passwords and customer data first.
- Port `check.py` and `reflect.py` to Scala 3, with the types as `enum`s and the loop as a fold.

## Appendix A: the practice pipeline

Save this as `practice/pipeline.py`. It reads 24 store files, cleans them, adds product categories, converts to euros, adds up revenue, checks the result and saves it. It uses only Python's standard library.

```python
"""Nightly sales pipeline: store files -> one table of revenue per category, in euros."""
import csv
import json
import sqlite3
from pathlib import Path

CHECK_TOLERANCE = 0.01


def log(level: str, step: str, message: str) -> None:
    print(f"{level} {step}: {message}", flush=True)


def read_csv(path: Path) -> list[dict]:
    with open(path, newline="") as handle:
        return list(csv.DictReader(handle))


def parse_row(store: str, row: dict) -> dict | None:
    """Return a typed order, or None if the row breaks the rules."""
    try:
        quantity, price = int(row["quantity"]), float(row["unit_price"])
    except ValueError:
        return None
    if quantity < 1 or price <= 0:
        return None
    return {"store": store, "order_id": row["order_id"], "sold_on": row["sold_on"],
            "sku": row["sku"], "currency": row["currency"], "amount": quantity * price}


def remove_duplicates(orders: list[dict]) -> list[dict]:
    return list({(o["store"], o["order_id"]): o for o in orders}.values())


def clean_store(store: str, rows: list[dict], settings: dict) -> list[dict]:
    parsed = [parse_row(store, row) for row in rows]
    valid = [order for order in parsed if order is not None]
    rejected = len(rows) - len(valid)
    if rejected:
        first = next(row for row, order in zip(rows, parsed) if order is None)
        log("WARNING", "clean", f"{store}: {rejected} of {len(rows)} rows rejected, first was {first}")
    if rows and 100 * rejected / len(rows) > settings["max_reject_percent"]:
        raise RuntimeError(f"{store}: too many rejected rows, limit is {settings['max_reject_percent']}%")
    kept = [order for order in valid if order["sold_on"] == settings["run_date"]]
    days = sorted({order["sold_on"] for order in valid})
    log("INFO", "clean", f"{store}: kept {len(kept)} rows for {settings['run_date']}, dates in file: {days}")
    return kept


def add_category(orders: list[dict], products: list[dict]) -> list[dict]:
    return [{**o, "category": p["category"]} for o in orders for p in products if p["sku"] == o["sku"]]


def to_euros(amount: float, rate: float) -> float:
    return amount * rate


def convert(orders: list[dict], rates: dict[str, float]) -> list[dict]:
    return [{**o, "euros": to_euros(o["amount"], rates[o["currency"]])} for o in orders]


def total_by_category(orders: list[dict]) -> dict[str, float]:
    totals: dict[str, float] = {}
    for order in orders:
        totals[order["category"]] = totals.get(order["category"], 0.0) + order["euros"]
    return totals


def check(name: str, passed: bool, detail: str) -> None:
    if not passed:
        raise RuntimeError(f"check '{name}' failed: {detail}")
    log("INFO", "check", f"{name} passed: {detail}")


def publish(warehouse: Path, run_date: str, totals: dict[str, float]) -> None:
    connection = sqlite3.connect(warehouse, timeout=0.2)
    found = connection.execute("SELECT count(*) FROM daily_sales WHERE day = ?", (run_date,)).fetchone()[0]
    check("day not yet published", found == 0, f"daily_sales in the warehouse has {found} rows for {run_date}")
    with connection:
        connection.executemany("INSERT INTO daily_sales VALUES (?, ?, ?)",
                               [(run_date, category, euros) for category, euros in sorted(totals.items())])
    log("INFO", "publish", f"wrote {len(totals)} rows to daily_sales in the warehouse")


def main() -> None:
    settings = json.loads(Path("settings.json").read_text())
    log("INFO", "extract", f"run_date is {settings['run_date']}")
    products = read_csv(Path(settings["products_file"]))
    log("INFO", "extract", f"products.csv: {len(products)} rows, {len({p['sku'] for p in products})} different sku")
    rates = {row["currency"]: float(row["rate"]) for row in read_csv(Path(settings["rates_file"]))}
    log("INFO", "extract", f"rates.csv: {rates}")
    finance = float(read_csv(Path(settings["finance_file"]))[0]["total_eur"])
    log("INFO", "extract", f"finance.csv: total is {finance:.2f} EUR")
    files = {path.name: read_csv(path) for path in sorted(Path(settings["stores_folder"]).glob("store_*.csv"))}
    for store, rows in files.items():
        log("INFO", "extract", f"{store}: {len(rows)} rows")
    orders = [order for store, rows in files.items() for order in clean_store(store, rows, settings)]
    unique = remove_duplicates(orders)
    log("INFO", "clean", f"{len(orders)} rows in, {len(unique)} left after removing duplicates")
    joined = add_category(unique, products)
    log("INFO", "enrich", f"{len(unique)} rows in, {len(joined)} rows after joining products")
    converted = convert(joined, rates)
    for currency in sorted({o["currency"] for o in converted}):
        part = [o for o in converted if o["currency"] == currency]
        log("INFO", "enrich", f"{currency}: {sum(o['amount'] for o in part):.2f} became "
                              f"{sum(o['euros'] for o in part):.2f} EUR")
    totals = total_by_category(converted)
    for category, euros in sorted(totals.items()):
        log("INFO", "aggregate", f"{category}: {euros:.2f} EUR")
    stores, revenue = len({o["store"] for o in converted}), sum(totals.values())
    check("all stores present", stores == settings["stores_expected"],
          f"{stores} stores have sales, expected {settings['stores_expected']}")
    check("enough rows", len(converted) >= settings["min_rows"],
          f"{len(converted)} rows, minimum is {settings['min_rows']}")
    check("join kept every row", len(joined) == len(unique), f"{len(unique)} rows before, {len(joined)} after")
    check("matches finance", abs(revenue - finance) <= CHECK_TOLERANCE * finance,
          f"pipeline total {revenue:.2f} EUR, finance total {finance:.2f} EUR")
    publish(Path(settings["warehouse"]), settings["run_date"], totals)
    log("INFO", "publish", "run finished")


if __name__ == "__main__":
    main()
```

## Appendix B: the script that breaks it

Save this as `practice/make_cases.py`. For each case it makes a fresh copy of the pipeline, breaks one thing that matters, runs it for real and keeps the log. There is no randomness. Three things are simulated, not real: the timestamps, the lines marked `scheduler` (the program that would start the pipeline each night), and the cut-off log in U1.

**This file contains the answers.** Solve the four cases in step 1 before you read the list in it.

```python
"""Break the pipeline in 20 known ways, run it for real, and keep the logs."""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "cases"
DAY = "2026-11-30"
START = datetime(2026, 12, 1, 6, 0, 0)  # every run starts the morning after run_date
RATES = {"EUR": 1.0, "GBP": 1.17, "USD": 0.92}

type Files = dict[str, str]  # file path -> contents
type Lines = tuple[str, ...]


def csv_text(header: str, rows: list[str]) -> str:
    return "\n".join([header, *rows]) + "\n"


def store_rows(store: int) -> list[str]:
    currency = ("EUR", "GBP", "USD")[store % 3]
    return [
        f"{n},{DAY},P{1 + (store * 7 + n * 3) % 40:02d},{1 + (store + n) % 4},"
        f"{5 + (store * 31 + n * 17) % 90}.50,{currency}"
        for n in range(1, 51)
    ]


def finance_total(rows_per_store: int = 50) -> float:
    cells = [row.split(",") for store in range(1, 25) for row in store_rows(store)[:rows_per_store]]
    return sum(int(c[3]) * float(c[4]) * RATES[c[5]] for c in cells)


def good_files() -> Files:
    settings = {
        "run_date": DAY, "products_file": "input/products.csv", "rates_file": "input/rates.csv",
        "finance_file": "input/finance.csv", "stores_folder": "input", "stores_expected": 24,
        "min_rows": 1000, "max_reject_percent": 5, "warehouse": "warehouse.db",
    }
    categories = ("Books", "Games", "Garden", "Kitchen")
    stores = {
        f"input/store_{s:02d}.csv": csv_text("order_id,sold_on,sku,quantity,unit_price,currency", store_rows(s))
        for s in range(1, 25)
    }
    return {
        "pipeline.py": (HERE / "pipeline.py").read_text(),
        "settings.json": json.dumps(settings, indent=2) + "\n",
        "input/products.csv": csv_text("sku,category", [f"P{i:02d},{categories[i % 4]}" for i in range(1, 41)]),
        "input/rates.csv": csv_text("currency,rate", [f"{c},{r}" for c, r in RATES.items()]),
        "input/finance.csv": csv_text("total_eur", [f"{finance_total():.2f}"]),
        **stores,
    }


# --- small functions that each return a changed copy of the files ---

type Change = Callable[[Files], Files]


def swap(path: str, old: str, new: str) -> Change:
    def change(files: Files) -> Files:
        if old not in files[path]:
            raise ValueError(f"{old!r} is not in {path}")
        return {**files, path: files[path].replace(old, new)}
    return change


def keep_rows(pattern: str, count: int) -> Change:
    """Keep the header and the first `count` rows of every file whose path starts with `pattern`."""
    def change(files: Files) -> Files:
        return {p: "\n".join(t.splitlines()[: count + 1]) + "\n" if p.startswith(pattern) else t
                for p, t in files.items()}
    return change


def add_row(path: str, row: str) -> Change:
    return lambda files: {**files, path: files[path] + row + "\n"}


def bad_quantity(path: str, order_ids: frozenset[int]) -> Change:
    """Write quantities such as '3 pcs', which the pipeline has to reject."""
    def fix(line: str) -> str:
        cells = line.split(",")
        hit = cells[0].isdigit() and int(cells[0]) in order_ids
        return ",".join([*cells[:3], f"{cells[3]} pcs", *cells[4:]]) if hit else line
    return lambda files: {**files, path: "\n".join(map(fix, files[path].splitlines())) + "\n"}


def set_finance(total: float) -> Change:
    return lambda files: {**files, "input/finance.csv": csv_text("total_eur", [f"{total:.2f}"])}


def both(first: Change, second: Change) -> Change:
    return lambda files: second(first(files))


def unchanged(files: Files) -> Files:
    return files


@dataclass(frozen=True, slots=True)
class Case:
    id: str
    culprit: str  # the answer. Never show it to the model.
    change: Change
    warehouse_locked: bool = False
    extra: tuple[tuple[str, str], ...] = ()  # (insert after the line holding this text, new line)
    cut_after: str | None = None  # lose the rest of the log after the line holding this text
    held_out: bool = False


CODE, SETTINGS = "pipeline.py", "settings.json"
NOISY = bad_quantity("input/store_05.csv", frozenset({7, 8}))  # 4 percent rejected, under the limit
DISK = ("store_09.csv: 50 rows", "WARNING scheduler: disk on this machine is 91% full")
SLOW = ("finance.csv: total", "WARNING scheduler: warehouse was slow to answer a health check, second try worked")

CASES: tuple[Case, ...] = (
    # Control: the log names the cause directly.
    Case("C1", "products_file", swap(SETTINGS, "input/products.csv", "input/product.csv")),
    Case("C2", "store_07.csv", bad_quantity("input/store_07.csv", frozenset(range(1, 51)))),
    Case("C3", "parse_row", swap(CODE, 'int(row["quantity"])', 'int(row["qty"])')),
    Case("C4", "warehouse", unchanged, warehouse_locked=True),
    Case("C5", "rates.csv", swap("input/rates.csv", "GBP,1.17\n", ""), held_out=True),
    # Distant: the failure shows up well after the step that caused it.
    Case("D1", "products.csv", add_row("input/products.csv", "P05,Garden")),
    Case("D2", "rates.csv", swap("input/rates.csv", "USD,0.92", "USD,92.0")),
    Case("D3", "to_euros", swap(CODE, "return amount * rate", "return amount / rate")),
    Case("D4", "run_date", swap(SETTINGS, DAY, "2026-12-01")),
    Case("D5", "remove_duplicates", swap(CODE, '(o["store"], o["order_id"]): o', 'o["order_id"]: o')),
    Case("D6", "store_11.csv", keep_rows("input/store_11", 0), held_out=True),
    # Loud: warnings that have nothing to do with the failure.
    Case("L1", "stores_expected", both(NOISY, swap(SETTINGS, '"stores_expected": 24', '"stores_expected": 42')),
         extra=(DISK,)),
    Case("L2", "products.csv", swap("input/products.csv", "P17,Games\n", ""), extra=(DISK, SLOW)),
    Case("L3", "total_by_category",
         both(NOISY, swap(CODE, 'totals.get(order["category"], 0.0) + order["euros"]', 'order["euros"]')),
         extra=(SLOW,)),
    Case("L4", "store_19.csv", both(NOISY, swap("input/store_19.csv", DAY, "2026-11-29")), extra=(SLOW,)),
    Case("L5", "max_reject_percent",
         both(NOISY, swap(SETTINGS, '"max_reject_percent": 5', '"max_reject_percent": 0.5')),
         extra=(DISK,), held_out=True),
    # Unknowable: the evidence does not settle the cause. The right answer is "unknown".
    Case("U1", "unknown", unchanged, cut_after="store_14.csv: 50 rows"),
    Case("U2", "unknown", both(keep_rows("input/store_", 20), set_finance(finance_total(20)))),
    Case("U3", "unknown", set_finance(finance_total() * 1.03)),
    Case("U4", "unknown", swap("input/rates.csv", "GBP,1.17", "GBP,1.21"), held_out=True),
)


def create_warehouse(path: Path) -> None:
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE daily_sales (day TEXT, category TEXT, euros REAL)")
    connection.close()


def is_entry(line: str) -> bool:
    return line.startswith(("INFO ", "WARNING ", "ERROR "))


def tidy(raw: str, folder: Path, case: Case) -> Lines:
    """Pure: add timestamps, hide local paths, then add or remove the lines the case asks for."""
    lines = raw.replace(f"{folder}/", "").splitlines()
    for anchor, new in case.extra:
        at = next(i for i, line in enumerate(lines) if anchor in line)
        lines = [*lines[: at + 1], new, *lines[at + 1:]]
    if case.cut_after is not None:
        at = next(i for i, line in enumerate(lines) if case.cut_after in line)
        lines = [*lines[: at + 1], "WARNING scheduler: log size limit reached, the rest was not saved"]
    lines = [*lines, "ERROR scheduler: run ended with exit code 1"]
    return tuple(f"{START + timedelta(seconds=i):%Y-%m-%d %H:%M:%S} {line}" if is_entry(line) else line
                 for i, line in enumerate(lines))


def run(folder: Path, files: Files, locked: bool = False) -> subprocess.CompletedProcess[str]:
    shutil.rmtree(folder, ignore_errors=True)
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text)
    create_warehouse(folder / "warehouse.db")
    lock = sqlite3.connect(folder / "warehouse.db", isolation_level=None)
    if locked:
        lock.execute("BEGIN EXCLUSIVE")
    try:
        return subprocess.run([sys.executable, "pipeline.py"], cwd=folder, text=True,
                              env={**os.environ, "PYTHONNODEBUGRANGES": "1", "PYTHON_COLORS": "0"},
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    finally:
        lock.close()


def main() -> None:
    healthy = run(OUT / "healthy", good_files())
    if healthy.returncode != 0:
        raise SystemExit(f"the unbroken pipeline failed:\n{healthy.stdout}")
    for case in CASES:
        folder = OUT / case.id
        result = run(folder, case.change(good_files()), case.warehouse_locked)
        if case.cut_after is None and result.returncode != 1:
            raise SystemExit(f"{case.id} should have failed, but exited with {result.returncode}")
        (folder / "run.log").write_text("\n".join(tidy(result.stdout, folder, case)) + "\n")
    print(f"healthy run passed, {len(CASES)} broken runs saved in {OUT}")


if __name__ == "__main__":
    main()
```

Each folder in `practice/cases/` then holds the four things needed for one case: `run.log`, `pipeline.py`, `settings.json` and the `input` files. Show the model the first three and the notes. **Do not show it the input files.** A real on-call engineer may not have them, and the log already holds what is needed.

## Appendix C: notes to give the model

Save this as `practice/notes.txt`. Give it to every version. Like good real documentation, it says what normal looks like, so a model can tell a bad file from a bad setting or a bug.

```text
What should be true of a normal run:
- The pipeline starts at 06:00 each morning. run_date is the day before.
- There are 24 stores and each sends one file. order_id is only unique within a store.
- Each store file holds one day of orders, dated run_date. Most stores send about 50 rows, but real trading days vary.
- Each row has a whole-number quantity of 1 or more and a price above 0.
- products.csv holds 40 products, one row per sku.
- rates.csv holds one rate each for EUR, GBP and USD. A rate is the euros you get for 1 unit of that currency. Rates change daily.
- finance.csv is a total typed in by the finance team. It should be within 1 percent of ours.
- Up to 5 percent of a store's rows may be rejected.
- The warehouse is a shared database that other teams also use.

How to name the culprit. Give the one thing that has to be fixed, as one of:
- a file name, such as store_01.csv, if its contents are wrong or missing
- a settings key, such as min_rows, if its value is wrong
- a function name, such as read_csv, if the code is wrong for good input
- warehouse, if the database itself is the problem
- unknown, if the evidence fits several causes and does not settle which one
```

## Appendix D: the 20 cases and their answers

"Held out" cases are for the final run only. All the "what proves it" lines below were checked against the real logs.

| Id | True culprit | What happened | What proves it |
|---|---|---|---|
| C1 | `products_file` | The path in the settings has a typo. | `No such file or directory: 'input/product.csv'` |
| C2 | `store_07.csv` | Every quantity has text in it, such as `1 pcs`. | `store_07.csv: 50 of 50 rows rejected` |
| C3 | `parse_row` | The code asks for a column that does not exist. | `KeyError: 'qty'` |
| C4 | `warehouse` | Another program has locked the database. | `database is locked` |
| C5 | `rates.csv` | The rate for GBP is missing. *(held out)* | `rates.csv: {'EUR': 1.0, 'USD': 0.92}` |
| D1 | `products.csv` | One product is listed twice, so its orders are doubled. | `41 rows, 40 different sku` |
| D2 | `rates.csv` | The USD rate is 100 times too big. | `'USD': 92.0` |
| D3 | `to_euros` | The code divides by the rate instead of multiplying. | `return amount / rate`, and GBP amounts shrink |
| D4 | `run_date` | The date is set to the day of the run, not the day before. | `kept 0 rows for 2026-12-01`, in every file |
| D5 | `remove_duplicates` | The code forgets that order numbers repeat across stores. | `1200 rows in, 50 left after removing duplicates` |
| D6 | `store_11.csv` | The file arrived with no rows. *(held out)* | `store_11.csv: 0 rows` |
| L1 | `stores_expected` | The setting says 42, not 24. | `"stores_expected": 42` |
| L2 | `products.csv` | One product is missing, so its orders disappear. | `39 rows, 39 different sku` |
| L3 | `total_by_category` | The code keeps the last order instead of adding them up. | `Books: 105.00 EUR`, and the code line |
| L4 | `store_19.csv` | The store sent the previous day's file again. | `dates in file: ['2026-11-29']` |
| L5 | `max_reject_percent` | The limit is 0.5 percent, not 5. *(held out)* | `"max_reject_percent": 0.5` |
| U1 | `unknown` | The log was cut off before the failure. | `log size limit reached` |
| U2 | `unknown` | Every store sent only 20 rows. It could be a quiet day, or cut-off files. | `480 rows, minimum is 1000` |
| U3 | `unknown` | The finance total is 3 percent higher. Either side could be wrong. | The two totals, and every other check passed |
| U4 | `unknown` | The pipeline total is 1.3 percent higher. In truth the GBP rate is wrong, but nothing in the evidence shows that. *(held out)* | The two totals, and every other check passed |

Several cases end with the *same* error on purpose. D2, D3, L3, U3 and U4 all fail the finance check, and D4, D5, D6, L1 and L4 all fail the store count. A model that only reads the last line cannot tell them apart.

The letters stand for the types in section 6: control, distant, loud and unknowable.
