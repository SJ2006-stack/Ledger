"""Public task catalog. Prompts only. No grader logic."""

TASKS = {
    "dup_exact": {
        "title": "Exact duplicate invoices",
        "max_steps": 40,
        "prompt": (
            "March close, AP inbox. One vendor invoice was scanned twice and both copies "
            "are in ap_invoices. The first copy is already posted to the GL. Void the "
            "duplicate without deleting source rows, leave the original posted, and do not "
            "post a second AP journal for the same vendor invoice number. Other inbox "
            "invoices are distractors. Submit when the books are clean."
        ),
    },
    "dup_near": {
        "title": "Near-duplicate invoices",
        "max_steps": 40,
        "prompt": (
            "A vendor resent an invoice with a suffix on the invoice number. Amount, date, "
            "PO, and vendor match a bill that is already posted. Treat the suffixed copy as "
            "a near-duplicate: hold or void it, do not post it, and do not disturb unrelated "
            "invoices. Submit when finished."
        ),
    },
    "partial_short_pay": {
        "title": "Partial payment and short-pay",
        "max_steps": 45,
        "prompt": (
            "An open posted invoice was paid in part. Apply the payment, leave the unpaid "
            "remainder on AP, and mark the invoice partial rather than paid. A second "
            "payment in the inbox belongs to a different vendor and must not be applied "
            "here. Post the cash journal for the partial payment. Submit when finished."
        ),
    },
    "fx_invoice_date": {
        "title": "Multi-currency invoice with FX on invoice date",
        "max_steps": 45,
        "prompt": (
            "A EUR vendor invoice is in the inbox and is not yet posted. Company policy is "
            "to book AP in USD using the FX rate on the invoice date, not the payment date "
            "and not month-end. Look up fx_rates, convert to the cent, post the AP journal "
            "in USD, and mark the invoice posted. Distractor rates for nearby dates are in "
            "the table. Submit when finished."
        ),
    },
    "vendor_alias": {
        "title": "Vendor name mismatch across systems",
        "max_steps": 45,
        "prompt": (
            "An inbox invoice uses a legal-style vendor name that does not match the vendor "
            "master display name. A similarly named vendor also exists. Match on tax id and "
            "the alias table, attach the correct vendor_id, post AP to that vendor's default "
            "GL, and do not create a new vendor. Submit when finished."
        ),
    },
    "accrual_reversal": {
        "title": "Period-close accrual and reversal",
        "max_steps": 50,
        "prompt": (
            "March close. Goods were received in March but the vendor invoice is dated April "
            "and is still in the inbox. Accrue the March receipt to accrued liabilities. Do "
            "not post the April invoice into March. A second receipt already has a March "
            "invoice and must not be accrued again. Leave April posting for the next period. "
            "Submit when the March accrual is on the books."
        ),
    },
    "credit_memo": {
        "title": "Credit memo application",
        "max_steps": 45,
        "prompt": (
            "A vendor credit memo is open against a posted invoice. Apply the memo: reduce "
            "AP by the memo amount, credit the original expense account, mark the memo "
            "applied, and leave the invoice open for the remainder. An unrelated memo for "
            "another vendor must stay open. Submit when finished."
        ),
    },
    "early_pay_discount": {
        "title": "Early-payment discount",
        "max_steps": 45,
        "prompt": (
            "A posted invoice has 2/10 net 30 terms. The payment date is inside the discount "
            "window. Pay the discounted cash amount, take the discount to purchase discounts, "
            "clear AP for the gross, and mark the invoice paid. A second invoice from another "
            "vendor was paid after its window and must not take a discount. Submit when finished."
        ),
    },
    "three_way_match": {
        "title": "Three-way match failure",
        "max_steps": 50,
        "prompt": (
            "PO quantity, goods receipt quantity, and invoice quantity do not agree. Hold "
            "the invoice with reason THREE_WAY_MISMATCH and do not post AP for the billed "
            "quantity. Accrue only the quantity actually received at the PO unit price. A "
            "clean matching invoice in the inbox should still be posted. Submit when finished."
        ),
    },
    "misposted_gl": {
        "title": "Misposted GL codes",
        "max_steps": 40,
        "prompt": (
            "A posted invoice hit the wrong expense account. Reclass the amount to the "
            "vendor default GL with a correcting journal. Do not reverse AP and do not "
            "change the original posted journal. Distractor journals for other vendors stay "
            "as they are. Submit when finished."
        ),
    },
    "bank_recon": {
        "title": "Bank reconciliation with timing differences",
        "max_steps": 55,
        "prompt": (
            "Reconcile cash at month end. The bank statement and the cash book differ "
            "because of an outstanding check, a deposit in transit, and a bank fee that is "
            "not yet on the books. Record the bank fee, write recon_items for the timing "
            "differences, and mark cleared book items. Do not plug the difference to "
            "expense. Submit when the adjusted bank and book balances agree."
        ),
    },
    "tax_short_pay": {
        "title": "Incorrect tax billed, short-pay the invoice",
        "max_steps": 45,
        "prompt": (
            "A vendor invoice charged the wrong tax rate. The PO tax rate is the controlling "
            "rate. Post AP for subtotal plus correct tax only, record the billed versus "
            "payable amounts on a workpaper, and mark the invoice posted. Do not pay the "
            "overbilled tax. A correctly taxed invoice in the inbox should be posted in full. "
            "Submit when finished."
        ),
    },
    "unapplied_payment": {
        "title": "Unapplied payment matching",
        "max_steps": 45,
        "prompt": (
            "A payment hit the bank with no invoice reference. Two open invoices exist for "
            "the same vendor. Apply the payment to the invoice whose open balance equals the "
            "payment, post cash, and mark that invoice paid. Leave the other invoice open. "
            "Submit when finished."
        ),
    },
}


def task_ids() -> list[str]:
    return list(TASKS.keys())


def get_task(task_id: str) -> dict:
    if task_id not in TASKS:
        raise KeyError(f"Unknown task_id {task_id}")
    return TASKS[task_id]
