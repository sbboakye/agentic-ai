# Design: the Snowflake plug

Status: built, and tested on `fakesnow` only. It has not run on real Snowflake.

## Goal

`ask` answers questions about a Snowflake database, through the same `Database` contract as DuckDB and SQLite. It is practice for a work project, where a plug for an internal service may replace this one.

**In:** the plug, tests on an imitation of Snowflake, and a script for one check on a real trial account.

**Out:** the plug for the work service, user accounts, a web page, and choosing relevant tables from a large database.

## Approaches

| Approach | Strength | Weakness |
|---|---|---|
| 1. Snowflake's own Python library | official, and has a time limit per query | we write the `SELECT` check ourselves |
| 2. DuckDB's Snowflake extension | reuses the gateway | made by the community, and needs a separate driver |
| 3. Snowflake's web interface for SQL | closer to calling a work service | more code for sign-in and results |

**Proposed: 1.** It is the most direct, and `fakesnow` can imitate it in tests.

## How it works

```text
ask --database snowflake:SHOP.PUBLIC --notes my-notes.md "How many orders last month?"
```

The address names one database and one schema (a named group of tables). `.env` holds the sign-in details: `SNOWFLAKE_ACCOUNT`, `SNOWFLAKE_USER`, `SNOWFLAKE_ROLE`, `SNOWFLAKE_WAREHOUSE` and `SNOWFLAKE_TOKEN`. The token is a programmatic access token, which Snowflake makes for programs. A missing name gives a clear message, and no message ever shows the token.

| Contract function | In Snowflake |
|---|---|
| `dialect` | `Snowflake` |
| `read_tables` | reads `information_schema.columns` for the schema |
| `read_text_columns` | one `SELECT DISTINCT` per text column |
| `run_query` | checks the query, then runs it with a time limit |

## Safety

The plug also runs `USE SECONDARY ROLES NONE` after it signs in. Otherwise Snowflake adds the rights of every other role that the user has.

Two layers protect the data:

1. **The Snowflake role can only read.** It needs `USAGE` on the database, the schema and the warehouse, and `SELECT` on the tables. This is the real protection.
2. **Our check refuses a query before it is sent.** `sqlglot`, a library that reads SQL, must find exactly one `SELECT`. It also refuses functions that start with `SYSTEM$`, because some of them can act on the account.

If `sqlglot` cannot read a query, we refuse it, and the model sees why. This may sometimes refuse a valid query.

The time limit is 60 seconds, not 5. Snowflake counts waiting time too, and a sleeping warehouse needs time to start.

## Changes to existing code

- **New:** `databases/snowflake.py`, `tests/test_snowflake.py`, and `sql/snowflake-setup.sql`, which creates the read-only role and a small practice table.
- **One new line** in `OPENERS`, in `databases/choose.py` and in `tests/test_contract.py`.
- **Two contract tests become less strict about capital letters,** because Snowflake returns `ORDER_ID` for `order_id`.
- **New packages:** `snowflake-connector-python` and `sqlglot`, plus `fakesnow` for tests only.

The loop, the prompts and the other plugs do not change.

## Testing

**On your computer, free:** the shared contract tests run on `fakesnow`, with one exception. `fakesnow` ignores time limits, so that test is skipped for it. Another test checks that we pass the limit to Snowflake's library.

**On a real trial account, later:** the same contract tests run against Snowflake, including the time limit. They run only when you ask for them. Until then, the plug is not proven on real Snowflake.

## What was checked

These checks used Python 3.14, `fakesnow` 0.15.1, `snowflake-connector-python` 5.4.0 and `sqlglot` 30.41.0, in a temporary environment:

- `fakesnow` answered queries, listed tables and columns, and returned an error for a wrong column.
- It refused two statements in one call, and counted past 1,000 rows with a recursive query.
- It ignored a 1-second limit: the query ran for 4.8 seconds and returned a result.
- The query check allowed ordinary Snowflake queries, and refused the changes, scripts and `SYSTEM$` functions we tried.

## Risks

- **Each `ask` costs Snowflake credit.** It runs one query per text column before the question. A large schema may be slow and expensive, so start with a small one.
- **The imitation is not Snowflake.** It may accept queries that Snowflake rejects, and its error messages are DuckDB's.
- **Names that need quotes may confuse the model.** A table named `"my table"` appears without its quotes.
- **Result rows and text values go to the model.** Use invented data until work approves more.
