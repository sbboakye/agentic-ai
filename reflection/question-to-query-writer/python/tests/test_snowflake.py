"""The parts of the Snowflake plug that the shared contract tests cannot check."""

from unittest.mock import MagicMock

import pytest
from snowflake.connector.errors import DatabaseError, OperationalError, ProgrammingError

from q2q.databases.snowflake import open_snowflake, refusal, snowflake_database
from q2q.domain import Database, OpenFailed, QueryError, Sql

SETTINGS = {
    "SNOWFLAKE_ACCOUNT": "my-account",
    "SNOWFLAKE_USER": "reader",
    "SNOWFLAKE_ROLE": "q2q_reader",
    "SNOWFLAKE_WAREHOUSE": "small",
    "SNOWFLAKE_TOKEN": "hidden-token",
}


@pytest.fixture
def connect(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """All the settings, and a stand-in for the function that signs in."""
    for name, value in SETTINGS.items():
        monkeypatch.setenv(name, value)
    fake = MagicMock()
    fake.return_value.cursor.return_value.execute.return_value.fetchall.return_value = []
    monkeypatch.setattr("snowflake.connector.connect", fake)
    return fake


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1;",
        "-- note\nWITH a AS (SELECT 1 AS n) SELECT n FROM a",
        "SELECT 1 UNION SELECT 2",
        "SELECT x:a.b::string FROM t, LATERAL FLATTEN(input => t.y)",
        "SELECT * FROM t QUALIFY ROW_NUMBER() OVER (PARTITION BY a ORDER BY b) = 1",
    ],
)
def test_allows_one_select(sql: str) -> None:
    assert refusal(Sql(sql)) is None


@pytest.mark.parametrize(
    ("sql", "reason"),
    [
        ("", "exactly one statement"),
        ("SELECT 1; SELECT 2", "exactly one statement"),
        ("DELETE FROM a", "Only a SELECT"),
        ("CREATE TABLE a AS SELECT 1", "Only a SELECT"),
        ("MERGE INTO a USING b ON a.x = b.x WHEN MATCHED THEN DELETE", "Only a SELECT"),
        ("CALL p()", "Only a SELECT"),
        ("EXECUTE IMMEDIATE $$ DROP TABLE a $$", "Only a SELECT"),
        ("USE ROLE ACCOUNTADMIN", "Only a SELECT"),
        ("SHOW TABLES ->> SELECT * FROM $1", "Only a SELECT"),
        ("BEGIN DROP TABLE a; END", "could not be read"),
        ("SELEC 1", "could not be read"),
        ("SELECT a, system$wait(5) FROM t", "SYSTEM$"),
        ("SELECT * FROM (SELECT SYSTEM$CANCEL_QUERY('x'))", "SYSTEM$"),
    ],
)
def test_refuses_the_rest_before_it_connects(sql: str, reason: str) -> None:
    connect = MagicMock()

    result = snowflake_database(connect, 60).run_query(Sql(sql))

    assert isinstance(result, QueryError)
    assert reason in result.message
    connect.assert_not_called()


def test_passes_the_time_limit_to_snowflake() -> None:
    connect = MagicMock()
    execute = connect.return_value.cursor.return_value.execute
    execute.side_effect = ProgrammingError("Statement reached its timeout", errno=630)

    result = snowflake_database(connect, 60).run_query(Sql("SELECT 1"))

    assert result == QueryError("Query stopped: it ran longer than 60 seconds.")
    assert execute.call_args.kwargs["timeout"] == 60
    connect.return_value.close.assert_called_once()


def test_a_lost_connection_is_our_fault_so_it_raises() -> None:
    connect = MagicMock()
    execute = connect.return_value.cursor.return_value.execute
    execute.side_effect = OperationalError("no network")

    with pytest.raises(OperationalError):
        snowflake_database(connect, 60).run_query(Sql("SELECT 1"))


def test_signs_in_with_the_settings_and_only_one_role(connect: MagicMock) -> None:
    assert isinstance(open_snowflake("SHOP.PUBLIC"), Database)

    used = connect.call_args.kwargs
    assert (used["database"], used["schema"]) == ("SHOP", "PUBLIC")
    assert (used["account"], used["user"]) == ("my-account", "reader")
    assert (used["role"], used["warehouse"]) == ("q2q_reader", "small")
    assert used["token"] == "hidden-token"
    first = connect.return_value.cursor.return_value.execute.call_args_list[0]
    assert first.args == ("USE SECONDARY ROLES NONE",)


@pytest.mark.parametrize("location", ["", "SHOP", "SHOP.", ".PUBLIC", "A.B.C"])
def test_the_address_needs_a_database_and_a_schema(
    location: str, connect: MagicMock
) -> None:
    result = open_snowflake(location)

    assert isinstance(result, OpenFailed)
    assert "snowflake:DATABASE.SCHEMA" in result.message
    connect.assert_not_called()


def test_names_every_missing_setting(
    connect: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("SNOWFLAKE_ROLE")
    monkeypatch.setenv("SNOWFLAKE_TOKEN", "")

    result = open_snowflake("SHOP.PUBLIC")

    assert isinstance(result, OpenFailed)
    assert "SNOWFLAKE_ROLE, SNOWFLAKE_TOKEN" in result.message
    connect.assert_not_called()


def test_a_failed_sign_in_never_shows_the_token(connect: MagicMock) -> None:
    connect.side_effect = DatabaseError("Token hidden-token is not valid")

    result = open_snowflake("SHOP.PUBLIC")

    assert isinstance(result, OpenFailed)
    assert "is not valid" in result.message
    assert "hidden-token" not in result.message
