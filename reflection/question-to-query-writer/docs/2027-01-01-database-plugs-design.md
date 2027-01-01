# Design: replaceable databases

Status: built, with the changes listed in `2027-01-01-database-plugs-plan.md`.

## Goal

The main logic must not know which database it talks to. To support a new SQL (Structured Query Language) database, we add one file and change no loop code.

**In:** the contract, two database plugs, one shared set of tests, and a way to choose the database in `ask`.

**Out, for now:** databases that do not use SQL, Snowflake and Redshift plugs, a web page, user accounts, and choosing relevant tables from a very large database.

## Approaches

| Approach | Strength | Weakness |
|---|---|---|
| 1. Our own contract | each database can use its own safety features | one file per database |
| 2. SQLAlchemy, a Python database library | less code to connect and list tables | safety still differs per database |
| 3. DuckDB as a gateway | one SQL dialect for several databases | reaches only what DuckDB supports |

**Chosen: 1 and 3 together.** The contract is the only thing the main logic sees. The gateway is one plug that meets the contract.

## The contract

A frozen dataclass holds the functions that every database must provide:

```python
@dataclass(frozen=True, slots=True)
class Database:
    dialect: str  # the name the prompt uses, such as "DuckDB"
    read_tables: Callable[[], tuple[Table, ...]]
    read_text_columns: Callable[[], tuple[TextColumn, ...]]
    run_query: Callable[[Sql], QueryResult | QueryError]
```

`Table` is a new frozen dataclass: a table name, and the name and type of each column.

Every plug must keep these promises:

- It runs exactly one `SELECT` and refuses everything else.
- It cannot change data.
- It stops a query that runs longer than the time limit.
- It returns at most 1,000 rows.
- It returns a `QueryError` for a bad query. It raises an exception for a broken connection, because the model cannot fix that.
- It never puts a password in a result or an error message.

## The plugs

| Plug | Reaches | When |
|---|---|---|
| DuckDB file | the practice shop | now, by moving today's code |
| DuckDB gateway | SQLite | now, as proof that the contract works |
| DuckDB gateway | PostgreSQL, MySQL | next, each needs a test server |
| Direct | Snowflake, Redshift | when you need one |

The gateway attaches the database as read-only. It then blocks external access and locks the settings. This order matters, because the attach fails if the block comes first.

## Files

```text
src/q2q/domain.py              add Database and Table
src/q2q/databases/duckdb_file.py   today's database.py, moved
src/q2q/databases/gateway.py       attach another database through DuckDB
src/q2q/databases/choose.py        pick the plug from the database address
src/q2q/prompts.py             take the dialect, tables and rules as arguments
src/q2q/cli.py                 pass a Database to make_tools
tests/test_contract.py         the same tests, run on every plug
```

`reflect.py`, `grade.py`, `measure.py`, `describe.py` and `model.py` do not change.

`CLAUDE.md` says that effects live only in `database.py`, `model.py` and `cli.py`. That line changes to name the `databases/` folder.

## Using it

```text
ask --database sqlite:my.sqlite --notes my-notes.md "How many orders last month?"
```

- Without `--database`, `ask` uses the practice shop, as it does today.
- The notes file holds business rules, such as "revenue counts only completed orders". The program reads tables itself, but it cannot discover these rules.
- An address that contains a password comes from `.env`, never from the command line.

## The experiment stays valid

`evaluate` keeps using the DuckDB shop and its handwritten notes. A test checks that the shop prompts stay identical, character for character. The results in `FINDINGS.md` therefore still describe the code.

## Risks

- **Private data reaches the model.** Feedback contains result rows and text values. Get approval before you connect a work database.
- **The gateway may be slow on large tables.** DuckDB may copy many rows to your machine to join them. A direct plug avoids this.
- **The gateway can pass raw SQL through.** DuckDB has functions, such as `sqlite_query`, that send text straight to the attached database. For a server, the database user must also have read-only rights.
- **A query can read the database address.** `duckdb_databases()` shows it. The PostgreSQL plug must keep the password out of the address.
- **Types can change on the way.** In the test, a SQLite `decimal(10,2)` column arrived as `DOUBLE`, which is not exact.

## What was tested

These checks used DuckDB 2.0.1 and a temporary SQLite file:

- The gateway listed the tables and answered a query.
- It refused an `INSERT`, a CSV file, a second SQLite file, and a settings change.
- It stopped a long query after 1 second.

PostgreSQL, MySQL, Snowflake and Redshift were not tested.

## Order of work

1. Add the contract and move the DuckDB code behind it. All existing tests must pass.
2. Write the shared contract tests and run them on the DuckDB plug.
3. Make the prompts take the dialect, tables and rules as arguments.
4. Add the gateway with SQLite, and run the same contract tests on it.
5. Add `--database` and `--notes` to `ask`, and update the README.
