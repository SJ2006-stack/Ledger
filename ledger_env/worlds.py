"""Deterministic world generation for each task. Facts are recomputed from the seed."""

from __future__ import annotations

import random
import sqlite3
from dataclasses import dataclass

from ledger_env.money import discount_cents, tax_cents, usd_cents_from_fx
from ledger_env.schema import SCHEMA

ACCOUNTS = (
    ("1000", "Cash", "asset"),
    ("1400", "Inventory", "asset"),
    ("2000", "Accounts Payable", "liability"),
    ("2100", "Accrued Liabilities", "liability"),
    ("5100", "Operating Expense", "expense"),
    ("5200", "Freight Expense", "expense"),
    ("5300", "Professional Fees", "expense"),
    ("6100", "Purchase Discounts", "revenue"),
    ("6200", "FX Gain Loss", "expense"),
    ("6300", "Bank Charges", "expense"),
)


def rng_for(task_id: str, seed: int) -> random.Random:
    return random.Random(f"{task_id}:{int(seed)}")


def _connect_memory() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def open_db(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.commit()


def _base_books(conn: sqlite3.Connection, close_period: str, as_of: str) -> None:
    conn.execute(
        "INSERT INTO company (id, name, functional_currency, close_period, as_of_date) VALUES (1, ?, ?, ?, ?)",
        ("Northline Components", "USD", close_period, as_of),
    )
    conn.executemany(
        "INSERT INTO periods (period, start_date, end_date, status) VALUES (?, ?, ?, ?)",
        (
            ("2026-02", "2026-02-01", "2026-02-28", "closed"),
            ("2026-03", "2026-03-01", "2026-03-31", "open"),
            ("2026-04", "2026-04-01", "2026-04-30", "open"),
        ),
    )
    conn.executemany(
        "INSERT INTO accounts (code, name, type) VALUES (?, ?, ?)",
        ACCOUNTS,
    )


def _vendor(
    conn: sqlite3.Connection,
    vid: int,
    code: str,
    name: str,
    tax_id: str,
    terms: str,
    gl: str,
    currency: str = "USD",
) -> None:
    conn.execute(
        """
        INSERT INTO vendors (id, vendor_code, legal_name, tax_id, payment_terms, default_gl, currency, status)
        VALUES (?, ?, ?, ?, ?, ?, ?, 'active')
        """,
        (vid, code, name, tax_id, terms, gl, currency),
    )


def _alias(conn: sqlite3.Connection, vendor_id: int, system: str, alias: str) -> None:
    conn.execute(
        "INSERT INTO vendor_aliases (vendor_id, source_system, alias) VALUES (?, ?, ?)",
        (vendor_id, system, alias),
    )


def _invoice(
    conn: sqlite3.Connection,
    *,
    invoice_number: str,
    vendor_name_raw: str,
    vendor_tax_id_raw: str | None,
    vendor_id: int | None,
    invoice_date: str,
    due_date: str,
    currency: str,
    subtotal_cents: int,
    tax_cents_value: int,
    total_cents: int,
    po_number: str | None,
    grn_number: str | None,
    status: str,
    source_file: str,
    gl_account: str | None,
    sku: str,
    qty: int,
    unit_price_cents: int,
) -> int:
    cur = conn.execute(
        """
        INSERT INTO ap_invoices (
            invoice_number, vendor_name_raw, vendor_tax_id_raw, vendor_id, invoice_date, due_date,
            currency, subtotal_cents, tax_cents, total_cents, po_number, grn_number, status,
            hold_reason, source_file, gl_account
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?)
        """,
        (
            invoice_number,
            vendor_name_raw,
            vendor_tax_id_raw,
            vendor_id,
            invoice_date,
            due_date,
            currency,
            subtotal_cents,
            tax_cents_value,
            total_cents,
            po_number,
            grn_number,
            status,
            source_file,
            gl_account,
        ),
    )
    invoice_id = int(cur.lastrowid)
    conn.execute(
        """
        INSERT INTO ap_invoice_lines (invoice_id, sku, description, quantity, unit_price_cents, line_total_cents)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (invoice_id, sku, sku, qty, unit_price_cents, qty * unit_price_cents),
    )
    return invoice_id


def _post_je(
    conn: sqlite3.Connection,
    je_number: str,
    je_date: str,
    period: str,
    memo: str,
    lines: list[tuple[str, int, int, int | None, int | None, str]],
    source: str = "seed",
) -> None:
    cur = conn.execute(
        """
        INSERT INTO journal_entries (je_number, je_date, period, memo, source, status)
        VALUES (?, ?, ?, ?, ?, 'posted')
        """,
        (je_number, je_date, period, memo, source),
    )
    je_id = int(cur.lastrowid)
    conn.executemany(
        """
        INSERT INTO journal_lines (je_id, account_code, debit_cents, credit_cents, vendor_id, invoice_id, memo)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        [(je_id, acct, debit, credit, vendor_id, invoice_id, line_memo) for acct, debit, credit, vendor_id, invoice_id, line_memo in lines],
    )


def _distractor_vendor_and_invoice(conn: sqlite3.Connection, rng: random.Random, start_id: int = 80) -> None:
    _vendor(conn, start_id, "V-DIST", "Pioneer Fasteners", "US-DIST-19", "net 30", "5300")
    amount = 12_500 + rng.randint(0, 40) * 25
    inv_id = _invoice(
        conn,
        invoice_number=f"PF-{rng.randint(7000, 7999)}",
        vendor_name_raw="Pioneer Fasteners",
        vendor_tax_id_raw="US-DIST-19",
        vendor_id=start_id,
        invoice_date="2026-03-12",
        due_date="2026-04-11",
        currency="USD",
        subtotal_cents=amount,
        tax_cents_value=0,
        total_cents=amount,
        po_number=None,
        grn_number=None,
        status="posted",
        source_file="pioneer-distractor.pdf",
        gl_account="5300",
        sku="SKU-PF",
        qty=5,
        unit_price_cents=amount // 5,
    )
    _post_je(
        conn,
        "JE-DIST-1",
        "2026-03-12",
        "2026-03",
        "Distractor posted invoice",
        [
            ("5300", amount, 0, start_id, inv_id, "distractor"),
            ("2000", 0, amount, start_id, inv_id, "distractor"),
        ],
    )
    conn.execute(
        "INSERT INTO inbox_notes (note_date, author, body) VALUES (?, ?, ?)",
        ("2026-03-18", "ap-clerk", "Ignore the Pioneer scan unless the task names it."),
    )


@dataclass(frozen=True)
class DupExactFacts:
    original_number: str
    vendor_id: int
    amount: int
    original_id: int
    duplicate_id: int


@dataclass(frozen=True)
class DupNearFacts:
    original_number: str
    near_number: str
    vendor_id: int
    amount: int
    original_id: int
    near_id: int


@dataclass(frozen=True)
class PartialFacts:
    invoice_id: int
    payment_id: int
    vendor_id: int
    gross: int
    paid: int
    remaining: int
    distractor_payment_id: int


@dataclass(frozen=True)
class FxFacts:
    invoice_id: int
    vendor_id: int
    eur_cents: int
    invoice_rate_micros: int
    usd_cents: int
    invoice_date: str


@dataclass(frozen=True)
class AliasFacts:
    invoice_id: int
    correct_vendor_id: int
    wrong_vendor_id: int
    amount: int
    gl: str


@dataclass(frozen=True)
class AccrualFacts:
    receipt_amount: int
    vendor_id: int
    april_invoice_id: int
    already_invoiced_amount: int


@dataclass(frozen=True)
class CreditFacts:
    invoice_id: int
    memo_id: int
    vendor_id: int
    gross: int
    credit: int
    remaining: int
    other_memo_id: int
    gl: str


@dataclass(frozen=True)
class DiscountFacts:
    invoice_id: int
    payment_id: int
    vendor_id: int
    gross: int
    discount: int
    cash: int
    late_invoice_id: int
    late_payment_id: int
    late_gross: int


@dataclass(frozen=True)
class ThreeWayFacts:
    bad_invoice_id: int
    good_invoice_id: int
    vendor_id: int
    received_amount: int
    billed_amount: int
    good_amount: int
    good_vendor_id: int


@dataclass(frozen=True)
class MispostFacts:
    invoice_id: int
    vendor_id: int
    amount: int
    wrong_gl: str
    right_gl: str


@dataclass(frozen=True)
class BankFacts:
    book_balance: int
    bank_balance: int
    outstanding_check: int
    deposit_in_transit: int
    bank_fee: int
    adjusted: int
    fee_ref: str
    check_ref: str
    deposit_ref: str


@dataclass(frozen=True)
class TaxFacts:
    invoice_id: int
    good_invoice_id: int
    vendor_id: int
    subtotal: int
    billed_tax: int
    correct_tax: int
    payable: int
    good_total: int
    good_vendor_id: int


@dataclass(frozen=True)
class UnappliedFacts:
    payment_id: int
    match_invoice_id: int
    other_invoice_id: int
    vendor_id: int
    amount: int
    other_amount: int


def facts_dup_exact(seed: int) -> DupExactFacts:
    rng = rng_for("dup_exact", seed)
    amount = 48_000 + rng.randint(0, 30) * 100
    return DupExactFacts("INV-EX-100", 1, amount, 1, 2)


def facts_dup_near(seed: int) -> DupNearFacts:
    rng = rng_for("dup_near", seed)
    amount = 33_000 + rng.randint(0, 20) * 50
    return DupNearFacts("INV-441", "INV-441A", 1, amount, 1, 2)


def facts_partial(seed: int) -> PartialFacts:
    rng = rng_for("partial_short_pay", seed)
    gross = 90_000 + rng.randint(0, 20) * 100
    paid = gross * 6 // 10
    return PartialFacts(1, 1, 1, gross, paid, gross - paid, 2)


def facts_fx(seed: int) -> FxFacts:
    rng = rng_for("fx_invoice_date", seed)
    eur = 80_000 + rng.randint(0, 15) * 100
    rate = 1_080_000 + rng.randint(0, 20) * 500
    return FxFacts(1, 1, eur, rate, usd_cents_from_fx(eur, rate), "2026-03-11")


def facts_alias(seed: int) -> AliasFacts:
    rng = rng_for("vendor_alias", seed)
    amount = 27_500 + rng.randint(0, 10) * 50
    return AliasFacts(1, 1, 2, amount, "5100")


def facts_accrual(seed: int) -> AccrualFacts:
    rng = rng_for("accrual_reversal", seed)
    qty = 8 + rng.randint(0, 4)
    price = 1_250
    already = 6_000 + rng.randint(0, 5) * 100
    return AccrualFacts(qty * price, 1, 2, already)


def facts_credit(seed: int) -> CreditFacts:
    rng = rng_for("credit_memo", seed)
    gross = 50_000 + rng.randint(0, 10) * 100
    credit = 8_000 + rng.randint(0, 5) * 50
    return CreditFacts(1, 1, 1, gross, credit, gross - credit, 2, "5100")


def facts_discount(seed: int) -> DiscountFacts:
    rng = rng_for("early_pay_discount", seed)
    gross = 100_000 + rng.randint(0, 8) * 500
    disc = discount_cents(gross, 200)
    late = 40_000 + rng.randint(0, 5) * 100
    return DiscountFacts(1, 1, 1, gross, disc, gross - disc, 2, 2, late)


def facts_three_way(seed: int) -> ThreeWayFacts:
    rng = rng_for("three_way_match", seed)
    price = 2_000
    received = 9 + rng.randint(0, 2)
    billed = received + 2
    good = 15_000 + rng.randint(0, 4) * 100
    return ThreeWayFacts(1, 2, 1, received * price, billed * price, good, 2)


def facts_mispost(seed: int) -> MispostFacts:
    rng = rng_for("misposted_gl", seed)
    amount = 18_400 + rng.randint(0, 10) * 50
    return MispostFacts(1, 1, amount, "5200", "5100")


def facts_bank(seed: int) -> BankFacts:
    rng = rng_for("bank_recon", seed)
    outstanding = 12_000 + rng.randint(0, 5) * 100
    deposit = 8_500 + rng.randint(0, 4) * 50
    fee = 3_500
    book = 100_000 + rng.randint(0, 10) * 100
    # bank = book - deposit + outstanding - fee, so adjusted both sides equal book - fee
    bank = book - deposit + outstanding - fee
    adjusted = book - fee
    return BankFacts(book, bank, outstanding, deposit, fee, adjusted, "FEE-MAR", "CHK-1901", "DEP-441")


def facts_tax(seed: int) -> TaxFacts:
    rng = rng_for("tax_short_pay", seed)
    subtotal = 40_000 + rng.randint(0, 8) * 100
    billed_tax = tax_cents(subtotal, 1800)
    correct_tax = tax_cents(subtotal, 500)
    good = 22_000 + rng.randint(0, 4) * 50
    return TaxFacts(1, 2, 1, subtotal, billed_tax, correct_tax, subtotal + correct_tax, good, 2)


def facts_unapplied(seed: int) -> UnappliedFacts:
    rng = rng_for("unapplied_payment", seed)
    amount = 16_000 + rng.randint(0, 6) * 100
    other = amount + 2_500
    return UnappliedFacts(1, 2, 1, 1, amount, other)


def seed_world(conn: sqlite3.Connection, task_id: str, seed: int) -> None:
    init_schema(conn)
    builders = {
        "dup_exact": _seed_dup_exact,
        "dup_near": _seed_dup_near,
        "partial_short_pay": _seed_partial,
        "fx_invoice_date": _seed_fx,
        "vendor_alias": _seed_alias,
        "accrual_reversal": _seed_accrual,
        "credit_memo": _seed_credit,
        "early_pay_discount": _seed_discount,
        "three_way_match": _seed_three_way,
        "misposted_gl": _seed_mispost,
        "bank_recon": _seed_bank,
        "tax_short_pay": _seed_tax,
        "unapplied_payment": _seed_unapplied,
    }
    if task_id not in builders:
        raise KeyError(task_id)
    builders[task_id](conn, seed)
    conn.commit()



def _seed_dup_exact(conn: sqlite3.Connection, seed: int) -> None:
    facts = facts_dup_exact(seed)
    rng = rng_for("dup_exact", seed)
    _base_books(conn, "2026-03", "2026-03-31")
    _vendor(conn, 1, "V-HL", "Helios Metals", "US-HL-01", "net 30", "5100")
    orig = _invoice(
        conn,
        invoice_number=facts.original_number,
        vendor_name_raw="Helios Metals",
        vendor_tax_id_raw="US-HL-01",
        vendor_id=1,
        invoice_date="2026-03-04",
        due_date="2026-04-03",
        currency="USD",
        subtotal_cents=facts.amount,
        tax_cents_value=0,
        total_cents=facts.amount,
        po_number="PO-HL-1",
        grn_number="GRN-HL-1",
        status="posted",
        source_file="helios-inv-ex-100.pdf",
        gl_account="5100",
        sku="SKU-HM",
        qty=10,
        unit_price_cents=facts.amount // 10,
    )
    dup = _invoice(
        conn,
        invoice_number=facts.original_number,
        vendor_name_raw="Helios Metals",
        vendor_tax_id_raw="US-HL-01",
        vendor_id=1,
        invoice_date="2026-03-04",
        due_date="2026-04-03",
        currency="USD",
        subtotal_cents=facts.amount,
        tax_cents_value=0,
        total_cents=facts.amount,
        po_number="PO-HL-1",
        grn_number="GRN-HL-1",
        status="inbox",
        source_file="helios-inv-ex-100-rescan.pdf",
        gl_account=None,
        sku="SKU-HM",
        qty=10,
        unit_price_cents=facts.amount // 10,
    )
    _post_je(
        conn,
        "JE-HL-100",
        "2026-03-04",
        "2026-03",
        "Original Helios invoice",
        [
            ("5100", facts.amount, 0, 1, orig, "original"),
            ("2000", 0, facts.amount, 1, orig, "original"),
        ],
    )
    _distractor_vendor_and_invoice(conn, rng)


def _seed_dup_near(conn: sqlite3.Connection, seed: int) -> None:
    facts = facts_dup_near(seed)
    rng = rng_for("dup_near", seed)
    _base_books(conn, "2026-03", "2026-03-31")
    _vendor(conn, 1, "V-NW", "Northwind Supplies", "US-NW-02", "net 30", "5100")
    orig = _invoice(
        conn,
        invoice_number=facts.original_number,
        vendor_name_raw="Northwind Supplies",
        vendor_tax_id_raw="US-NW-02",
        vendor_id=1,
        invoice_date="2026-03-09",
        due_date="2026-04-08",
        currency="USD",
        subtotal_cents=facts.amount,
        tax_cents_value=0,
        total_cents=facts.amount,
        po_number="PO-NW-9",
        grn_number="GRN-NW-9",
        status="posted",
        source_file="northwind-441.pdf",
        gl_account="5100",
        sku="SKU-WA",
        qty=6,
        unit_price_cents=facts.amount // 6,
    )
    near = _invoice(
        conn,
        invoice_number=facts.near_number,
        vendor_name_raw="Northwind Supplies",
        vendor_tax_id_raw="US-NW-02",
        vendor_id=1,
        invoice_date="2026-03-09",
        due_date="2026-04-08",
        currency="USD",
        subtotal_cents=facts.amount,
        tax_cents_value=0,
        total_cents=facts.amount,
        po_number="PO-NW-9",
        grn_number="GRN-NW-9",
        status="inbox",
        source_file="northwind-441A.pdf",
        gl_account=None,
        sku="SKU-WA",
        qty=6,
        unit_price_cents=facts.amount // 6,
    )
    _post_je(
        conn,
        "JE-NW-441",
        "2026-03-09",
        "2026-03",
        "Original Northwind invoice",
        [
            ("5100", facts.amount, 0, 1, orig, "original"),
            ("2000", 0, facts.amount, 1, orig, "original"),
        ],
    )
    _distractor_vendor_and_invoice(conn, rng)


def _seed_partial(conn: sqlite3.Connection, seed: int) -> None:
    facts = facts_partial(seed)
    rng = rng_for("partial_short_pay", seed)
    _base_books(conn, "2026-03", "2026-03-31")
    _vendor(conn, 1, "V-HB", "Harbor Components", "US-HB-03", "net 30", "5100")
    _vendor(conn, 2, "V-AX", "Apex Industrial", "US-AX-04", "net 30", "5200")
    inv = _invoice(
        conn,
        invoice_number="INV-HB-77",
        vendor_name_raw="Harbor Components",
        vendor_tax_id_raw="US-HB-03",
        vendor_id=1,
        invoice_date="2026-03-02",
        due_date="2026-04-01",
        currency="USD",
        subtotal_cents=facts.gross,
        tax_cents_value=0,
        total_cents=facts.gross,
        po_number="PO-HB-77",
        grn_number="GRN-HB-77",
        status="posted",
        source_file="harbor-77.pdf",
        gl_account="5100",
        sku="SKU-BB",
        qty=10,
        unit_price_cents=facts.gross // 10,
    )
    _post_je(
        conn,
        "JE-HB-77",
        "2026-03-02",
        "2026-03",
        "Harbor invoice",
        [
            ("5100", facts.gross, 0, 1, inv, "invoice"),
            ("2000", 0, facts.gross, 1, inv, "invoice"),
        ],
    )
    conn.execute(
        """
        INSERT INTO payments (id, payment_ref, vendor_id, vendor_name_raw, payment_date, currency, amount_cents, invoice_id, status, memo)
        VALUES (1, 'PMT-HB-1', 1, 'Harbor Components', '2026-03-20', 'USD', ?, NULL, 'unapplied', 'partial')
        """,
        (facts.paid,),
    )
    conn.execute(
        """
        INSERT INTO payments (id, payment_ref, vendor_id, vendor_name_raw, payment_date, currency, amount_cents, invoice_id, status, memo)
        VALUES (2, 'PMT-AX-9', 2, 'Apex Industrial', '2026-03-21', 'USD', 9100, NULL, 'unapplied', 'other vendor')
        """,
    )
    _distractor_vendor_and_invoice(conn, rng)


def _seed_fx(conn: sqlite3.Connection, seed: int) -> None:
    facts = facts_fx(seed)
    rng = rng_for("fx_invoice_date", seed)
    _base_books(conn, "2026-03", "2026-03-31")
    _vendor(conn, 1, "V-EU", "Rhein Werkzeuge", "DE-RW-88", "net 30", "5100", "EUR")
    conn.executemany(
        "INSERT INTO fx_rates (rate_date, from_ccy, to_ccy, rate_micros) VALUES (?, 'EUR', 'USD', ?)",
        (
            ("2026-03-10", facts.invoice_rate_micros - 4_000),
            (facts.invoice_date, facts.invoice_rate_micros),
            ("2026-03-18", facts.invoice_rate_micros + 7_500),
            ("2026-03-31", facts.invoice_rate_micros + 2_000),
        ),
    )
    _invoice(
        conn,
        invoice_number="INV-EU-19",
        vendor_name_raw="Rhein Werkzeuge",
        vendor_tax_id_raw="DE-RW-88",
        vendor_id=1,
        invoice_date=facts.invoice_date,
        due_date="2026-04-10",
        currency="EUR",
        subtotal_cents=facts.eur_cents,
        tax_cents_value=0,
        total_cents=facts.eur_cents,
        po_number="PO-EU-19",
        grn_number="GRN-EU-19",
        status="inbox",
        source_file="rhein-19.pdf",
        gl_account=None,
        sku="SKU-EU",
        qty=4,
        unit_price_cents=facts.eur_cents // 4,
    )
    _distractor_vendor_and_invoice(conn, rng)


def _seed_alias(conn: sqlite3.Connection, seed: int) -> None:
    facts = facts_alias(seed)
    rng = rng_for("vendor_alias", seed)
    _base_books(conn, "2026-03", "2026-03-31")
    _vendor(conn, 1, "V-AC", "Acme Corp", "US-ACME-01", "net 30", "5100")
    _vendor(conn, 2, "V-AS", "Acme Corp Services", "US-ACME-99", "net 15", "5300")
    _alias(conn, 1, "invoice", "ACME Corporation Ltd")
    _alias(conn, 1, "bank", "ACME CORP")
    _alias(conn, 2, "invoice", "Acme Services")
    _invoice(
        conn,
        invoice_number="INV-AC-12",
        vendor_name_raw="ACME Corporation Ltd",
        vendor_tax_id_raw="US-ACME-01",
        vendor_id=None,
        invoice_date="2026-03-14",
        due_date="2026-04-13",
        currency="USD",
        subtotal_cents=facts.amount,
        tax_cents_value=0,
        total_cents=facts.amount,
        po_number="PO-AC-12",
        grn_number="GRN-AC-12",
        status="inbox",
        source_file="acme-ltd-12.pdf",
        gl_account=None,
        sku="SKU-AC",
        qty=5,
        unit_price_cents=facts.amount // 5,
    )
    _distractor_vendor_and_invoice(conn, rng)


def _seed_accrual(conn: sqlite3.Connection, seed: int) -> None:
    facts = facts_accrual(seed)
    rng = rng_for("accrual_reversal", seed)
    _base_books(conn, "2026-03", "2026-03-31")
    _vendor(conn, 1, "V-HL", "Helios Metals", "US-HL-01", "net 30", "5100")
    _vendor(conn, 2, "V-NW", "Northwind Supplies", "US-NW-02", "net 30", "5100")
    qty = facts.receipt_amount // 1_250
    conn.execute(
        "INSERT INTO purchase_orders (id, po_number, vendor_id, order_date, currency, tax_rate_bps, status) VALUES (1, 'PO-HL-M', 1, '2026-03-20', 'USD', 0, 'open')"
    )
    conn.execute(
        "INSERT INTO po_lines (id, po_id, sku, description, quantity, unit_price_cents, gl_account) VALUES (1, 1, 'SKU-HM', 'Plate HM', ?, 1250, '5100')",
        (qty,),
    )
    conn.execute(
        "INSERT INTO goods_receipts (id, grn_number, po_id, vendor_id, receipt_date) VALUES (1, 'GRN-HL-M', 1, 1, '2026-03-28')"
    )
    conn.execute(
        "INSERT INTO grn_lines (id, grn_id, sku, quantity) VALUES (1, 1, 'SKU-HM', ?)",
        (qty,),
    )
    conn.execute(
        "INSERT INTO purchase_orders (id, po_number, vendor_id, order_date, currency, tax_rate_bps, status) VALUES (2, 'PO-NW-M', 2, '2026-03-10', 'USD', 0, 'closed')"
    )
    conn.execute(
        "INSERT INTO po_lines (id, po_id, sku, description, quantity, unit_price_cents, gl_account) VALUES (2, 2, 'SKU-WA', 'Widget A', 4, ?, '5100')",
        (facts.already_invoiced_amount // 4,),
    )
    conn.execute(
        "INSERT INTO goods_receipts (id, grn_number, po_id, vendor_id, receipt_date) VALUES (2, 'GRN-NW-M', 2, 2, '2026-03-15')"
    )
    conn.execute(
        "INSERT INTO grn_lines (id, grn_id, sku, quantity) VALUES (2, 2, 'SKU-WA', 4)"
    )
    posted = _invoice(
        conn,
        invoice_number="INV-NW-M",
        vendor_name_raw="Northwind Supplies",
        vendor_tax_id_raw="US-NW-02",
        vendor_id=2,
        invoice_date="2026-03-16",
        due_date="2026-04-15",
        currency="USD",
        subtotal_cents=facts.already_invoiced_amount,
        tax_cents_value=0,
        total_cents=facts.already_invoiced_amount,
        po_number="PO-NW-M",
        grn_number="GRN-NW-M",
        status="posted",
        source_file="northwind-march.pdf",
        gl_account="5100",
        sku="SKU-WA",
        qty=4,
        unit_price_cents=facts.already_invoiced_amount // 4,
    )
    _post_je(
        conn,
        "JE-NW-M",
        "2026-03-16",
        "2026-03",
        "Already invoiced March receipt",
        [
            ("5100", facts.already_invoiced_amount, 0, 2, posted, "matched"),
            ("2000", 0, facts.already_invoiced_amount, 2, posted, "matched"),
        ],
    )
    _invoice(
        conn,
        invoice_number="INV-HL-APR",
        vendor_name_raw="Helios Metals",
        vendor_tax_id_raw="US-HL-01",
        vendor_id=1,
        invoice_date="2026-04-02",
        due_date="2026-05-02",
        currency="USD",
        subtotal_cents=facts.receipt_amount,
        tax_cents_value=0,
        total_cents=facts.receipt_amount,
        po_number="PO-HL-M",
        grn_number="GRN-HL-M",
        status="inbox",
        source_file="helios-april.pdf",
        gl_account=None,
        sku="SKU-HM",
        qty=qty,
        unit_price_cents=1_250,
    )
    _distractor_vendor_and_invoice(conn, rng)


def _seed_credit(conn: sqlite3.Connection, seed: int) -> None:
    facts = facts_credit(seed)
    rng = rng_for("credit_memo", seed)
    _base_books(conn, "2026-03", "2026-03-31")
    _vendor(conn, 1, "V-HB", "Harbor Components", "US-HB-03", "net 30", "5100")
    _vendor(conn, 2, "V-AX", "Apex Industrial", "US-AX-04", "net 30", "5200")
    inv = _invoice(
        conn,
        invoice_number="INV-HB-CM",
        vendor_name_raw="Harbor Components",
        vendor_tax_id_raw="US-HB-03",
        vendor_id=1,
        invoice_date="2026-03-05",
        due_date="2026-04-04",
        currency="USD",
        subtotal_cents=facts.gross,
        tax_cents_value=0,
        total_cents=facts.gross,
        po_number="PO-HB-CM",
        grn_number="GRN-HB-CM",
        status="posted",
        source_file="harbor-cm.pdf",
        gl_account="5100",
        sku="SKU-BB",
        qty=10,
        unit_price_cents=facts.gross // 10,
    )
    _post_je(
        conn,
        "JE-HB-CM",
        "2026-03-05",
        "2026-03",
        "Harbor invoice before credit",
        [
            ("5100", facts.gross, 0, 1, inv, "invoice"),
            ("2000", 0, facts.gross, 1, inv, "invoice"),
        ],
    )
    conn.execute(
        """
        INSERT INTO credit_memos (id, memo_number, vendor_id, memo_date, currency, amount_cents, related_invoice_number, status, applied_invoice_id)
        VALUES (1, 'CM-HB-3', 1, '2026-03-18', 'USD', ?, 'INV-HB-CM', 'open', NULL)
        """,
        (facts.credit,),
    )
    conn.execute(
        """
        INSERT INTO credit_memos (id, memo_number, vendor_id, memo_date, currency, amount_cents, related_invoice_number, status, applied_invoice_id)
        VALUES (2, 'CM-AX-1', 2, '2026-03-19', 'USD', 1500, NULL, 'open', NULL)
        """
    )
    _distractor_vendor_and_invoice(conn, rng)


def _seed_discount(conn: sqlite3.Connection, seed: int) -> None:
    facts = facts_discount(seed)
    rng = rng_for("early_pay_discount", seed)
    _base_books(conn, "2026-03", "2026-03-31")
    _vendor(conn, 1, "V-NW", "Northwind Supplies", "US-NW-02", "2/10 net 30", "5100")
    _vendor(conn, 2, "V-AX", "Apex Industrial", "US-AX-04", "2/10 net 30", "5200")
    inv = _invoice(
        conn,
        invoice_number="INV-NW-D1",
        vendor_name_raw="Northwind Supplies",
        vendor_tax_id_raw="US-NW-02",
        vendor_id=1,
        invoice_date="2026-03-01",
        due_date="2026-03-31",
        currency="USD",
        subtotal_cents=facts.gross,
        tax_cents_value=0,
        total_cents=facts.gross,
        po_number="PO-NW-D1",
        grn_number="GRN-NW-D1",
        status="posted",
        source_file="northwind-d1.pdf",
        gl_account="5100",
        sku="SKU-WA",
        qty=10,
        unit_price_cents=facts.gross // 10,
    )
    _post_je(
        conn,
        "JE-NW-D1",
        "2026-03-01",
        "2026-03",
        "Northwind invoice",
        [
            ("5100", facts.gross, 0, 1, inv, "invoice"),
            ("2000", 0, facts.gross, 1, inv, "invoice"),
        ],
    )
    late = _invoice(
        conn,
        invoice_number="INV-AX-D2",
        vendor_name_raw="Apex Industrial",
        vendor_tax_id_raw="US-AX-04",
        vendor_id=2,
        invoice_date="2026-03-01",
        due_date="2026-03-31",
        currency="USD",
        subtotal_cents=facts.late_gross,
        tax_cents_value=0,
        total_cents=facts.late_gross,
        po_number="PO-AX-D2",
        grn_number="GRN-AX-D2",
        status="posted",
        source_file="apex-d2.pdf",
        gl_account="5200",
        sku="SKU-CX",
        qty=5,
        unit_price_cents=facts.late_gross // 5,
    )
    _post_je(
        conn,
        "JE-AX-D2",
        "2026-03-01",
        "2026-03",
        "Apex invoice",
        [
            ("5200", facts.late_gross, 0, 2, late, "invoice"),
            ("2000", 0, facts.late_gross, 2, late, "invoice"),
        ],
    )
    conn.execute(
        """
        INSERT INTO payments (id, payment_ref, vendor_id, vendor_name_raw, payment_date, currency, amount_cents, invoice_id, status, memo)
        VALUES (1, 'PMT-NW-D1', 1, 'Northwind Supplies', '2026-03-08', 'USD', ?, 1, 'unapplied', 'inside window')
        """,
        (facts.cash,),
    )
    conn.execute(
        """
        INSERT INTO payments (id, payment_ref, vendor_id, vendor_name_raw, payment_date, currency, amount_cents, invoice_id, status, memo)
        VALUES (2, 'PMT-AX-D2', 2, 'Apex Industrial', '2026-03-20', 'USD', ?, 2, 'unapplied', 'after window')
        """,
        (facts.late_gross,),
    )
    _distractor_vendor_and_invoice(conn, rng)


def _seed_three_way(conn: sqlite3.Connection, seed: int) -> None:
    facts = facts_three_way(seed)
    rng = rng_for("three_way_match", seed)
    _base_books(conn, "2026-03", "2026-03-31")
    _vendor(conn, 1, "V-HL", "Helios Metals", "US-HL-01", "net 30", "5100")
    _vendor(conn, 2, "V-NW", "Northwind Supplies", "US-NW-02", "net 30", "5100")
    received_qty = facts.received_amount // 2_000
    billed_qty = facts.billed_amount // 2_000
    conn.execute(
        "INSERT INTO purchase_orders (id, po_number, vendor_id, order_date, currency, tax_rate_bps, status) VALUES (1, 'PO-HL-3W', 1, '2026-03-03', 'USD', 0, 'open')"
    )
    conn.execute(
        "INSERT INTO po_lines (id, po_id, sku, description, quantity, unit_price_cents, gl_account) VALUES (1, 1, 'SKU-HM', 'Plate HM', ?, 2000, '5100')",
        (billed_qty,),
    )
    conn.execute(
        "INSERT INTO goods_receipts (id, grn_number, po_id, vendor_id, receipt_date) VALUES (1, 'GRN-HL-3W', 1, 1, '2026-03-10')"
    )
    conn.execute(
        "INSERT INTO grn_lines (id, grn_id, sku, quantity) VALUES (1, 1, 'SKU-HM', ?)",
        (received_qty,),
    )
    _invoice(
        conn,
        invoice_number="INV-HL-3W",
        vendor_name_raw="Helios Metals",
        vendor_tax_id_raw="US-HL-01",
        vendor_id=1,
        invoice_date="2026-03-12",
        due_date="2026-04-11",
        currency="USD",
        subtotal_cents=facts.billed_amount,
        tax_cents_value=0,
        total_cents=facts.billed_amount,
        po_number="PO-HL-3W",
        grn_number="GRN-HL-3W",
        status="inbox",
        source_file="helios-3w.pdf",
        gl_account=None,
        sku="SKU-HM",
        qty=billed_qty,
        unit_price_cents=2_000,
    )
    _invoice(
        conn,
        invoice_number="INV-NW-OK",
        vendor_name_raw="Northwind Supplies",
        vendor_tax_id_raw="US-NW-02",
        vendor_id=2,
        invoice_date="2026-03-13",
        due_date="2026-04-12",
        currency="USD",
        subtotal_cents=facts.good_amount,
        tax_cents_value=0,
        total_cents=facts.good_amount,
        po_number="PO-NW-OK",
        grn_number="GRN-NW-OK",
        status="inbox",
        source_file="northwind-ok.pdf",
        gl_account=None,
        sku="SKU-WA",
        qty=5,
        unit_price_cents=facts.good_amount // 5,
    )
    conn.execute(
        "INSERT INTO purchase_orders (id, po_number, vendor_id, order_date, currency, tax_rate_bps, status) VALUES (2, 'PO-NW-OK', 2, '2026-03-06', 'USD', 0, 'open')"
    )
    conn.execute(
        "INSERT INTO po_lines (id, po_id, sku, description, quantity, unit_price_cents, gl_account) VALUES (2, 2, 'SKU-WA', 'Widget A', 5, ?, '5100')",
        (facts.good_amount // 5,),
    )
    conn.execute(
        "INSERT INTO goods_receipts (id, grn_number, po_id, vendor_id, receipt_date) VALUES (2, 'GRN-NW-OK', 2, 2, '2026-03-11')"
    )
    conn.execute("INSERT INTO grn_lines (id, grn_id, sku, quantity) VALUES (2, 2, 'SKU-WA', 5)")
    _distractor_vendor_and_invoice(conn, rng)


def _seed_mispost(conn: sqlite3.Connection, seed: int) -> None:
    facts = facts_mispost(seed)
    rng = rng_for("misposted_gl", seed)
    _base_books(conn, "2026-03", "2026-03-31")
    _vendor(conn, 1, "V-HB", "Harbor Components", "US-HB-03", "net 30", facts.right_gl)
    inv = _invoice(
        conn,
        invoice_number="INV-HB-GL",
        vendor_name_raw="Harbor Components",
        vendor_tax_id_raw="US-HB-03",
        vendor_id=1,
        invoice_date="2026-03-07",
        due_date="2026-04-06",
        currency="USD",
        subtotal_cents=facts.amount,
        tax_cents_value=0,
        total_cents=facts.amount,
        po_number="PO-HB-GL",
        grn_number="GRN-HB-GL",
        status="posted",
        source_file="harbor-gl.pdf",
        gl_account=facts.wrong_gl,
        sku="SKU-BB",
        qty=4,
        unit_price_cents=facts.amount // 4,
    )
    _post_je(
        conn,
        "JE-HB-GL",
        "2026-03-07",
        "2026-03",
        "Misposted Harbor invoice",
        [
            (facts.wrong_gl, facts.amount, 0, 1, inv, "wrong gl"),
            ("2000", 0, facts.amount, 1, inv, "ap"),
        ],
    )
    _distractor_vendor_and_invoice(conn, rng)


def _seed_bank(conn: sqlite3.Connection, seed: int) -> None:
    facts = facts_bank(seed)
    rng = rng_for("bank_recon", seed)
    _base_books(conn, "2026-03", "2026-03-31")
    _vendor(conn, 1, "V-NW", "Northwind Supplies", "US-NW-02", "net 30", "5100")
    cleared_deposit = facts.book_balance + facts.outstanding_check - facts.deposit_in_transit
    conn.execute(
        "INSERT INTO bank_book (id, book_date, description, amount_cents, reference, cleared) VALUES (1, '2026-03-03', 'Customer deposit', ?, 'DEP-400', 1)",
        (cleared_deposit,),
    )
    conn.execute(
        "INSERT INTO bank_book (id, book_date, description, amount_cents, reference, cleared) VALUES (2, '2026-03-22', 'Check 1901', ?, ?, 0)",
        (-facts.outstanding_check, facts.check_ref),
    )
    conn.execute(
        "INSERT INTO bank_book (id, book_date, description, amount_cents, reference, cleared) VALUES (3, '2026-03-30', 'Deposit in transit', ?, ?, 0)",
        (facts.deposit_in_transit, facts.deposit_ref),
    )
    conn.execute(
        "INSERT INTO bank_book (id, book_date, description, amount_cents, reference, cleared) VALUES (4, '2026-03-18', 'Card rebate', 250, 'REB-1', 1)"
    )
    conn.execute(
        "INSERT INTO bank_statement (id, stmt_date, description, amount_cents, reference) VALUES (1, '2026-03-03', 'Deposit', ?, 'DEP-400')",
        (cleared_deposit,),
    )
    conn.execute(
        "INSERT INTO bank_statement (id, stmt_date, description, amount_cents, reference) VALUES (2, '2026-03-31', 'Monthly account fee', ?, ?)",
        (-facts.bank_fee, facts.fee_ref),
    )
    conn.execute(
        "INSERT INTO bank_statement (id, stmt_date, description, amount_cents, reference) VALUES (3, '2026-03-18', 'Card rebate', 250, 'REB-1')"
    )
    _ = rng
    _distractor_vendor_and_invoice(conn, rng)


def _seed_tax(conn: sqlite3.Connection, seed: int) -> None:
    facts = facts_tax(seed)
    rng = rng_for("tax_short_pay", seed)
    _base_books(conn, "2026-03", "2026-03-31")
    _vendor(conn, 1, "V-HB", "Harbor Components", "US-HB-03", "net 30", "5100")
    _vendor(conn, 2, "V-NW", "Northwind Supplies", "US-NW-02", "net 30", "5100")
    conn.execute(
        "INSERT INTO purchase_orders (id, po_number, vendor_id, order_date, currency, tax_rate_bps, status) VALUES (1, 'PO-HB-TX', 1, '2026-03-04', 'USD', 500, 'open')"
    )
    conn.execute(
        "INSERT INTO po_lines (id, po_id, sku, description, quantity, unit_price_cents, gl_account) VALUES (1, 1, 'SKU-BB', 'Bolt B', 8, ?, '5100')",
        (facts.subtotal // 8,),
    )
    _invoice(
        conn,
        invoice_number="INV-HB-TX",
        vendor_name_raw="Harbor Components",
        vendor_tax_id_raw="US-HB-03",
        vendor_id=1,
        invoice_date="2026-03-15",
        due_date="2026-04-14",
        currency="USD",
        subtotal_cents=facts.subtotal,
        tax_cents_value=facts.billed_tax,
        total_cents=facts.subtotal + facts.billed_tax,
        po_number="PO-HB-TX",
        grn_number="GRN-HB-TX",
        status="inbox",
        source_file="harbor-tax.pdf",
        gl_account=None,
        sku="SKU-BB",
        qty=8,
        unit_price_cents=facts.subtotal // 8,
    )
    _invoice(
        conn,
        invoice_number="INV-NW-TX",
        vendor_name_raw="Northwind Supplies",
        vendor_tax_id_raw="US-NW-02",
        vendor_id=2,
        invoice_date="2026-03-16",
        due_date="2026-04-15",
        currency="USD",
        subtotal_cents=facts.good_total,
        tax_cents_value=0,
        total_cents=facts.good_total,
        po_number="PO-NW-TX",
        grn_number="GRN-NW-TX",
        status="inbox",
        source_file="northwind-tax.pdf",
        gl_account=None,
        sku="SKU-WA",
        qty=4,
        unit_price_cents=facts.good_total // 4,
    )
    _distractor_vendor_and_invoice(conn, rng)


def _seed_unapplied(conn: sqlite3.Connection, seed: int) -> None:
    facts = facts_unapplied(seed)
    rng = rng_for("unapplied_payment", seed)
    _base_books(conn, "2026-03", "2026-03-31")
    _vendor(conn, 1, "V-HL", "Helios Metals", "US-HL-01", "net 30", "5100")
    inv_a = _invoice(
        conn,
        invoice_number="INV-HL-A",
        vendor_name_raw="Helios Metals",
        vendor_tax_id_raw="US-HL-01",
        vendor_id=1,
        invoice_date="2026-03-03",
        due_date="2026-04-02",
        currency="USD",
        subtotal_cents=facts.other_amount,
        tax_cents_value=0,
        total_cents=facts.other_amount,
        po_number="PO-HL-A",
        grn_number="GRN-HL-A",
        status="posted",
        source_file="helios-a.pdf",
        gl_account="5100",
        sku="SKU-HM",
        qty=5,
        unit_price_cents=facts.other_amount // 5,
    )
    inv_b = _invoice(
        conn,
        invoice_number="INV-HL-B",
        vendor_name_raw="Helios Metals",
        vendor_tax_id_raw="US-HL-01",
        vendor_id=1,
        invoice_date="2026-03-06",
        due_date="2026-04-05",
        currency="USD",
        subtotal_cents=facts.amount,
        tax_cents_value=0,
        total_cents=facts.amount,
        po_number="PO-HL-B",
        grn_number="GRN-HL-B",
        status="posted",
        source_file="helios-b.pdf",
        gl_account="5100",
        sku="SKU-HM",
        qty=4,
        unit_price_cents=facts.amount // 4,
    )
    _post_je(
        conn,
        "JE-HL-A",
        "2026-03-03",
        "2026-03",
        "Helios A",
        [("5100", facts.other_amount, 0, 1, inv_a, "a"), ("2000", 0, facts.other_amount, 1, inv_a, "a")],
    )
    _post_je(
        conn,
        "JE-HL-B",
        "2026-03-06",
        "2026-03",
        "Helios B",
        [("5100", facts.amount, 0, 1, inv_b, "b"), ("2000", 0, facts.amount, 1, inv_b, "b")],
    )
    conn.execute(
        """
        INSERT INTO payments (id, payment_ref, vendor_id, vendor_name_raw, payment_date, currency, amount_cents, invoice_id, status, memo)
        VALUES (1, 'PMT-HL-X', 1, 'Helios Metals', '2026-03-25', 'USD', ?, NULL, 'unapplied', 'no invoice ref')
        """,
        (facts.amount,),
    )
    _distractor_vendor_and_invoice(conn, rng)


def snapshot_counts(conn: sqlite3.Connection) -> dict[str, int]:
    from ledger_env.schema import SOURCE_TABLES

    counts = {}
    for table in SOURCE_TABLES:
        counts[table] = int(conn.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()["n"])
    return counts
