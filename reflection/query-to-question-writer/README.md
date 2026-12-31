# Question-to-query writer

You ask a question in plain English. A model writes a database query in SQL (Structured Query Language) to answer it, then reviews its own query and corrects it. Reviewing your own work like this is called **reflection**.

![Animation: the first query finds 0 completed orders because it guesses the wrong status code. The model sees the result, corrects the code, and the second query finds 693.](docs/loop.svg)

## What this project wants to find out

The program is small. The real product is the experiment around it: **does reflection help, on which kinds of mistake, and what does it cost?**

To find out, the same questions go through four versions of the program:

| Version | What the model sees when it reviews its query | Status |
|---|---|---|
| A. No reflection | nothing, the first query is final | built |
| B. Model alone | the question, notes about the tables, and its own query | built |
| C. Real feedback | the same, plus the real result or error from the database | built |
| D. Better first prompt | nothing, but the first prompt lists the values that the text columns hold | built |

The animation shows version C. Version D tests another explanation: if D does as well as C, the extra information helped, and not the review.

## Inside the program, function by function

This second animation follows one question through the real functions. Each colour is one file. The panel at the bottom shows how the data grows.

![Animation: ask gets a first query from the model. start runs it and builds the first state. Then step repeats: review_message turns the state into text, ask_for_review sends it to the model, and decide stops or runs the new query. At the end, grade_query compares the last result with the expected answer.](docs/internals.svg)

These are the moving parts, in the order they run:

| Function | File | What it does |
|---|---|---|
| `ask` | `cli.py` | sends the question to the model and gets the first query |
| `start` | `reflect.py` | runs the first query and builds the first `RunState` |
| `run_until_stopped` | `reflect.py` | repeats `step`, at most 2 times |
| `step` | `reflect.py` | gets one review, then calls `decide` |
| `review_message` | `prompts.py` | turns the state into text for the model |
| `describe` | `describe.py` | turns one query result into words |
| `decide` | `reflect.py` | stops the loop, or runs the new query |
| `grade_query` | `cli.py` | compares the last result with the expected answer |

### How the parts are connected

The loop in `reflect.py` never touches the model or the database itself. `evaluate` gives it functions that do. `make_step` stores two of them inside `step`:

```mermaid
flowchart LR
    E[evaluate] -->|creates| K[ask]
    E -->|creates| A[ask_for_review]
    E -->|chooses| F[feedback]
    K --> C[(Claude)]
    A --> C
    F -->|version B| N[no_feedback]
    F -->|version C| O[observe]
    O --> D[(DuckDB)]
    A --> M[make_step]
    F --> M
    M -->|returns| S[step]
    S --> R[run_until_stopped]

    classDef cli fill:#dbeafe,stroke:#2563eb,color:#1e3a8a
    classDef reflect fill:#ede9fe,stroke:#7c3aed,color:#4c1d95
    classDef model fill:#fce7f3,stroke:#be185d,color:#831843
    classDef database fill:#dcfce7,stroke:#15803d,color:#14532d
    class E,K,A,F,N,O cli
    class M,S,R reflect
    class C model
    class D database
```

`feedback` is the only difference between versions B and C. `no_feedback` never runs the query, so the reviewing model sees no result. The tests pass in fake functions, so they never call the real model.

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

These results cover the 15 practice questions, each run 3 times per version, with the model `claude-haiku-5-5`. Another 5 questions are kept aside for the final test.

| Version | Correct | Fixed | Broken | Cost per question |
|---|---|---|---|---|
| A. No reflection | 27 of 45 | n/a | n/a | $0.00033 |
| B. Model alone | 27 of 45 | 0 | 0 | $0.00085 |
| C. Real feedback | 45 of 45 | 18 | 0 | $0.00106 |
| D. Better first prompt | 39 of 45 | 12 | 0 | $0.00031 |

"Fixed" and "broken" compare each version with version A.

- **Reviewing alone did not help.** In version B, the model accepted every wrong query.
- **Four questions needed better information, not reflection.** They use a status code such as `CMP`. Version D got them right at the first try, because its first prompt lists the codes.
- **Two questions needed the real result.** They depend on an unusual date format. Only version C fixed them, after it saw an error or an empty result.

Three limits apply:

- The repeats gave nearly the same result each time, so the 18 fixes are really 6 questions.
- Every first query was right on the questions with silent mistakes, where a wrong result looks normal. The test therefore says nothing about fixing those.
- Version D did not show a sample date. With one, it might have matched version C.

The [full report](python/results/measure-2026-12-31-163707.md) has the scores by question type, the time and the effect of each rewrite.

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
uv run --env-file .env evaluate C
```

It prints one line per question, then a summary, and saves every query and critique in `python/results/`.

Run every version three times and write a report with four tables. This also makes paid calls:

```bash
uv run --env-file .env evaluate all
```

It saves a `measure-<date>.json` file, and the report next to it as a `.md` file. Write the report again from the saved results, for free:

```bash
uv run report results/measure-<date>.json
```

## Where to look

- [`PLAN.md`](PLAN.md): the full design and the build steps
- [`python/src/q2q/reflect.py`](python/src/q2q/reflect.py): the loop and its stop rules
- [`python/src/q2q/prompts.py`](python/src/q2q/prompts.py): what the model is told
- [`python/eval/questions.py`](python/eval/questions.py): the 20 questions
