# Question-to-query writer

You ask a question in plain English. A model writes a database query in SQL (Structured Query Language) to answer it, then reviews its own query and corrects it. Reviewing your own work like this is called **reflection**.

![Animation: the first query finds 0 completed orders because it guesses the wrong status code. The model sees the result, corrects the code, and the second query finds 693.](docs/loop.svg)

## What this project wants to find out

The program is small. The real product is the experiment around it: **does reflection help, on which kinds of mistake, and what does it cost?**

To find out, the same questions go through three versions of the program:

| Version | What the model sees when it reviews its query | Status |
|---|---|---|
| A. No reflection | nothing, the first query is final | built |
| B. Model alone | the question, notes about the tables, and its own query | built |
| C. Real feedback | the same, plus the real result or error from the database | in progress |

The animation shows the goal of version C.

## How the loop decides when to stop

The model gives a verdict, but plain code makes the decision. It checks these rules in order:

```mermaid
flowchart TD
    Q([Question]) --> W[Model writes a query]
    W --> R[Run the query<br/>version B skips this]
    R --> L{2 rewrites<br/>used?}
    L -- yes --> S4([Stop: round_limit])
    L -- no --> V[Model reviews its query]
    V --> F{Did the model<br/>call fail?}
    F -- yes --> S1([Stop: model_failed])
    F -- no --> A{Accepted, and the<br/>query had no error?}
    A -- yes --> S2([Stop: accepted])
    A -- no --> T{Was this query<br/>already tried?}
    T -- yes --> S3([Stop: repeated_query])
    T -- no --> R
```

The program then compares the last query's result with the expected answer. The model never sees the expected answer.

## Results so far

These are single runs on the 15 practice questions, with the model `claude-haiku-5-5`. Another 5 questions are kept aside for the final test.

| Version | Correct | Fixed by review | Broken by review | Cost |
|---|---|---|---|---|
| A. No reflection | 9 of 15 | n/a | n/a | $0.0051 |
| B. Model alone | 9 of 15 | 0 | 0 | $0.0133 |

In version B, the model accepted all six of its wrong queries. Four of them guessed a status word such as `'completed'`, and without seeing any result the model could not notice.

## Run it

You need [uv](https://docs.astral.sh/uv/) and an Anthropic API (application programming interface) key. Put the key in a file named `python/.env`, which git ignores:

```text
ANTHROPIC_API_KEY=your-key
```

Run the tests. They use a fake model, so they cost nothing:

```bash
cd python
uv run pytest
```

Run one version on the practice questions. This makes paid calls:

```bash
uv run --env-file .env evaluate B
```

It prints one line per question, then a summary, and saves every query and critique in `python/results/`.

## Where to look

- [`PLAN.md`](PLAN.md): the full design and the build steps
- [`python/src/q2q/reflect.py`](python/src/q2q/reflect.py): the loop and its stop rules
- [`python/src/q2q/prompts.py`](python/src/q2q/prompts.py): what the model is told
- [`python/eval/questions.py`](python/eval/questions.py): the 20 questions
