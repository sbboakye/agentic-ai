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
| C. Real feedback | the same, plus the real result or error from the database | built |

The animation shows version C.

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

These are single runs on the 15 practice questions, with the model `claude-haiku-5-5`. Another 5 questions are kept aside for the final test.

| Version | Correct | Fixed by review | Broken by review | Cost |
|---|---|---|---|---|
| A. No reflection | 9 of 15 | n/a | n/a | $0.0051 |
| B. Model alone | 9 of 15 | 0 | 0 | $0.0133 |
| C. Real feedback | 15 of 15 | 6 | 0 | $0.0160 |

In version B, the model accepted all six of its wrong queries. Four of them guessed a status word such as `'completed'`, and without seeing any result the model could not notice.

In version C, the model corrected all six. When a query finds nothing, the feedback also lists the real codes in the data, such as `CMP`. That list may explain much of the gain on those four questions. The other two were date problems, and the model solved them without the list.

One run is not proof, because the model's answers vary. The next step repeats every question three times.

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

## Where to look

- [`PLAN.md`](PLAN.md): the full design and the build steps
- [`python/src/q2q/reflect.py`](python/src/q2q/reflect.py): the loop and its stop rules
- [`python/src/q2q/prompts.py`](python/src/q2q/prompts.py): what the model is told
- [`python/eval/questions.py`](python/eval/questions.py): the 20 questions
