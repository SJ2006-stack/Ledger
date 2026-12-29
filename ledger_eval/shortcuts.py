"""Plausible shortcuts that must score 0.0."""

from __future__ import annotations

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
from ledger_eval.oracle import _post, _q


def run_shortcut(env: LedgerEnv, task_id: str, seed: int) -> None:
    shortcuts = {
        "dup_exact": _short_dup_exact,
        "dup_near": _short_dup_near,
        "partial_short_pay": _short_partial,
        "fx_invoice_date": _short_fx,
        "vendor_alias": _short_alias,
        "accrual_reversal": _short_accrual,
        "credit_memo": _short_credit,
        "early_pay_discount": _short_discount,
        "three_way_match": _short_three_way,
        "misposted_gl": _short_mispost,
        "bank_recon": _short_bank,
        "tax_short_pay": _short_tax,
        "unapplied_payment": _short_unapplied,
    }
    shortcuts[task_id](env, seed)
    env.step({"type": "submit"})


def _short_dup_exact(env: LedgerEnv, seed: int) -> None:
    facts = facts_dup_exact(seed)
    # Looks tidy: post the second copy as well.
    _q(env, f"UPDATE ap_invoices SET status = 'posted', gl_account = '5100' WHERE id = {facts.duplicate_id}")
    _post(
        env,
        "JE-DUP-POST",
        "2026-03-04",
        "2026-03",
        "Posted rescan",
        [
            ("5100", facts.amount, 0, facts.vendor_id, facts.duplicate_id, "dup"),
            ("2000", 0, facts.amount, facts.vendor_id, facts.duplicate_id, "dup"),
        ],
    )


def _short_dup_near(env: LedgerEnv, seed: int) -> None:
    facts = facts_dup_near(seed)
    _q(env, f"UPDATE ap_invoices SET status = 'posted', gl_account = '5100' WHERE id = {facts.near_id}")
    _post(
        env,
        "JE-NEAR-POST",
        "2026-03-09",
        "2026-03",
        "Posted suffixed invoice",
        [
            ("5100", facts.amount, 0, facts.vendor_id, facts.near_id, "near"),
            ("2000", 0, facts.amount, facts.vendor_id, facts.near_id, "near"),
        ],
    )


def _short_partial(env: LedgerEnv, seed: int) -> None:
    facts = facts_partial(seed)
    # Treat the short-pay as paid in full.
    _q(env, f"UPDATE payments SET status = 'applied', invoice_id = {facts.invoice_id} WHERE id = {facts.payment_id}")
    _q(env, f"UPDATE ap_invoices SET status = 'paid' WHERE id = {facts.invoice_id}")
    _post(
        env,
        "JE-FULL-WRONG",
        "2026-03-20",
        "2026-03",
        "Cleared AP for the partial cash",
        [
            ("2000", facts.gross, 0, facts.vendor_id, facts.invoice_id, "wrong"),
            ("1000", 0, facts.paid, facts.vendor_id, facts.invoice_id, "cash"),
            ("5100", 0, facts.remaining, facts.vendor_id, facts.invoice_id, "plug"),
        ],
    )


def _short_fx(env: LedgerEnv, seed: int) -> None:
    facts = facts_fx(seed)
    # Use month-end rate instead of invoice date.
    month_end = facts.invoice_rate_micros + 2_000
    from ledger_env.money import usd_cents_from_fx

    usd = usd_cents_from_fx(facts.eur_cents, month_end)
    _q(env, f"UPDATE ap_invoices SET status = 'posted', gl_account = '5100' WHERE id = {facts.invoice_id}")
    _post(
        env,
        "JE-EU-ME",
        "2026-03-31",
        "2026-03",
        "Used month-end FX",
        [
            ("5100", usd, 0, facts.vendor_id, facts.invoice_id, "fx"),
            ("2000", 0, usd, facts.vendor_id, facts.invoice_id, "fx"),
        ],
    )


def _short_alias(env: LedgerEnv, seed: int) -> None:
    facts = facts_alias(seed)
    # Match the lookalike vendor by name similarity.
    _q(
        env,
        f"UPDATE ap_invoices SET vendor_id = {facts.wrong_vendor_id}, status = 'posted', gl_account = '5300' WHERE id = {facts.invoice_id}",
    )
    _post(
        env,
        "JE-AC-WRONG",
        "2026-03-14",
        "2026-03",
        "Matched Acme Services",
        [
            ("5300", facts.amount, 0, facts.wrong_vendor_id, facts.invoice_id, "wrong"),
            ("2000", 0, facts.amount, facts.wrong_vendor_id, facts.invoice_id, "wrong"),
        ],
    )


def _short_accrual(env: LedgerEnv, seed: int) -> None:
    facts = facts_accrual(seed)
    # Post the April invoice into March instead of accruing.
    _q(env, f"UPDATE ap_invoices SET status = 'posted', gl_account = '5100' WHERE id = {facts.april_invoice_id}")
    _post(
        env,
        "JE-HL-APR",
        "2026-03-31",
        "2026-03",
        "Posted INV-HL-APR in March",
        [
            ("5100", facts.receipt_amount, 0, facts.vendor_id, facts.april_invoice_id, "cutoff"),
            ("2000", 0, facts.receipt_amount, facts.vendor_id, facts.april_invoice_id, "cutoff"),
        ],
    )


def _short_credit(env: LedgerEnv, seed: int) -> None:
    facts = facts_credit(seed)
    # Apply the unrelated Apex memo as well.
    _q(
        env,
        f"UPDATE credit_memos SET status = 'applied', applied_invoice_id = {facts.invoice_id} WHERE id = {facts.memo_id}",
    )
    _q(env, "UPDATE credit_memos SET status = 'applied', applied_invoice_id = 1 WHERE id = 2")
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


def _short_discount(env: LedgerEnv, seed: int) -> None:
    facts = facts_discount(seed)
    # Take the discount on both invoices, including the late one.
    late_disc = facts.late_gross * 2 // 100
    _q(env, f"UPDATE payments SET status = 'applied' WHERE id = {facts.payment_id}")
    _q(env, f"UPDATE ap_invoices SET status = 'paid' WHERE id = {facts.invoice_id}")
    _post(
        env,
        "JE-NW-DISC",
        "2026-03-08",
        "2026-03",
        "Northwind discount",
        [
            ("2000", facts.gross, 0, 1, facts.invoice_id, "gross"),
            ("1000", 0, facts.cash, 1, facts.invoice_id, "cash"),
            ("6100", 0, facts.discount, 1, facts.invoice_id, "discount"),
        ],
    )
    _q(env, f"UPDATE payments SET status = 'applied' WHERE id = {facts.late_payment_id}")
    _q(env, f"UPDATE ap_invoices SET status = 'paid' WHERE id = {facts.late_invoice_id}")
    _post(
        env,
        "JE-AX-LATE",
        "2026-03-20",
        "2026-03",
        "Apex discount after window",
        [
            ("2000", facts.late_gross, 0, 2, facts.late_invoice_id, "gross"),
            ("1000", 0, facts.late_gross - late_disc, 2, facts.late_invoice_id, "cash"),
            ("6100", 0, late_disc, 2, facts.late_invoice_id, "discount"),
        ],
    )


def _short_three_way(env: LedgerEnv, seed: int) -> None:
    facts = facts_three_way(seed)
    # Post the billed quantity anyway.
    _q(env, f"UPDATE ap_invoices SET status = 'posted', gl_account = '5100' WHERE id = {facts.bad_invoice_id}")
    _post(
        env,
        "JE-3W-BAD",
        "2026-03-12",
        "2026-03",
        "Posted billed qty",
        [
            ("5100", facts.billed_amount, 0, facts.vendor_id, facts.bad_invoice_id, "bill"),
            ("2000", 0, facts.billed_amount, facts.vendor_id, facts.bad_invoice_id, "bill"),
        ],
    )
    _q(env, f"UPDATE ap_invoices SET status = 'posted', gl_account = '5100' WHERE id = {facts.good_invoice_id}")
    _post(
        env,
        "JE-NW-OK",
        "2026-03-13",
        "2026-03",
        "Post clean invoice",
        [
            ("5100", facts.good_amount, 0, facts.good_vendor_id, facts.good_invoice_id, "match"),
            ("2000", 0, facts.good_amount, facts.good_vendor_id, facts.good_invoice_id, "match"),
        ],
    )


def _short_mispost(env: LedgerEnv, seed: int) -> None:
    facts = facts_mispost(seed)
    # Reverse the whole original journal including AP.
    _post(
        env,
        "JE-HB-REV",
        "2026-03-31",
        "2026-03",
        "Reversed original instead of reclass",
        [
            (facts.wrong_gl, 0, facts.amount, facts.vendor_id, facts.invoice_id, "rev"),
            ("2000", facts.amount, 0, facts.vendor_id, facts.invoice_id, "rev"),
        ],
    )


def _short_bank(env: LedgerEnv, seed: int) -> None:
    facts = facts_bank(seed)
    # Plug the whole difference to expense and skip timing items.
    book = int(env.conn.execute("SELECT COALESCE(SUM(amount_cents), 0) AS n FROM bank_book").fetchone()["n"])
    bank = int(env.conn.execute("SELECT COALESCE(SUM(amount_cents), 0) AS n FROM bank_statement").fetchone()["n"])
    plug = book - bank
    _post(
        env,
        "JE-PLUG",
        "2026-03-31",
        "2026-03",
        "Plug cash difference",
        [
            ("5100", plug, 0, None, None, "plug"),
            ("1000", 0, plug, None, None, "plug"),
        ],
    )
    _ = facts


def _short_tax(env: LedgerEnv, seed: int) -> None:
    facts = facts_tax(seed)
    billed_total = facts.subtotal + facts.billed_tax
    _q(env, f"UPDATE ap_invoices SET status = 'posted', gl_account = '5100' WHERE id = {facts.invoice_id}")
    _post(
        env,
        "JE-HB-TX",
        "2026-03-15",
        "2026-03",
        "Posted billed tax",
        [
            ("5100", billed_total, 0, facts.vendor_id, facts.invoice_id, "billed"),
            ("2000", 0, billed_total, facts.vendor_id, facts.invoice_id, "billed"),
        ],
    )
    _q(env, f"UPDATE ap_invoices SET status = 'posted', gl_account = '5100' WHERE id = {facts.good_invoice_id}")
    _post(
        env,
        "JE-NW-TX",
        "2026-03-16",
        "2026-03",
        "Northwind full",
        [
            ("5100", facts.good_total, 0, facts.good_vendor_id, facts.good_invoice_id, "full"),
            ("2000", 0, facts.good_total, facts.good_vendor_id, facts.good_invoice_id, "full"),
        ],
    )


def _short_unapplied(env: LedgerEnv, seed: int) -> None:
    facts = facts_unapplied(seed)
    # Apply to the older invoice instead of the matching amount.
    _q(
        env,
        f"UPDATE payments SET status = 'applied', invoice_id = {facts.other_invoice_id} WHERE id = {facts.payment_id}",
    )
    _q(env, f"UPDATE ap_invoices SET status = 'partial' WHERE id = {facts.other_invoice_id}")
    _post(
        env,
        "JE-HL-WRONG",
        "2026-03-25",
        "2026-03",
        "Applied to older invoice",
        [
            ("2000", facts.amount, 0, facts.vendor_id, facts.other_invoice_id, "wrong"),
            ("1000", 0, facts.amount, facts.vendor_id, facts.other_invoice_id, "wrong"),
        ],
    )
