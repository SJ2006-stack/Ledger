"""SQL and tool actions exposed to the agent. No grader access."""

from __future__ import annotations

import re
import sqlite3
from typing import Any

from ledger_env.schema import UPDATABLE_COLUMNS, WRITABLE_TABLES

READ_PREFIXES = ("select", "with", "pragma", "explain")
FORBIDDEN = re.compile(
    r"\b(drop|alter|attach|detach|vacuum|reindex|create|replace|truncate)\b",
    re.IGNORECASE,
)
WRITE_HEAD = re.compile(r"^\s*(insert|update|delete)\b", re.IGNORECASE)
TABLE_HEAD = re.compile(
    r"^\s*(?:insert\s+into|update|delete\s+from)\s+([A-Za-z_][A-Za-z0-9_]*)",
    re.IGNORECASE,
)
MAX_ROWS = 200


class ToolError(Exception):
    pass


def list_tables(conn: sqlite3.Connection) -> dict[str, Any]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    return {"tables": [row["name"] for row in rows]}


def describe_table(conn: sqlite3.Connection, table: str) -> dict[str, Any]:
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", table or ""):
        raise ToolError("Invalid table name.")
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    if not rows:
        raise ToolError(f"Unknown table {table}.")
    return {
        "table": table,
        "columns": [
            {"name": row["name"], "type": row["type"], "notnull": row["notnull"], "pk": row["pk"]}
            for row in rows
        ],
    }


def query(conn: sqlite3.Connection, sql: str) -> dict[str, Any]:
    text = (sql or "").strip().rstrip(";")
    if not text:
        raise ToolError("Empty query.")
    if FORBIDDEN.search(text):
        raise ToolError("That statement is not allowed.")
    head = text.split(None, 1)[0].lower()
    if head not in READ_PREFIXES:
        raise ToolError("query accepts SELECT, WITH, PRAGMA, or EXPLAIN only.")
    if ";" in text:
        raise ToolError("One statement at a time.")
    try:
        cur = conn.execute(text)
        rows = cur.fetchmany(MAX_ROWS + 1)
    except sqlite3.Error as exc:
        raise ToolError(str(exc)) from exc
    truncated = len(rows) > MAX_ROWS
    rows = rows[:MAX_ROWS]
    columns = [d[0] for d in cur.description] if cur.description else []
    return {
        "columns": columns,
        "rows": [dict(row) for row in rows],
        "truncated": truncated,
        "row_count": len(rows),
    }


def _update_columns(sql: str) -> set[str]:
    match = re.search(r"\bset\b(.+?)(?:\bwhere\b|$)", sql, re.IGNORECASE | re.DOTALL)
    if not match:
        return set()
    cols = set()
    for part in match.group(1).split(","):
        name = part.split("=", 1)[0].strip().strip('"').strip("'")
        if name:
            cols.add(name.lower())
    return cols


def execute(conn: sqlite3.Connection, sql: str) -> dict[str, Any]:
    text = (sql or "").strip().rstrip(";")
    if not text:
        raise ToolError("Empty statement.")
    if FORBIDDEN.search(text):
        raise ToolError("DDL and administrative statements are not allowed.")
    if ";" in text:
        raise ToolError("One statement at a time.")
    if not WRITE_HEAD.search(text):
        raise ToolError("execute accepts INSERT, UPDATE, or DELETE.")
    table_match = TABLE_HEAD.search(text)
    if not table_match:
        raise ToolError("Could not read the target table.")
    table = table_match.group(1)
    if table not in WRITABLE_TABLES:
        raise ToolError(f"Table {table} is read-only.")
    verb = text.split(None, 1)[0].lower()
    if verb == "delete" and table not in {"journal_entries", "journal_lines", "recon_items", "workpapers"}:
        raise ToolError(f"DELETE is not allowed on {table}.")
    if verb == "update" and table in UPDATABLE_COLUMNS:
        cols = _update_columns(text)
        allowed = {c.lower() for c in UPDATABLE_COLUMNS[table]}
        extra = cols - allowed
        if extra:
            raise ToolError(f"Cannot update columns {sorted(extra)} on {table}.")
    if verb == "insert" and table in UPDATABLE_COLUMNS:
        raise ToolError(f"INSERT is not allowed on {table}.")
    try:
        cur = conn.execute(text)
        conn.commit()
    except sqlite3.Error as exc:
        conn.rollback()
        raise ToolError(str(exc)) from exc
    return {"ok": True, "rowcount": cur.rowcount, "lastrowid": cur.lastrowid}


def dispatch(conn: sqlite3.Connection, action: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(action, dict):
        raise ToolError("Action must be an object.")
    kind = str(action.get("type") or action.get("tool") or "").strip().lower()
    if kind in {"list_tables", "schema"}:
        return list_tables(conn)
    if kind in {"describe", "describe_table"}:
        return describe_table(conn, str(action.get("table") or ""))
    if kind in {"query", "sql", "select"}:
        return query(conn, str(action.get("sql") or action.get("query") or ""))
    if kind in {"execute", "write"}:
        return execute(conn, str(action.get("sql") or action.get("statement") or ""))
    if kind == "submit":
        return {"submitted": True}
    raise ToolError(
        "Unknown action type. Use list_tables, describe_table, query, execute, or submit."
    )
