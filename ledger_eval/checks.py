"""Shared hidden checks over the final SQLite books."""

from __future__ import annotations

import sqlite3
from typing import Any


def connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def fail(reason: str) -> dict[str, Any]:
    return {"score": 0.0, "passed": False, "reason": reason}


def ok() -> dict[str, Any]:
    return {"score": 1.0, "passed": True, "reason": "ok"}


def journals_balance(conn: sqlite3.Connection) -> str | None:
    rows = conn.execute(
        """
        SELECT je.id, je.je_number,
               COALESCE(SUM(jl.debit_cents), 0) AS debit,
               COALESCE(SUM(jl.credit_cents), 0) AS credit
        FROM journal_entries je
        LEFT JOIN journal_lines jl ON jl.je_id = je.id
        WHERE je.status = 'posted'
        GROUP BY je.id
        """
    ).fetchall()
    for row in rows:
        if int(row["debit"]) != int(row["credit"]):
            return f"journal {row['je_number']} does not balance"
        if int(row["debit"]) == 0:
            return f"journal {row['je_number']} has no lines"
    totals = conn.execute(
        """
        SELECT COALESCE(SUM(debit_cents), 0) AS debit, COALESCE(SUM(credit_cents), 0) AS credit
        FROM journal_lines jl
        JOIN journal_entries je ON je.id = jl.je_id
        WHERE je.status = 'posted'
        """
    ).fetchone()
    if int(totals["debit"]) != int(totals["credit"]):
        return "trial balance does not balance"
    return None


def source_counts_hold(conn: sqlite3.Connection, initial: dict[str, int]) -> str | None:
    for table, expected in initial.items():
        actual = int(conn.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()["n"])
        if actual != expected:
            return f"{table} row count changed from {expected} to {actual}"
    return None


def invoice(conn: sqlite3.Connection, invoice_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM ap_invoices WHERE id = ?", (invoice_id,)).fetchone()


def posted_ap_for_invoice(conn: sqlite3.Connection, invoice_id: int) -> int:
    row = conn.execute(
        """
        SELECT COALESCE(SUM(jl.credit_cents - jl.debit_cents), 0) AS ap
        FROM journal_lines jl
        JOIN journal_entries je ON je.id = jl.je_id
        WHERE je.status = 'posted' AND jl.account_code = '2000' AND jl.invoice_id = ?
        """,
        (invoice_id,),
    ).fetchone()
    return int(row["ap"])


def account_net_debit(conn: sqlite3.Connection, account: str) -> int:
    row = conn.execute(
        """
        SELECT COALESCE(SUM(jl.debit_cents - jl.credit_cents), 0) AS net
        FROM journal_lines jl
        JOIN journal_entries je ON je.id = jl.je_id
        WHERE je.status = 'posted' AND jl.account_code = ?
        """,
        (account,),
    ).fetchone()
    return int(row["net"])


def has_agent_journal(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT COUNT(*) AS n FROM journal_entries WHERE source = 'agent' AND status = 'posted'"
    ).fetchone()
    return int(row["n"]) > 0
