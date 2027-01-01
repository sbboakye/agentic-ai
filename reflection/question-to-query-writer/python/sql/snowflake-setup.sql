-- Prepares a Snowflake trial account for the program and its tests.
-- NOT YET TRIED on a real account. Run it once in a worksheet, as ACCOUNTADMIN.
-- It creates only objects whose names start with Q2Q, and it replaces none.

USE ROLE ACCOUNTADMIN;

-- The smallest warehouse (the computer that runs queries). It stops after a minute.
CREATE WAREHOUSE IF NOT EXISTS q2q_small
    WAREHOUSE_SIZE = XSMALL AUTO_SUSPEND = 60 INITIALLY_SUSPENDED = TRUE;

-- The same small table that tests/test_contract.py uses.
CREATE DATABASE IF NOT EXISTS q2q;
CREATE TABLE IF NOT EXISTS q2q.public.orders (
    order_id INTEGER, status VARCHAR, note VARCHAR
);
INSERT INTO q2q.public.orders
SELECT column1, column2, column3
FROM VALUES (1, 'CMP', NULL), (2, 'SHP', NULL), (3, 'CMP', NULL)
WHERE NOT EXISTS (SELECT 1 FROM q2q.public.orders);

-- A role that can only read.
CREATE ROLE IF NOT EXISTS q2q_reader;
GRANT USAGE ON WAREHOUSE q2q_small TO ROLE q2q_reader;
GRANT USAGE ON DATABASE q2q TO ROLE q2q_reader;
GRANT USAGE ON SCHEMA q2q.public TO ROLE q2q_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA q2q.public TO ROLE q2q_reader;

-- A user for the program, with that role and no other.
CREATE USER IF NOT EXISTS q2q_program
    TYPE = SERVICE DEFAULT_ROLE = q2q_reader DEFAULT_SECONDARY_ROLES = ();
GRANT ROLE q2q_reader TO USER q2q_program;

-- Snowflake normally accepts a token only from known network addresses. This
-- lifts that rule for this one user. It is for a trial account with invented data.
-- At work, ask for a network policy instead.
CREATE SCHEMA IF NOT EXISTS q2q.settings;
CREATE AUTHENTICATION POLICY IF NOT EXISTS q2q.settings.q2q_token
    PAT_POLICY = (NETWORK_POLICY_EVALUATION = ENFORCED_NOT_REQUIRED);
ALTER USER q2q_program SET AUTHENTICATION POLICY q2q.settings.q2q_token;

-- This shows the token once. Put it in python/.env as SNOWFLAKE_TOKEN.
ALTER USER q2q_program ADD PROGRAMMATIC ACCESS TOKEN q2q_token
    ROLE_RESTRICTION = 'Q2Q_READER' DAYS_TO_EXPIRY = 30;
