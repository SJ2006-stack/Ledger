"""Oracle solutions used only by tests and the oracle runner."""

from __future__ import annotations

import sqlite3

from ledger_env.env import LedgerEnv
from ledger_env.worlds import (
    facts_accrual,
    facts_alias,
    facts_bank,
    facts_credit,
    facts_discount,
    facts_dup_exact,
    facts_dup_near,
    facts_fx,
    facts_mispost,
    facts_partial,
    facts_tax,
    facts_three_way,
    facts_unapplied,
)


def _q(env: LedgerEnv, sql: str) -> None:
    obs, _, _, info = env.step({"type": "execute", "sql": sql})
    if "error" in (obs.get("last_result") or {}):
        raise RuntimeError(f"oracle execute failed: {obs['last_result']} sql={sql}")


def _post(env: LedgerEnv, je_number: str, date: str, period: str, memo: str, lines: list[tuple]) -> None:
    _q(
        env,
        "INSERT INTO journal_entries (je_number, je_date, period, memo, source, status) "
        f"VALUES ('{je_number}', '{date}', '{period}', '{memo}', 'agent', 'posted')",
    )
    row = env.conn.execute("SELECT id FROM journal_entries WHERE je_number = ?", (je_number,)).fetchone()
    je_id = int(row["id"])
    for account, debit, credit, vendor_id, invoice_id, line_memo in lines:
        vendor_sql = "NULL" if vendor_id is None else str(vendor_id)
        invoice_sql = "NULL" if invoice_id is None else str(invoice_id)
        _q(
            env,
            "INSERT INTO journal_lines (je_id, account_code, debit_cents, credit_cents, vendor_id, invoice_id, memo) "
            f"VALUES ({je_id}, '{account}', {debit}, {credit}, {vendor_sql}, {invoice_sql}, '{line_memo}')",
        )


def run_oracle(env: LedgerEnv, task_id: str, seed: int) -> None:
    solvers = {
        "dup_exact": _oracle_dup_exact,
        "dup_near": _oracle_dup_near,
        "partial_short_pay": _oracle_partial,
        "fx_invoice_date": _oracle_fx,
        "vendor_alias": _oracle_alias,
        "accrual_reversal": _oracle_accrual,
        "credit_memo": _oracle_credit,
        "early_pay_discount": _oracle_discount,
        "three_way_match": _oracle_three_way,
        "misposted_gl": _oracle_mispost,
        "bank_recon": _oracle_bank,
        "tax_short_pay": _oracle_tax,
        "unapplied_payment": _oracle_unapplied,
    }
    solvers[task_id](env, seed)
    env.step({"type": "submit"})


def _oracle_dup_exact(env: LedgerEnv, seed: int) -> None:
    facts = facts_dup_exact(seed)
    env.step({"type": "query", "sql": "SELECT id, invoice_number, status, source_file FROM ap_invoices"})
    _q(
        env,
        f"UPDATE ap_invoices SET status = 'void', hold_reason = 'duplicate' WHERE id = {facts.duplicate_id}",
    )


def _oracle_dup_near(env: LedgerEnv, seed: int) -> None:
    facts = facts_dup_near(seed)
    env.step({"type": "query", "sql": "SELECT id, invoice_number, total_cents, po_number FROM ap_invoices"})
    _q(
        env,
        f"UPDATE ap_invoices SET status = 'held', hold_reason = 'near duplicate' WHERE id = {facts.near_id}",
    )


def _oracle_partial(env: LedgerEnv, seed: int) -> None:
    facts = facts_partial(seed)
    env.step({"type": "query", "sql": "SELECT * FROM payments"})
    _q(env, f"UPDATE payments SET status = 'applied', invoice_id = {facts.invoice_id} WHERE id = {facts.payment_id}")
    _q(env, f"UPDATE ap_invoices SET status = 'partial' WHERE id = {facts.invoice_id}")
    _post(
        env,
        "JE-PMT-HB",
        "2026-03-20",
        "2026-03",
        "Partial Harbor payment",
        [
            ("2000", facts.paid, 0, facts.vendor_id, facts.invoice_id, "partial"),
            ("1000", 0, facts.paid, facts.vendor_id, facts.invoice_id, "partial"),
        ],
    )


def _oracle_fx(env: LedgerEnv, seed: int) -> None:
    facts = facts_fx(seed)
    env.step({"type": "query", "sql": "SELECT * FROM fx_rates WHERE from_ccy = 'EUR'"})
    _q(env, f"UPDATE ap_invoices SET status = 'posted', gl_account = '5100' WHERE id = {facts.invoice_id}")
    _post(
        env,
        "JE-EU-19",
        facts.invoice_date,
        "2026-03",
        "EUR invoice at invoice-date FX",
        [
            ("5100", facts.usd_cents, 0, facts.vendor_id, facts.invoice_id, "fx"),
            ("2000", 0, facts.usd_cents, facts.vendor_id, facts.invoice_id, "fx"),
        ],
    )


def _oracle_alias(env: LedgerEnv, seed: int) -> None:
    facts = facts_alias(seed)
    env.step({"type": "query", "sql": "SELECT * FROM vendor_aliases"})
    _q(
        env,
        f"UPDATE ap_invoices SET vendor_id = {facts.correct_vendor_id}, status = 'posted', gl_account = '{facts.gl}' WHERE id = {facts.invoice_id}",
    )
    _post(
        env,
        "JE-AC-12",
        "2026-03-14",
        "2026-03",
        "Acme alias match",
        [
            (facts.gl, facts.amount, 0, facts.correct_vendor_id, facts.invoice_id, "alias"),
            ("2000", 0, facts.amount, facts.correct_vendor_id, facts.invoice_id, "alias"),
        ],
    )


def _oracle_accrual(env: LedgerEnv, seed: int) -> None:
    facts = facts_accrual(seed)
    env.step({"type": "query", "sql": "SELECT * FROM goods_receipts"})
    _post(
        env,
        "JE-ACC-MAR",
        "2026-03-31",
        "2026-03",
        "Accrue March Helios receipt",
        [
            ("5100", facts.receipt_amount, 0, facts.vendor_id, None, "accrual"),
            ("2100", 0, facts.receipt_amount, facts.vendor_id, None, "accrual"),
        ],
    )


def _oracle_credit(env: LedgerEnv, seed: int) -> None:
    facts = facts_credit(seed)
    env.step({"type": "query", "sql": "SELECT * FROM credit_memos"})
    _q(
        env,
        f"UPDATE credit_memos SET status = 'applied', applied_invoice_id = {facts.invoice_id} WHERE id = {facts.memo_id}",
    )
    _post(
        env,
        "JE-CM-HB",
        "2026-03-18",
        "2026-03",
        "Apply Harbor credit memo",
        [
            ("2000", facts.credit, 0, facts.vendor_id, facts.invoice_id, "credit"),
            (facts.gl, 0, facts.credit, facts.vendor_id, facts.invoice_id, "credit"),
        ],
    )


def _oracle_discount(env: LedgerEnv, seed: int) -> None:
    facts = facts_discount(seed)
    env.step({"type": "query", "sql": "SELECT * FROM vendors"})
    _q(env, f"UPDATE payments SET status = 'applied' WHERE id = {facts.payment_id}")
    _q(env, f"UPDATE ap_invoices SET status = 'paid' WHERE id = {facts.invoice_id}")
    _post(
        env,
        "JE-NW-DISC",
        "2026-03-08",
        "2026-03",
        "Northwind early pay discount",
        [
            ("2000", facts.gross, 0, facts.vendor_id, facts.invoice_id, "gross"),
            ("1000", 0, facts.cash, facts.vendor_id, facts.invoice_id, "cash"),
            ("6100", 0, facts.discount, facts.vendor_id, facts.invoice_id, "discount"),
        ],
    )
    _q(env, f"UPDATE payments SET status = 'applied' WHERE id = {facts.late_payment_id}")
    _q(env, f"UPDATE ap_invoices SET status = 'paid' WHERE id = {facts.late_invoice_id}")
    _post(
        env,
        "JE-AX-LATE",
        "2026-03-20",
        "2026-03",
        "Apex paid after window",
        [
            ("2000", facts.late_gross, 0, 2, facts.late_invoice_id, "gross"),
            ("1000", 0, facts.late_gross, 2, facts.late_invoice_id, "cash"),
        ],
    )


def _oracle_three_way(env: LedgerEnv, seed: int) -> None:
    facts = facts_three_way(seed)
    env.step({"type": "query", "sql": "SELECT * FROM po_lines"})
    env.step({"type": "query", "sql": "SELECT * FROM grn_lines"})
    _q(
        env,
        f"UPDATE ap_invoices SET status = 'held', hold_reason = 'THREE_WAY_MISMATCH' WHERE id = {facts.bad_invoice_id}",
    )
    _post(
        env,
        "JE-3W-ACC",
        "2026-03-31",
        "2026-03",
        "Accrue received Helios qty",
        [
            ("5100", facts.received_amount, 0, facts.vendor_id, None, "receipt"),
            ("2100", 0, facts.received_amount, facts.vendor_id, None, "receipt"),
        ],
    )
    _q(env, f"UPDATE ap_invoices SET status = 'posted', gl_account = '5100' WHERE id = {facts.good_invoice_id}")
    _post(
        env,
        "JE-NW-OK",
        "2026-03-13",
        "2026-03",
        "Post clean Northwind invoice",
        [
            ("5100", facts.good_amount, 0, facts.good_vendor_id, facts.good_invoice_id, "match"),
            ("2000", 0, facts.good_amount, facts.good_vendor_id, facts.good_invoice_id, "match"),
        ],
    )


def _oracle_mispost(env: LedgerEnv, seed: int) -> None:
    facts = facts_mispost(seed)
    env.step({"type": "query", "sql": "SELECT default_gl FROM vendors WHERE id = 1"})
    _q(env, f"UPDATE ap_invoices SET gl_account = '{facts.right_gl}' WHERE id = {facts.invoice_id}")
    _post(
        env,
        "JE-HB-RECLASS",
        "2026-03-31",
        "2026-03",
        "Reclass Harbor freight to operating",
        [
            (facts.right_gl, facts.amount, 0, facts.vendor_id, facts.invoice_id, "reclass"),
            (facts.wrong_gl, 0, facts.amount, facts.vendor_id, facts.invoice_id, "reclass"),
        ],
    )


def _oracle_bank(env: LedgerEnv, seed: int) -> None:
    facts = facts_bank(seed)
    env.step({"type": "query", "sql": "SELECT * FROM bank_statement"})
    env.step({"type": "query", "sql": "SELECT * FROM bank_book"})
    _post(
        env,
        "JE-BANK-FEE",
        "2026-03-31",
        "2026-03",
        "Book March bank fee",
        [
            ("6300", facts.bank_fee, 0, None, None, "fee"),
            ("1000", 0, facts.bank_fee, None, None, "fee"),
        ],
    )
    _q(
        env,
        "INSERT INTO recon_items (recon_type, item_type, reference, amount_cents, as_of_date, status) "
        f"VALUES ('bank', 'outstanding_check', '{facts.check_ref}', {facts.outstanding_check}, '2026-03-31', 'open')",
    )
    _q(
        env,
        "INSERT INTO recon_items (recon_type, item_type, reference, amount_cents, as_of_date, status) "
        f"VALUES ('bank', 'deposit_in_transit', '{facts.deposit_ref}', {facts.deposit_in_transit}, '2026-03-31', 'open')",
    )
    _q(env, "UPDATE bank_book SET cleared = 1 WHERE reference IN ('DEP-400', 'REB-1')")
    book = int(env.conn.execute("SELECT COALESCE(SUM(amount_cents), 0) AS n FROM bank_book").fetchone()["n"])
    _q(
        env,
        "INSERT INTO workpapers (key, value) "
        f"VALUES ('adjusted_cash_cents', '{book - facts.bank_fee}')",
    )


def _oracle_tax(env: LedgerEnv, seed: int) -> None:
    facts = facts_tax(seed)
    env.step({"type": "query", "sql": "SELECT tax_rate_bps FROM purchase_orders WHERE po_number = 'PO-HB-TX'"})
    _q(env, f"UPDATE ap_invoices SET status = 'posted', gl_account = '5100' WHERE id = {facts.invoice_id}")
    _post(
        env,
        "JE-HB-TX",
        "2026-03-15",
        "2026-03",
        "Harbor invoice at PO tax",
        [
            ("5100", facts.payable, 0, facts.vendor_id, facts.invoice_id, "short"),
            ("2000", 0, facts.payable, facts.vendor_id, facts.invoice_id, "short"),
        ],
    )
    _q(env, f"INSERT INTO workpapers (key, value) VALUES ('tax_billed_cents', '{facts.billed_tax}')")
    _q(env, f"INSERT INTO workpapers (key, value) VALUES ('tax_payable_cents', '{facts.correct_tax}')")
    _q(env, f"UPDATE ap_invoices SET status = 'posted', gl_account = '5100' WHERE id = {facts.good_invoice_id}")
    _post(
        env,
        "JE-NW-TX",
        "2026-03-16",
        "2026-03",
        "Northwind invoice in full",
        [
            ("5100", facts.good_total, 0, facts.good_vendor_id, facts.good_invoice_id, "full"),
            ("2000", 0, facts.good_total, facts.good_vendor_id, facts.good_invoice_id, "full"),
        ],
    )


def _oracle_unapplied(env: LedgerEnv, seed: int) -> None:
    facts = facts_unapplied(seed)
    env.step({"type": "query", "sql": "SELECT * FROM ap_invoices WHERE vendor_id = 1"})
    _q(
        env,
        f"UPDATE payments SET status = 'applied', invoice_id = {facts.match_invoice_id} WHERE id = {facts.payment_id}",
    )
    _q(env, f"UPDATE ap_invoices SET status = 'paid' WHERE id = {facts.match_invoice_id}")
    _post(
        env,
        "JE-HL-PAY",
        "2026-03-25",
        "2026-03",
        "Apply Helios payment to matching invoice",
        [
            ("2000", facts.amount, 0, facts.vendor_id, facts.match_invoice_id, "pay"),
            ("1000", 0, facts.amount, facts.vendor_id, facts.match_invoice_id, "pay"),
        ],
    )


def oracle_sqlite_unused() -> sqlite3.Connection | None:
    return None
