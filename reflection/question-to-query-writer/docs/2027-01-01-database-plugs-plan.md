# Replaceable Databases Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let `ask` answer questions about any SQL (Structured Query Language) database that has a plug, without changing the reflection loop.

**Architecture:** A frozen dataclass, `Database`, holds the functions every database must provide. Each plug returns one. The DuckDB file plug and the SQLite gateway plug share their query code, because both use a DuckDB connection.

**Tech Stack:** Python 3.14, DuckDB 2.0.1 with its `sqlite` extension, pytest, `mypy --strict`. No new Python packages.

**Spec:** `docs/2027-01-01-database-plugs-design.md`

All paths are relative to `python/`, unless they start with `../`. Run all commands from `python/`.

## Global Constraints

- Frozen dataclasses and pure functions. No classes with behaviour. Plain loops, not nested one-liners. Define a helper before the function that uses it.
- Expected failures are return values, not exceptions.
- Effects live only in `databases/`, `model.py` and `cli.py`.
- `uv run mypy --strict src` and `uv run pytest` must pass before a task is done.
- Tests never call the real model. Nobody runs `evaluate` or the paid `ask` command without asking Samuel first.
- Never put a reference query or expected answer into a prompt.
- The shop prompts stay identical, character for character.
- `reflect.py`, `grade.py`, `measure.py`, `describe.py` and `model.py` do not change.
- Limits: 5 seconds, 1,000 rows, 20 distinct text values, 1 GB of memory.
- Commit messages name no AI tool and have no `Co-Authored-By` line. Pushing needs Samuel's request.

## Changes from the design

Reading the code and testing SQLite showed three needs that the design missed:

- **One extra file, `databases/duckdb_shared.py`.** Both plugs need the same query code.
- **A `Briefing` dataclass for the prompts.** The review prompt mentions "test customers", which only the shop has. Each database needs its own wording there.
- **An `OpenFailed` value.** A mistyped file name must give a clear message, not a Python traceback.

Reading an address with a password from `.env` waits for the PostgreSQL plug. SQLite and DuckDB files have no password.

## Files

| File | Responsibility |
|---|---|
| `src/q2q/domain.py` | add `Column`, `Table`, `Database`, `OpenFailed` |
| `src/q2q/databases/duckdb_shared.py` | query, list tables and list text values over a DuckDB connection |
| `src/q2q/databases/duckdb_file.py` | open or create a DuckDB file |
| `src/q2q/databases/gateway.py` | open a SQLite file through DuckDB |
| `src/q2q/databases/choose.py` | turn an address into a `Database` |
| `src/q2q/prompts.py` | build prompts from a `Briefing` |
| `src/q2q/cli.py` | connect the pieces |
| `tests/test_contract.py` | the tests that every plug must pass |

## Review Focus

Each line names the task that tests it:

- **A mistyped file name or a file that is not a database:** a one-line message and exit code 1, before any paid call (tasks 4 and 5).
- **Text in SQLite that is not valid Unicode:** a `QueryError` from a query, and the column is left out of the text values (task 4).
- **A SQLite number column that contains words:** a `QueryError`, not a crash (task 4).
- **A path with an apostrophe, such as `it's.sqlite`:** it opens normally (task 4).
- **A database with no tables:** `ask` stops with a clear message, before any paid call (task 5).

---

### Task 1: The contract, with DuckDB behind it

**Files:**
- Modify: `src/q2q/domain.py`, `src/q2q/cli.py`, `CLAUDE.md`
- Create: `src/q2q/databases/__init__.py` (empty), `duckdb_shared.py`, `duckdb_file.py`
- Delete: `src/q2q/database.py`, after its code has moved
- Test: `tests/test_database.py`, `tests/test_cli.py`, `tests/test_questions.py`

**Interfaces produced:**

```python
# domain.py
@dataclass(frozen=True, slots=True)
class Column:
    name: str
    type: str

@dataclass(frozen=True, slots=True)
class Table:
    name: str
    columns: tuple[Column, ...]

@dataclass(frozen=True, slots=True)
class Database:
    """What every database must provide. tests/test_contract.py checks the promises."""
    dialect: str
    read_tables: Callable[[], tuple[Table, ...]]
    read_text_columns: Callable[[], tuple[TextColumn, ...]]
    run_query: Callable[[Sql], QueryResult | QueryError]

# databases/duckdb_shared.py
type Connect = Callable[[], duckdb.DuckDBPyConnection]
MAX_ROWS = 1000
MAX_TEXT_VALUES = 20
TIMEOUT_SECONDS = 5.0
def run_query(connect: Connect, sql: Sql, timeout_seconds: float) -> QueryResult | QueryError
def read_tables(connect: Connect) -> tuple[Table, ...]
def read_text_columns(connect: Connect) -> tuple[TextColumn, ...]
def make_database(connect: Connect, timeout_seconds: float) -> Database  # dialect "DuckDB"

# databases/duckdb_file.py
def create_database(path: Path, seed_sql: str) -> None
def open_duckdb_file(path: Path, timeout_seconds: float = TIMEOUT_SECONDS) -> Database

# cli.py
def make_tools(client: anthropic.Anthropic, database: Database) -> Tools
```

- [ ] **Step 1: Change the tests to the new interface.** In `test_database.py`, replace `run_query(path, sql)` with `open_duckdb_file(path).run_query(sql)`, and `read_text_columns(path)` with `open_duckdb_file(path).read_text_columns()`. Pass `timeout_seconds=0.3` to `open_duckdb_file` in the timeout test. Change the `observe` fixture in `test_cli.py` and the call in `test_questions.py` the same way. Keep every assertion.

- [ ] **Step 2: Add the test for `read_tables`** to `test_database.py`:

```python
def test_lists_tables_with_their_columns_in_order(shop: Path) -> None:
    tables = open_duckdb_file(shop).read_tables()

    names = [table.name for table in tables]
    assert names == ["customers", "order_items", "orders", "payments", "products"]
    assert tables[2].columns == (
        Column("order_id", "BIGINT"),
        Column("customer_id", "BIGINT"),
        Column("ordered_at", "TIMESTAMP"),
        Column("status", "VARCHAR"),
    )
```

- [ ] **Step 3: Run the tests.** Run `uv run pytest -q`. Expected: import errors that name `q2q.databases`.

- [ ] **Step 4: Move the code.** `duckdb_shared.py` gets the bodies of `_run_select`, `run_query`, `_quoted` and `read_text_columns`, with `connect()` in place of `duckdb.connect(...)`. `open_duckdb_file` supplies a `connect` that keeps today's read-only flag and three safety settings. Both listing functions read `duckdb_columns()` with this filter, so they see only the chosen database:

```sql
WHERE NOT internal
  AND database_name = current_database()
  AND schema_name = current_schema()
ORDER BY table_name, column_index
```

- [ ] **Step 5: Connect `cli.py`.** `create_shop(folder: str)` now returns `Database`. `make_tools` uses `database.run_query` as `observe`.

- [ ] **Step 6: Update `CLAUDE.md`.** The effects line becomes: "Effects live only in `databases/`, `model.py` and `cli.py`. Pass them in as functions."

- [ ] **Step 7: Check.** Run `uv run mypy --strict src && uv run pytest -q`. Expected: no type errors and 229 tests passed.

- [ ] **Step 8: Commit** with the message `Put the DuckDB code behind a database contract`.

---

### Task 2: The shared contract tests

**Files:**
- Create: `tests/test_contract.py`
- Modify: `tests/test_database.py`

**Interfaces:**
- Consumes: `Database`, `open_duckdb_file`, `create_database`
- Produces: `OPENERS: dict[str, Callable[[Path, float], Database]]`. Each opener creates the same small database in a folder and opens it with a time limit. A new plug adds one entry.

- [ ] **Step 1: Write the opener for DuckDB and the fixture.** The data is one table that every SQL database can hold:

```python
SEED = """
CREATE TABLE orders (order_id INTEGER, status VARCHAR, note VARCHAR);
INSERT INTO orders VALUES (1, 'CMP', NULL), (2, 'SHP', NULL), (3, 'CMP', NULL);
"""

@pytest.fixture(params=sorted(OPENERS))
def database(request: pytest.FixtureRequest, tmp_path: Path) -> Database:
    return OPENERS[request.param](tmp_path, 5)
```

- [ ] **Step 2: Write the contract tests.** Each one takes the `database` fixture:

| Test | Assertion |
|---|---|
| `test_answers_a_select` | the three order numbers come back, in order, with column `order_id` |
| `test_lists_its_tables` | one table, `orders`, with columns `order_id`, `status`, `note` in order |
| `test_lists_text_values` | exactly `(TextColumn("orders", "status", ("CMP", "SHP")),)` |
| `test_refuses_to_change_data` | `INSERT`, `UPDATE`, `DELETE`, `DROP TABLE` each give `QueryError`, and 3 rows remain |
| `test_refuses_two_statements` | `SELECT 1; SELECT 2` gives `QueryError` |
| `test_a_wrong_column_is_a_value` | `SELECT statuz FROM orders` gives a `QueryError` that contains `statuz` |
| `test_returns_at_most_1000_rows` | `BIG` returns exactly 1,000 rows |
| `test_stops_a_slow_query` | opened with 0.3 seconds, `SLOW` gives a `QueryError` that contains `longer than 0.3 seconds`, within 3 seconds |

`BIG` and `SLOW` use a recursive query, because `range()` exists only in some databases:

```python
COUNT = "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < {})"
BIG = COUNT.format(1500) + " SELECT i FROM n"
SLOW = COUNT.format(1_000_000_000) + " SELECT count(*) FROM n"
```

- [ ] **Step 3: Run them.** Run `uv run pytest tests/test_contract.py -v`. Expected: 8 passed, each with `[duckdb]` in its name. These tests describe code that already works, so first break `MAX_ROWS` by hand, see one test fail, and restore it.

- [ ] **Step 4: Keep the DuckDB-only tests** in `test_database.py`, such as file access, unusual names and the exact messages.

- [ ] **Step 5: Check and commit.** Run `uv run mypy --strict src tests && uv run pytest -q`. Expected: 237 passed. Message: `Add the tests that every database must pass`.

---

### Task 3: Prompts that fit any database

`prompts.py` is one of Samuel's files. He writes step 4 unless he asks for it to be written.

**Files:**
- Modify: `src/q2q/prompts.py`, `src/q2q/cli.py`
- Create: `tests/golden/draft.txt`, `tests/golden/draft_with_values.txt`, `tests/golden/review.txt`
- Test: `tests/test_prompts.py`, `tests/test_cli.py`

**Interfaces produced:**

```python
# prompts.py
@dataclass(frozen=True, slots=True)
class Briefing:
    """What the model is told about one database."""
    dialect: str
    notes: str       # tables and business rules
    edge_cases: str  # ends the sentence "Does it handle ... correctly?"

SHOP: Briefing  # dialect "DuckDB", notes SCHEMA_NOTES
def brief(dialect: str, tables: tuple[Table, ...], rules: str) -> Briefing
def draft_prompt(briefing: Briefing, text_columns: tuple[TextColumn, ...] = ()) -> str
def review_prompt(briefing: Briefing) -> str

# cli.py
def make_tools(client: anthropic.Anthropic, database: Database, briefing: Briefing) -> Tools
```

- [ ] **Step 1: Save today's prompts before any change.** Write the output of `draft_prompt()`, `draft_prompt(text_columns)` and `review_prompt()` to the three golden files. Use `TextColumn("orders", "status", ("CMP", "SHP"))` for the second.

- [ ] **Step 2: Write the failing tests.**

```python
def test_the_shop_prompts_never_change() -> None:
    text_columns = (TextColumn("orders", "status", ("CMP", "SHP")),)
    assert draft_prompt(SHOP) == (GOLDEN / "draft.txt").read_text()
    assert draft_prompt(SHOP, text_columns) == (GOLDEN / "draft_with_values.txt").read_text()
    assert review_prompt(SHOP) == (GOLDEN / "review.txt").read_text()

def test_a_briefing_lists_the_tables_and_the_rules() -> None:
    tables = (Table("visits", (Column("id", "BIGINT"), Column("day", "DATE"))),)
    assert brief("DuckDB", tables, "Count each visit once.").notes == (
        "Database: DuckDB.\n\n"
        "visits(id BIGINT, day DATE)\n\n"
        "Rules:\nCount each visit once.\n"
    )

def test_a_briefing_without_rules_has_no_rules_heading() -> None:
    tables = (Table("visits", (Column("id", "BIGINT"),)),)
    assert brief("DuckDB", tables, "").notes == "Database: DuckDB.\n\nvisits(id BIGINT)\n"

def test_other_databases_hear_nothing_about_the_shop() -> None:
    briefing = brief("Snowflake", (Table("visits", (Column("id", "INT"),)),), "")
    for prompt in (draft_prompt(briefing), review_prompt(briefing)):
        assert "Snowflake" in prompt
        for word in ("DuckDB", "customer", "orders"):
            assert word not in prompt
```

- [ ] **Step 3: Run them.** Run `uv run pytest tests/test_prompts.py -q`. Expected: an import error for `SHOP`.

- [ ] **Step 4: Change `prompts.py`.** `brief` strips spaces around `rules`, and sets `edge_cases` to `nulls, and the first and last day of a date range,`. `SHOP.edge_cases` is `nulls, the first and last day of a date range, and test customers`. The line break before `correctly?` stays in the template.

- [ ] **Step 5: Connect `cli.py`.** `evaluate` and `ask_question` both pass `SHOP`. Update the calls in `test_prompts.py` and `test_cli.py` to pass `SHOP`.

- [ ] **Step 6: Check and commit.** Run `uv run mypy --strict src tests && uv run pytest -q`. Expected: 241 passed. Message: `Let the prompts describe any database`.

---

### Task 4: The gateway, with SQLite

**Files:**
- Create: `src/q2q/databases/gateway.py`, `src/q2q/databases/choose.py`, `tests/test_gateway.py`, `tests/test_choose.py`
- Modify: `src/q2q/domain.py`, `src/q2q/databases/duckdb_shared.py`, `tests/test_contract.py`

**Interfaces:**
- Consumes: `make_database`, `open_duckdb_file`, `OPENERS`
- Produces:

```python
# domain.py
@dataclass(frozen=True, slots=True)
class OpenFailed:
    message: str

# databases/gateway.py
def open_sqlite(path: Path, timeout_seconds: float = TIMEOUT_SECONDS) -> Database

# databases/choose.py
def open_database(address: str) -> Database | OpenFailed
```

- [ ] **Step 1: Add `"sqlite"` to `OPENERS`.** Create the file with Python's built-in `sqlite3` module and the same `SEED`.

- [ ] **Step 2: Write the tests for awkward files** in `test_gateway.py`:

| Test | Setup | Assertion |
|---|---|---|
| `test_cannot_read_another_file` | a second SQLite file and a CSV file | `sqlite_scan` and `read_csv` on them give `QueryError` |
| `test_words_in_a_number_column_are_a_value` | `'oops'` in an `INTEGER` column | selecting it gives `QueryError` |
| `test_invalid_text_is_a_value` | `x'ff'` in a `TEXT` column | selecting it gives `QueryError` |
| `test_invalid_text_columns_are_left_out` | the same column, next to a valid one | `read_text_columns` returns only the valid one |
| `test_opens_a_path_with_an_apostrophe` | a file named `it's.sqlite` | `read_tables` lists its table |

- [ ] **Step 3: Write the tests for addresses** in `test_choose.py`. `open_database` returns a `Database` for `sqlite:<path>` and `duckdb:<path>`. It returns `OpenFailed` in these cases:

| Address | The message contains |
|---|---|
| `oracle:x` | `duckdb, sqlite` |
| `shop.sqlite` (no kind) | `duckdb, sqlite` |
| `sqlite:` (no path) | `path` |
| `sqlite:missing.sqlite` | `missing.sqlite` |
| `duckdb:missing.duckdb` | `missing.duckdb` |
| `sqlite:` plus a text file | `not a database` |

Also assert that a missing file is not created.

- [ ] **Step 4: Run the new tests.** Expected: import errors for `gateway` and `choose`.

- [ ] **Step 5: Implement `open_sqlite`.** The order of these statements matters, because an attach fails after external access is blocked:

```python
connection = duckdb.connect(config={"memory_limit": "1GB"})
connection.execute("INSTALL sqlite")
connection.execute("LOAD sqlite")
connection.execute(f"ATTACH '{escaped}' AS source (TYPE sqlite, READ_ONLY)")
connection.execute("USE source")
connection.execute("SET enable_external_access = false")
connection.execute("SET lock_configuration = true")
```

`escaped` doubles each apostrophe in the path. Close the connection if any statement raises. The first `INSTALL` downloads the extension to `~/.duckdb`, so it needs the internet once.

- [ ] **Step 6: Handle invalid text in `duckdb_shared.py`.** `run_query` also catches `UnicodeDecodeError` and returns a `QueryError`. `read_text_columns` skips a column that raises `UnicodeDecodeError` or `duckdb.Error`.

- [ ] **Step 7: Implement `open_database`.** Split the address at the first colon. Open the plug, then call `read_tables()` once to prove that it works. Turn a `duckdb.Error` into `OpenFailed`.

- [ ] **Step 8: Check and commit.** Run `uv run mypy --strict src tests && uv run pytest -q`. Expected: every contract test appears twice, as `[duckdb]` and `[sqlite]`, and all tests pass. Message: `Read SQLite databases through DuckDB`.

---

### Task 5: Choose a database in `ask`

**Files:**
- Modify: `src/q2q/cli.py`, `../README.md`, `../docs/2027-01-01-database-plugs-design.md`
- Test: `tests/test_cli.py`

**Interfaces consumed:** `open_database`, `OpenFailed`, `brief`, `SHOP`, `make_tools`

- [ ] **Step 1: Write the failing tests.** All use the fake model client in `test_cli.py`:

| Test | Assertion |
|---|---|
| `test_ask_uses_the_chosen_database` | with a small SQLite file, the answer shows its row, and the exit code is 0 |
| `test_ask_sends_the_tables_and_the_notes` | the system prompt contains the table line and the notes text, and not `customers` |
| `test_ask_without_a_database_uses_the_shop` | the system prompt equals `draft_prompt(SHOP)` |
| `test_ask_reports_a_missing_database` | exit code 1, the file name on the error output, and no client created |
| `test_ask_reports_a_database_without_tables` | exit code 1, `no tables` on the error output, and no client created |
| `test_ask_reports_missing_notes` | exit code 2, the notes path on the error output, and no client created |
| `test_notes_need_a_database` | `--notes` alone exits with code 2 |

- [ ] **Step 2: Run them.** Run `uv run pytest tests/test_cli.py -q`. Expected: the new tests fail with `unrecognized arguments`.

- [ ] **Step 3: Add the options to `ask_question`.** `--database ADDRESS` and `--notes FILE`. Check both before creating the model client. Without `--database`, the shop runs as it does today. The help text for `--database` says: "Result rows and text values from this database are sent to the model."

- [ ] **Step 4: Update the README.** Add a section, "Use another database", with the command, its expected output, the privacy sentence from step 3, and the four steps for adding a plug. In the wiring diagram, change the label `DuckDB` to `Database`. Update file names that moved.

- [ ] **Step 5: Mark the design as done.** Its status line becomes `Status: built.`

- [ ] **Step 6: Check.** Run `uv run mypy --strict src tests eval && uv run pytest -q`. Expected: no type errors, and all tests pass.

- [ ] **Step 7: Commit** with the message `Let ask use another database`.

- [ ] **Step 8: Ask Samuel** whether to try one real question on a SQLite file. It costs about $0.001, which is what the one earlier `ask` cost.
