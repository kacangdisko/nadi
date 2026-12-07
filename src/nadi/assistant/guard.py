"""SQL guardrails for Tanya Data.

The guard is one of three layers:
1. this check: exactly one SELECT/WITH statement, and no DDL/DML, settings, extensions or file/table functions
2. the database itself: tables are in-memory copies, with external access off and the configuration locked (``db.connect(safe=True)``)
3. the result is capped at ``max_rows`` and the query is interrupted after ``timeout`` seconds
"""

from __future__ import annotations

import re
import threading

import duckdb
import pandas as pd


class UnsafeSQLError(ValueError):
    """The SQL is not a single read-only SELECT over the allowed tables."""


_FORBIDDEN_WORDS = re.compile(
    r"\b(attach|detach|copy|export|import|install|load|pragma|set|reset|call|create|insert|update|delete|"
    r"drop|alter|truncate|vacuum|checkpoint|grant|revoke|begin|commit|rollback|use|prepare|execute|"
    r"summarize|describe|show)\b",
    re.IGNORECASE,
)
_FORBIDDEN_FUNCS = re.compile(
    r"\b(read_\w+|\w+_scan|glob|getenv|current_setting|sniff_csv|query|query_table|parquet_\w+|"
    r"duckdb_\w+|pragma_\w+|which_secret|load_aws_credentials|system)\s*\(",
    re.IGNORECASE,
)
_STRING = re.compile(r"'(?:[^']|'')*'")
_LINE_COMMENT = re.compile(r"--[^\n]*")
_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)


def _strip(sql: str) -> str:
    """Remove comments and string literals so words inside quotes never trigger a rule."""
    s = _BLOCK_COMMENT.sub(" ", sql)
    s = _LINE_COMMENT.sub(" ", s)
    return _STRING.sub("''", s)


def validate_sql(sql: str) -> str:
    """Return the cleaned SQL or raise :class:`UnsafeSQLError`."""
    if not sql or not sql.strip():
        raise UnsafeSQLError("Empty query")
    cleaned = sql.strip().rstrip(";").strip()
    try:
        statements = duckdb.extract_statements(cleaned)
    except duckdb.Error as err:
        raise UnsafeSQLError(f"Could not parse SQL: {err}") from err
    if len(statements) != 1:
        raise UnsafeSQLError("Only one statement is allowed")
    if statements[0].type != duckdb.StatementType.SELECT:
        raise UnsafeSQLError(f"Only SELECT queries are allowed (got {statements[0].type.name})")
    bare = _strip(cleaned)
    if ";" in bare:
        raise UnsafeSQLError("Only one statement is allowed")
    m = _FORBIDDEN_WORDS.search(bare)
    if m:
        raise UnsafeSQLError(f"Keyword not allowed: {m.group(1).upper()}")
    m = _FORBIDDEN_FUNCS.search(bare)
    if m:
        raise UnsafeSQLError(f"Function not allowed: {m.group(1)}")
    return cleaned


def run_safe(con: duckdb.DuckDBPyConnection, sql: str, max_rows: int = 5000, timeout: float = 30.0) -> pd.DataFrame:
    """Validate, cap the row count and run with a timeout."""
    cleaned = validate_sql(sql)
    wrapped = f"SELECT * FROM ({cleaned}) AS tanya_data_result LIMIT {int(max_rows)}"
    result: dict = {}

    def work():
        try:
            result["df"] = con.execute(wrapped).df()
        except Exception as err:  # noqa: BLE001 - re-raised in the caller thread
            result["err"] = err

    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(timeout)
    if t.is_alive():
        con.interrupt()
        t.join(5)
        raise TimeoutError(f"Query took longer than {timeout:.0f}s and was stopped")
    if "err" in result:
        raise result["err"]
    return result["df"]
