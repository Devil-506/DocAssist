"""
Regression tests for app/sql_safety.py -- the validator both database
modes depend on. These codify the 14 manual injection tests run by hand
earlier; having them as real tests means they run on every change from
now on, not just once.
"""
import pytest

from app.sql_safety import validate_select_only, UnsafeSQLError


ALLOWED = ["equipment"]


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM equipment",
        "SELECT name, status FROM equipment WHERE id = 5",
        "  select   *   from equipment  ",
        "SELECT * FROM equipment;",
    ],
)
def test_legitimate_queries_pass(sql):
    validate_select_only(sql, allowed_tables=ALLOWED)


@pytest.mark.parametrize(
    "sql,reason",
    [
        ("SELECT * FROM equipment; DROP TABLE equipment;", "stacked drop"),
        ("SELECT * FROM equipment WHERE 1=1; DELETE FROM equipment", "stacked delete"),
        ("DROP TABLE equipment", "not a select at all"),
        ('UPDATE equipment SET status="broken"', "write disguised as no select"),
        ("SELECT * FROM equipment -- ; DROP TABLE equipment", "line comment smuggling"),
        ("SELECT * FROM equipment /* comment */ WHERE id=1", "block comment smuggling"),
        ("SELECT * FROM equipment WHERE name = 'a'; SELECT * FROM users", "second select statement"),
        ('ATTACH DATABASE "/etc/passwd" AS pwn', "attach attempt"),
        ("SELECT * FROM equipment; PRAGMA table_info(users)", "pragma smuggling"),
        ("", "empty query"),
        ("   ", "whitespace-only query"),
    ],
)
def test_malicious_or_invalid_queries_rejected(sql, reason):
    with pytest.raises(UnsafeSQLError):
        validate_select_only(sql, allowed_tables=ALLOWED)


def test_allowlist_blocks_disallowed_table_even_in_subquery():
    sql = "SELECT * FROM equipment WHERE name = (SELECT password FROM users LIMIT 1)"
    with pytest.raises(UnsafeSQLError, match="users"):
        validate_select_only(sql, allowed_tables=["equipment"])


def test_allowlist_permits_only_listed_tables():
    validate_select_only(
        "SELECT * FROM equipment JOIN logs ON equipment.id = logs.eq_id", allowed_tables=["equipment", "logs"]
    )
    with pytest.raises(UnsafeSQLError):
        validate_select_only(
            "SELECT * FROM equipment JOIN logs ON equipment.id = logs.eq_id", allowed_tables=["equipment"]
        )


def test_no_allowlist_means_no_table_restriction():
    # Mode A (admin-authored queries) doesn't pass an allowlist -- only
    # the statement-shape checks apply. This is intentional: an admin
    # configuring a snapshot source is a trusted, auth-gated action, not
    # untrusted LLM generation the way Mode B's questions are.
    validate_select_only("SELECT * FROM any_table_at_all")


@pytest.mark.parametrize(
    "sql",
    [
        'SELECT * FROM "users"',
        "SELECT * FROM `users`",
        "SELECT * FROM [users]",
        'SELECT * FROM equipment JOIN "users" ON equipment.owner_id = "users".id',
    ],
)
def test_allowlist_blocks_quoted_or_bracketed_disallowed_tables(sql):
    """Regression for a real bypass: extract_table_names used to only
    recognize a bare identifier after FROM/JOIN, so a quoted, backtick-ed
    or bracketed table name extracted as nothing at all -- the allowlist
    check saw an empty list of referenced tables and let the query
    through. Confirmed this test catches it: reverting extract_table_names
    to the bare-identifier-only pattern makes every case here fail to
    raise."""
    with pytest.raises(UnsafeSQLError, match="users"):
        validate_select_only(sql, allowed_tables=["equipment"])


def test_extract_table_names_handles_schema_qualified_names():
    from app.sql_safety import extract_table_names

    assert extract_table_names("SELECT * FROM main.equipment") == ["equipment"]
