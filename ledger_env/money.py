"""Cent arithmetic used by seeders and hidden graders."""

from decimal import Decimal, ROUND_HALF_UP


def usd_cents_from_fx(foreign_cents: int, rate_micros: int) -> int:
    """Convert foreign cents to functional cents. rate_micros is rate * 1_000_000."""
    raw = Decimal(foreign_cents) * Decimal(rate_micros) / Decimal(1_000_000)
    return int(raw.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def discount_cents(gross_cents: int, bps: int) -> int:
    raw = Decimal(gross_cents) * Decimal(bps) / Decimal(10_000)
    return int(raw.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def tax_cents(subtotal_cents: int, tax_rate_bps: int) -> int:
    raw = Decimal(subtotal_cents) * Decimal(tax_rate_bps) / Decimal(10_000)
    return int(raw.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
