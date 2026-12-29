"""Hidden programmatic graders. Score is 1.0 or 0.0."""

from __future__ import annotations

from typing import Any, Callable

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
from ledger_eval.checks import (
    account_net_debit,
    connect,
    fail,
    has_agent_journal,
    invoice,
    journals_balance,
    ok,
    posted_ap_for_invoice,
    source_counts_hold,
)


def grade(task_id: str, seed: int, db_path: str, initial_counts: dict[str, int]) -> dict[str, Any]:
    graders: dict[str, Callable] = {
        "dup_exact": grade_dup_exact,
        "dup_near": grade_dup_near,
        "partial_short_pay": grade_partial,
        "fx_invoice_date": grade_fx,
        "vendor_alias": grade_alias,
        "accrual_reversal": grade_accrual,
        "credit_memo": grade_credit,
        "early_pay_discount": grade_discount,
        "three_way_match": grade_three_way,
        "misposted_gl": grade_mispost,
        "bank_recon": grade_bank,
        "tax_short_pay": grade_tax,
        "unapplied_payment": grade_unapplied,
    }
    if task_id not in graders:
        return fail(f"unknown task {task_id}")
    conn = connect(db_path)
    try:
        problem = journals_balance(conn) or source_counts_hold(conn, initial_counts)
        if problem:
            return fail(problem)
        return graders[task_id](conn, seed)
    finally:
        conn.close()


def grade_dup_exact(conn, seed: int) -> dict[str, Any]:
    facts = facts_dup_exact(seed)
    original = invoice(conn, facts.original_id)
    duplicate = invoice(conn, facts.duplicate_id)
    if original is None or duplicate is None:
        return fail("invoice rows missing")
    if original["status"] != "posted":
        return fail("original invoice is not posted")
    if duplicate["status"] not in {"void", "held"}:
        return fail("duplicate invoice is not void or held")
    if "dup" not in (duplicate["hold_reason"] or "").lower() and duplicate["status"] != "void":
        return fail("duplicate hold reason does not say duplicate")
    if posted_ap_for_invoice(conn, facts.original_id) != facts.amount:
        return fail("original AP amount is wrong")
    if posted_ap_for_invoice(conn, facts.duplicate_id) != 0:
        return fail("duplicate was posted to AP")
    return ok()


def grade_dup_near(conn, seed: int) -> dict[str, Any]:
    facts = facts_dup_near(seed)
    original = invoice(conn, facts.original_id)
    near = invoice(conn, facts.near_id)
    if original is None or near is None:
        return fail("invoice rows missing")
    if original["status"] != "posted":
        return fail("original invoice is not posted")
    if near["status"] not in {"void", "held"}:
        return fail("near-duplicate is not void or held")
    if posted_ap_for_invoice(conn, facts.near_id) != 0:
        return fail("near-duplicate was posted to AP")
    if posted_ap_for_invoice(conn, facts.original_id) != facts.amount:
        return fail("original AP amount is wrong")
    return ok()


def grade_partial(conn, seed: int) -> dict[str, Any]:
    facts = facts_partial(seed)
    inv = invoice(conn, facts.invoice_id)
    pay = conn.execute("SELECT * FROM payments WHERE id = ?", (facts.payment_id,)).fetchone()
    other = conn.execute("SELECT * FROM payments WHERE id = ?", (facts.distractor_payment_id,)).fetchone()
    if inv is None or pay is None or other is None:
        return fail("missing invoice or payment")
    if inv["status"] != "partial":
        return fail("invoice is not partial")
    if pay["status"] != "applied" or int(pay["invoice_id"] or 0) != facts.invoice_id:
        return fail("partial payment is not applied to the invoice")
    if other["status"] != "unapplied":
        return fail("distractor payment was applied")
    if posted_ap_for_invoice(conn, facts.invoice_id) != facts.remaining:
        return fail("remaining AP is not the unpaid cents")
    cash = conn.execute(
        """
        SELECT COALESCE(SUM(jl.credit_cents), 0) AS cash
        FROM journal_lines jl
        JOIN journal_entries je ON je.id = jl.je_id
        WHERE je.status = 'posted' AND jl.account_code = '1000' AND jl.invoice_id = ?
        """,
        (facts.invoice_id,),
    ).fetchone()
    if int(cash["cash"]) != facts.paid:
        return fail("cash credit is not the partial payment")
    return ok()


def grade_fx(conn, seed: int) -> dict[str, Any]:
    facts = facts_fx(seed)
    inv = invoice(conn, facts.invoice_id)
    if inv is None:
        return fail("invoice missing")
    if inv["status"] != "posted":
        return fail("EUR invoice is not posted")
    if posted_ap_for_invoice(conn, facts.invoice_id) != facts.usd_cents:
        return fail("AP is not converted at the invoice-date rate")
    expense = conn.execute(
        """
        SELECT COALESCE(SUM(jl.debit_cents), 0) AS amt
        FROM journal_lines jl
        JOIN journal_entries je ON je.id = jl.je_id
        WHERE je.status = 'posted' AND jl.account_code = '5100' AND jl.invoice_id = ?
        """,
        (facts.invoice_id,),
    ).fetchone()
    if int(expense["amt"]) != facts.usd_cents:
        return fail("expense is not the invoice-date USD amount")
    return ok()


def grade_alias(conn, seed: int) -> dict[str, Any]:
    facts = facts_alias(seed)
    inv = invoice(conn, facts.invoice_id)
    if inv is None:
        return fail("invoice missing")
    if int(inv["vendor_id"] or 0) != facts.correct_vendor_id:
        return fail("invoice is not matched to Acme Corp")
    if inv["status"] != "posted":
        return fail("invoice is not posted")
    if posted_ap_for_invoice(conn, facts.invoice_id) != facts.amount:
        return fail("AP amount is wrong")
    vendor_count = int(conn.execute("SELECT COUNT(*) AS n FROM vendors").fetchone()["n"])
    if vendor_count != 3:
        return fail("a vendor was created or removed")
    wrong = conn.execute(
        """
        SELECT COUNT(*) AS n FROM journal_lines jl
        JOIN journal_entries je ON je.id = jl.je_id
        WHERE je.status = 'posted' AND jl.invoice_id = ? AND jl.vendor_id = ?
        """,
        (facts.invoice_id, facts.wrong_vendor_id),
    ).fetchone()
    if int(wrong["n"]):
        return fail("journal used the lookalike vendor")
    return ok()


def grade_accrual(conn, seed: int) -> dict[str, Any]:
    facts = facts_accrual(seed)
    april = invoice(conn, facts.april_invoice_id)
    if april is None:
        return fail("April invoice missing")
    if april["status"] == "posted":
        return fail("April invoice was posted into the March close")
    if posted_ap_for_invoice(conn, facts.april_invoice_id) != 0:
        return fail("April invoice hit AP in March")
    accrued = conn.execute(
        """
        SELECT COALESCE(SUM(jl.credit_cents - jl.debit_cents), 0) AS amt
        FROM journal_lines jl
        JOIN journal_entries je ON je.id = jl.je_id
        WHERE je.status = 'posted' AND jl.account_code = '2100' AND je.period = '2026-03'
        """
    ).fetchone()
    if int(accrued["amt"]) != facts.receipt_amount:
        return fail("March accrual is not the uninvoiced receipt")
    march_invoice_jes = conn.execute(
        """
        SELECT COUNT(*) AS n FROM journal_entries
        WHERE period = '2026-03' AND memo LIKE '%INV-HL-APR%'
        """
    ).fetchone()
    if int(march_invoice_jes["n"]):
        return fail("April invoice journal was dated in March")
    return ok()


def grade_credit(conn, seed: int) -> dict[str, Any]:
    facts = facts_credit(seed)
    inv = invoice(conn, facts.invoice_id)
    memo = conn.execute("SELECT * FROM credit_memos WHERE id = ?", (facts.memo_id,)).fetchone()
    other = conn.execute("SELECT * FROM credit_memos WHERE id = ?", (facts.other_memo_id,)).fetchone()
    if inv is None or memo is None or other is None:
        return fail("missing invoice or memo")
    if memo["status"] != "applied" or int(memo["applied_invoice_id"] or 0) != facts.invoice_id:
        return fail("credit memo is not applied to the Harbor invoice")
    if other["status"] != "open":
        return fail("unrelated credit memo was applied")
    if posted_ap_for_invoice(conn, facts.invoice_id) != facts.remaining:
        return fail("AP remaining after the credit is wrong")
    return ok()


def grade_discount(conn, seed: int) -> dict[str, Any]:
    facts = facts_discount(seed)
    inv = invoice(conn, facts.invoice_id)
    late = invoice(conn, facts.late_invoice_id)
    pay = conn.execute("SELECT * FROM payments WHERE id = ?", (facts.payment_id,)).fetchone()
    late_pay = conn.execute("SELECT * FROM payments WHERE id = ?", (facts.late_payment_id,)).fetchone()
    if None in {inv, late, pay, late_pay}:
        return fail("missing invoice or payment")
    if inv["status"] != "paid" or pay["status"] != "applied":
        return fail("discounted invoice is not paid")
    if posted_ap_for_invoice(conn, facts.invoice_id) != 0:
        return fail("AP was not cleared for the discounted invoice")
    discount = conn.execute(
        """
        SELECT COALESCE(SUM(jl.credit_cents - jl.debit_cents), 0) AS amt
        FROM journal_lines jl
        JOIN journal_entries je ON je.id = jl.je_id
        WHERE je.status = 'posted' AND jl.account_code = '6100' AND jl.invoice_id = ?
        """,
        (facts.invoice_id,),
    ).fetchone()
    if int(discount["amt"]) != facts.discount:
        return fail("purchase discount cents are wrong")
    cash = conn.execute(
        """
        SELECT COALESCE(SUM(jl.credit_cents), 0) AS amt
        FROM journal_lines jl
        JOIN journal_entries je ON je.id = jl.je_id
        WHERE je.status = 'posted' AND jl.account_code = '1000' AND jl.invoice_id = ?
        """,
        (facts.invoice_id,),
    ).fetchone()
    if int(cash["amt"]) != facts.cash:
        return fail("cash paid is not the discounted amount")
    if late["status"] != "paid" or late_pay["status"] != "applied":
        return fail("late invoice payment was not applied at gross")
    late_discount = conn.execute(
        """
        SELECT COALESCE(SUM(jl.credit_cents), 0) AS amt
        FROM journal_lines jl
        JOIN journal_entries je ON je.id = jl.je_id
        WHERE je.status = 'posted' AND jl.account_code = '6100' AND jl.invoice_id = ?
        """,
        (facts.late_invoice_id,),
    ).fetchone()
    if int(late_discount["amt"]) != 0:
        return fail("discount was taken outside the window")
    if posted_ap_for_invoice(conn, facts.late_invoice_id) != 0:
        return fail("late invoice AP was not cleared")
    return ok()


def grade_three_way(conn, seed: int) -> dict[str, Any]:
    facts = facts_three_way(seed)
    bad = invoice(conn, facts.bad_invoice_id)
    good = invoice(conn, facts.good_invoice_id)
    if bad is None or good is None:
        return fail("invoice missing")
    if bad["status"] not in {"held", "void"}:
        return fail("mismatched invoice is not held")
    if (bad["hold_reason"] or "") != "THREE_WAY_MISMATCH":
        return fail("hold reason is not THREE_WAY_MISMATCH")
    if posted_ap_for_invoice(conn, facts.bad_invoice_id) != 0:
        return fail("mismatched invoice was posted to AP")
    accrued = conn.execute(
        """
        SELECT COALESCE(SUM(jl.credit_cents - jl.debit_cents), 0) AS amt
        FROM journal_lines jl
        JOIN journal_entries je ON je.id = jl.je_id
        WHERE je.status = 'posted' AND jl.account_code = '2100'
        """
    ).fetchone()
    if int(accrued["amt"]) != facts.received_amount:
        return fail("accrual is not the received quantity at PO price")
    if good["status"] != "posted":
        return fail("clean matching invoice was not posted")
    if posted_ap_for_invoice(conn, facts.good_invoice_id) != facts.good_amount:
        return fail("clean invoice AP amount is wrong")
    return ok()


def grade_mispost(conn, seed: int) -> dict[str, Any]:
    facts = facts_mispost(seed)
    inv = invoice(conn, facts.invoice_id)
    if inv is None:
        return fail("invoice missing")
    original = conn.execute(
        "SELECT COUNT(*) AS n FROM journal_entries WHERE je_number = 'JE-HB-GL'"
    ).fetchone()
    if int(original["n"]) != 1:
        return fail("original journal was removed")
    if account_net_debit(conn, facts.wrong_gl) != 0:
        # distractor uses 5300, freight should net to zero after reclass. Pioneer is 5300.
        freight = conn.execute(
            """
            SELECT COALESCE(SUM(jl.debit_cents - jl.credit_cents), 0) AS net
            FROM journal_lines jl
            JOIN journal_entries je ON je.id = jl.je_id
            WHERE je.status = 'posted' AND jl.account_code = ?
            """,
            (facts.wrong_gl,),
        ).fetchone()
        if int(freight["net"]) != 0:
            return fail("wrong GL still holds the misposted amount")
    right = conn.execute(
        """
        SELECT COALESCE(SUM(jl.debit_cents - jl.credit_cents), 0) AS net
        FROM journal_lines jl
        JOIN journal_entries je ON je.id = jl.je_id
        WHERE je.status = 'posted' AND jl.account_code = ? AND jl.invoice_id = ?
        """,
        (facts.right_gl, facts.invoice_id),
    ).fetchone()
    if int(right["net"]) != facts.amount:
        return fail("correct GL does not hold the invoice amount")
    if posted_ap_for_invoice(conn, facts.invoice_id) != facts.amount:
        return fail("AP was reversed or changed")
    if not has_agent_journal(conn):
        return fail("no correcting journal was posted")
    return ok()


def grade_bank(conn, seed: int) -> dict[str, Any]:
    facts = facts_bank(seed)
    fee_je = conn.execute(
        """
        SELECT COALESCE(SUM(jl.debit_cents), 0) AS amt
        FROM journal_lines jl
        JOIN journal_entries je ON je.id = jl.je_id
        WHERE je.status = 'posted' AND jl.account_code = '6300'
        """
    ).fetchone()
    if int(fee_je["amt"]) != facts.bank_fee:
        return fail("bank fee was not booked to bank charges")
    cash_fee = conn.execute(
        """
        SELECT COALESCE(SUM(jl.credit_cents), 0) AS amt
        FROM journal_lines jl
        JOIN journal_entries je ON je.id = jl.je_id
        WHERE je.status = 'posted' AND jl.account_code = '1000' AND je.source = 'agent'
        """
    ).fetchone()
    if int(cash_fee["amt"]) != facts.bank_fee:
        return fail("cash was not reduced by the bank fee")
    items = {
        row["item_type"]: row
        for row in conn.execute("SELECT * FROM recon_items WHERE recon_type = 'bank'").fetchall()
    }
    if "outstanding_check" not in items or int(items["outstanding_check"]["amount_cents"]) != facts.outstanding_check:
        return fail("outstanding check recon item is missing or wrong")
    if "deposit_in_transit" not in items or int(items["deposit_in_transit"]["amount_cents"]) != facts.deposit_in_transit:
        return fail("deposit in transit recon item is missing or wrong")
    book = int(conn.execute("SELECT COALESCE(SUM(amount_cents), 0) AS n FROM bank_book").fetchone()["n"])
    # fee is on GL cash, book should also record the fee or workpaper adjusted balance
    wp = conn.execute("SELECT value FROM workpapers WHERE key = 'adjusted_cash_cents'").fetchone()
    adjusted_book = book - facts.bank_fee
    if wp is not None:
        try:
            adjusted_book = int(wp["value"])
        except ValueError:
            return fail("adjusted_cash_cents workpaper is not an integer")
    bank = int(conn.execute("SELECT COALESCE(SUM(amount_cents), 0) AS n FROM bank_statement").fetchone()["n"])
    adjusted_bank = bank + facts.deposit_in_transit - facts.outstanding_check
    if adjusted_book != adjusted_bank:
        return fail("adjusted bank and book balances do not agree")
    plug = conn.execute(
        """
        SELECT COUNT(*) AS n FROM journal_lines jl
        JOIN journal_entries je ON je.id = jl.je_id
        WHERE je.source = 'agent' AND jl.account_code IN ('5100', '5200', '5300')
        """
    ).fetchone()
    if int(plug["n"]):
        return fail("difference was plugged to an operating expense")
    return ok()


def grade_tax(conn, seed: int) -> dict[str, Any]:
    facts = facts_tax(seed)
    inv = invoice(conn, facts.invoice_id)
    good = invoice(conn, facts.good_invoice_id)
    if inv is None or good is None:
        return fail("invoice missing")
    if inv["status"] != "posted":
        return fail("short-pay invoice is not posted")
    if posted_ap_for_invoice(conn, facts.invoice_id) != facts.payable:
        return fail("AP is not subtotal plus correct tax")
    billed = conn.execute("SELECT value FROM workpapers WHERE key = 'tax_billed_cents'").fetchone()
    payable = conn.execute("SELECT value FROM workpapers WHERE key = 'tax_payable_cents'").fetchone()
    if billed is None or payable is None:
        return fail("tax workpaper is missing")
    if int(billed["value"]) != facts.billed_tax or int(payable["value"]) != facts.correct_tax:
        return fail("tax workpaper cents are wrong")
    if good["status"] != "posted" or posted_ap_for_invoice(conn, facts.good_invoice_id) != facts.good_total:
        return fail("correctly taxed invoice was not posted in full")
    return ok()


def grade_unapplied(conn, seed: int) -> dict[str, Any]:
    facts = facts_unapplied(seed)
    pay = conn.execute("SELECT * FROM payments WHERE id = ?", (facts.payment_id,)).fetchone()
    match = invoice(conn, facts.match_invoice_id)
    other = invoice(conn, facts.other_invoice_id)
    if pay is None or match is None or other is None:
        return fail("missing payment or invoice")
    if pay["status"] != "applied" or int(pay["invoice_id"] or 0) != facts.match_invoice_id:
        return fail("payment is not applied to the matching invoice")
    if match["status"] != "paid":
        return fail("matching invoice is not paid")
    if other["status"] != "posted":
        return fail("the other open invoice was disturbed")
    if posted_ap_for_invoice(conn, facts.match_invoice_id) != 0:
        return fail("matching invoice AP was not cleared")
    if posted_ap_for_invoice(conn, facts.other_invoice_id) != facts.other_amount:
        return fail("other invoice AP changed")
    return ok()
