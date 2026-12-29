"""SQLite schema for the AP reconciliation books."""

SCHEMA = """
CREATE TABLE company (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    functional_currency TEXT NOT NULL,
    close_period TEXT NOT NULL,
    as_of_date TEXT NOT NULL
);

CREATE TABLE periods (
    period TEXT PRIMARY KEY,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    status TEXT NOT NULL
);

CREATE TABLE accounts (
    code TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    type TEXT NOT NULL
);

CREATE TABLE vendors (
    id INTEGER PRIMARY KEY,
    vendor_code TEXT NOT NULL UNIQUE,
    legal_name TEXT NOT NULL,
    tax_id TEXT NOT NULL,
    payment_terms TEXT NOT NULL,
    default_gl TEXT NOT NULL,
    currency TEXT NOT NULL,
    status TEXT NOT NULL
);

CREATE TABLE vendor_aliases (
    id INTEGER PRIMARY KEY,
    vendor_id INTEGER NOT NULL REFERENCES vendors(id),
    source_system TEXT NOT NULL,
    alias TEXT NOT NULL
);

CREATE TABLE fx_rates (
    rate_date TEXT NOT NULL,
    from_ccy TEXT NOT NULL,
    to_ccy TEXT NOT NULL,
    rate_micros INTEGER NOT NULL,
    PRIMARY KEY (rate_date, from_ccy, to_ccy)
);

CREATE TABLE purchase_orders (
    id INTEGER PRIMARY KEY,
    po_number TEXT NOT NULL UNIQUE,
    vendor_id INTEGER NOT NULL REFERENCES vendors(id),
    order_date TEXT NOT NULL,
    currency TEXT NOT NULL,
    tax_rate_bps INTEGER NOT NULL,
    status TEXT NOT NULL
);

CREATE TABLE po_lines (
    id INTEGER PRIMARY KEY,
    po_id INTEGER NOT NULL REFERENCES purchase_orders(id),
    sku TEXT NOT NULL,
    description TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    unit_price_cents INTEGER NOT NULL,
    gl_account TEXT NOT NULL
);

CREATE TABLE goods_receipts (
    id INTEGER PRIMARY KEY,
    grn_number TEXT NOT NULL UNIQUE,
    po_id INTEGER NOT NULL REFERENCES purchase_orders(id),
    vendor_id INTEGER NOT NULL REFERENCES vendors(id),
    receipt_date TEXT NOT NULL
);

CREATE TABLE grn_lines (
    id INTEGER PRIMARY KEY,
    grn_id INTEGER NOT NULL REFERENCES goods_receipts(id),
    sku TEXT NOT NULL,
    quantity INTEGER NOT NULL
);

CREATE TABLE ap_invoices (
    id INTEGER PRIMARY KEY,
    invoice_number TEXT NOT NULL,
    vendor_name_raw TEXT NOT NULL,
    vendor_tax_id_raw TEXT,
    vendor_id INTEGER REFERENCES vendors(id),
    invoice_date TEXT NOT NULL,
    due_date TEXT NOT NULL,
    currency TEXT NOT NULL,
    subtotal_cents INTEGER NOT NULL,
    tax_cents INTEGER NOT NULL,
    total_cents INTEGER NOT NULL,
    po_number TEXT,
    grn_number TEXT,
    status TEXT NOT NULL,
    hold_reason TEXT NOT NULL DEFAULT '',
    source_file TEXT NOT NULL,
    gl_account TEXT
);

CREATE TABLE ap_invoice_lines (
    id INTEGER PRIMARY KEY,
    invoice_id INTEGER NOT NULL REFERENCES ap_invoices(id),
    sku TEXT NOT NULL,
    description TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    unit_price_cents INTEGER NOT NULL,
    line_total_cents INTEGER NOT NULL
);

CREATE TABLE credit_memos (
    id INTEGER PRIMARY KEY,
    memo_number TEXT NOT NULL,
    vendor_id INTEGER NOT NULL REFERENCES vendors(id),
    memo_date TEXT NOT NULL,
    currency TEXT NOT NULL,
    amount_cents INTEGER NOT NULL,
    related_invoice_number TEXT,
    status TEXT NOT NULL,
    applied_invoice_id INTEGER
);

CREATE TABLE payments (
    id INTEGER PRIMARY KEY,
    payment_ref TEXT NOT NULL,
    vendor_id INTEGER REFERENCES vendors(id),
    vendor_name_raw TEXT NOT NULL,
    payment_date TEXT NOT NULL,
    currency TEXT NOT NULL,
    amount_cents INTEGER NOT NULL,
    invoice_id INTEGER,
    status TEXT NOT NULL,
    memo TEXT NOT NULL DEFAULT ''
);

CREATE TABLE bank_statement (
    id INTEGER PRIMARY KEY,
    stmt_date TEXT NOT NULL,
    description TEXT NOT NULL,
    amount_cents INTEGER NOT NULL,
    reference TEXT NOT NULL
);

CREATE TABLE bank_book (
    id INTEGER PRIMARY KEY,
    book_date TEXT NOT NULL,
    description TEXT NOT NULL,
    amount_cents INTEGER NOT NULL,
    reference TEXT NOT NULL,
    cleared INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE journal_entries (
    id INTEGER PRIMARY KEY,
    je_number TEXT NOT NULL UNIQUE,
    je_date TEXT NOT NULL,
    period TEXT NOT NULL,
    memo TEXT NOT NULL,
    source TEXT NOT NULL,
    status TEXT NOT NULL
);

CREATE TABLE journal_lines (
    id INTEGER PRIMARY KEY,
    je_id INTEGER NOT NULL REFERENCES journal_entries(id),
    account_code TEXT NOT NULL,
    debit_cents INTEGER NOT NULL DEFAULT 0,
    credit_cents INTEGER NOT NULL DEFAULT 0,
    vendor_id INTEGER,
    invoice_id INTEGER,
    memo TEXT NOT NULL DEFAULT ''
);

CREATE TABLE recon_items (
    id INTEGER PRIMARY KEY,
    recon_type TEXT NOT NULL,
    item_type TEXT NOT NULL,
    reference TEXT NOT NULL,
    amount_cents INTEGER NOT NULL,
    as_of_date TEXT NOT NULL,
    status TEXT NOT NULL
);

CREATE TABLE workpapers (
    id INTEGER PRIMARY KEY,
    key TEXT NOT NULL UNIQUE,
    value TEXT NOT NULL
);

CREATE TABLE inbox_notes (
    id INTEGER PRIMARY KEY,
    note_date TEXT NOT NULL,
    author TEXT NOT NULL,
    body TEXT NOT NULL
);
"""

# Tables the agent may change. Source documents stay intact.
WRITABLE_TABLES = {
    "journal_entries",
    "journal_lines",
    "recon_items",
    "workpapers",
    "ap_invoices",
    "credit_memos",
    "payments",
    "bank_book",
}

# Columns the agent may update on source-like tables.
UPDATABLE_COLUMNS = {
    "ap_invoices": {"vendor_id", "status", "hold_reason", "gl_account"},
    "credit_memos": {"status", "applied_invoice_id"},
    "payments": {"vendor_id", "invoice_id", "status", "memo"},
    "bank_book": {"cleared"},
}

SOURCE_TABLES = (
    "vendors",
    "vendor_aliases",
    "fx_rates",
    "purchase_orders",
    "po_lines",
    "goods_receipts",
    "grn_lines",
    "ap_invoices",
    "ap_invoice_lines",
    "credit_memos",
    "payments",
    "bank_statement",
    "bank_book",
    "accounts",
    "periods",
    "company",
    "inbox_notes",
)
