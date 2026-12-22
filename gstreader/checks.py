"""GST checks on each invoice. Errors can cost input tax credit; warnings need a look."""
from datetime import date

from . import gstin as G
from .models import Invoice, Issue
from .parsing import financial_year

KNOWN_RATES = (0, 0.1, 0.25, 1, 1.5, 3, 5, 6, 7.5, 12, 18, 28, 40)
GST_2_START = date(2025, 9, 22)      # 12% and 28% slabs largely removed from this date
TOLERANCE = 1.0                       # rupees, for rounding


def itc_deadline(d: date):
    """Section 16(4): ITC is claimable up to 30 November after the end of the financial year
    (or the annual return date, if earlier). This uses 30 November only."""
    fy_end_year = d.year + 1 if d.month >= 4 else d.year
    return date(fy_end_year, 11, 30)


def check_invoice(inv: Invoice, company_gstin=None, today=None):
    today = today or date.today()
    out = []

    def add(code, severity, message, field=None):
        out.append(Issue(inv.id, code, severity, message, field))

    if inv.method.startswith("no text found"):
        add("unreadable", "error", "No text found: this looks like a scan or photo. Connect Azure Document "
            "Intelligence to read it, or enter it by hand")
        return out
    missing = inv.missing()
    if missing:
        names = ", ".join(f.replace("_", " ").replace("gstin", "GSTIN") for f in missing)
        add("missing_field", "error", f"Could not read: {names}", missing[0])

    for f in ("supplier_gstin", "buyer_gstin"):
        value = getattr(inv, f)
        if value:
            reason = G.validate(value)
            if reason:
                label = "Supplier GSTIN" if f == "supplier_gstin" else "Buyer GSTIN"
                add("bad_gstin", "error", f"{label} {value}: {reason}", f)
    if inv.supplier_gstin and inv.supplier_gstin == inv.buyer_gstin:
        add("same_gstin", "error", "Supplier and buyer GSTIN are the same", "buyer_gstin")
    if company_gstin and inv.buyer_gstin and inv.buyer_gstin != company_gstin.upper():
        add("not_your_gstin", "error",
            f"Invoice is addressed to {inv.buyer_gstin}, not your GSTIN {company_gstin.upper()}", "buyer_gstin")
    if company_gstin and not inv.buyer_gstin:
        add("no_buyer_gstin", "warning", "Your GSTIN is not on the invoice; ITC needs it", "buyer_gstin")

    cgst, sgst, igst = inv.cgst or 0, inv.sgst or 0, inv.igst or 0
    pos = inv.place_of_supply or (inv.buyer_gstin or company_gstin or "")[:2] or None
    if inv.supplier_gstin and pos and (cgst or sgst or igst):
        intra = inv.supplier_gstin[:2] == pos
        if intra and igst:
            add("wrong_tax_type", "error", f"Supply within {G.STATES.get(pos, pos)} should charge CGST + SGST, "
                "not IGST", "igst")
        if not intra and (cgst or sgst):
            add("wrong_tax_type", "error", "Inter-state supply should charge IGST, not CGST + SGST", "cgst")
    if abs(cgst - sgst) > TOLERANCE:
        add("cgst_sgst_differ", "error", f"CGST {cgst:,.2f} and SGST {sgst:,.2f} should be equal", "sgst")

    if inv.taxable_value and inv.total is not None:
        expected = inv.taxable_value + inv.tax()
        if abs(expected - inv.total) > TOLERANCE:
            add("total_mismatch", "error", f"Taxable value + tax = {expected:,.2f}, but invoice total is "
                f"{inv.total:,.2f}", "total")
    if inv.taxable_value:
        rate = (cgst + sgst + igst) / inv.taxable_value * 100
        nearest = min(KNOWN_RATES, key=lambda r: abs(r - rate))
        if abs(nearest - rate) > 0.2:
            add("odd_rate", "warning", f"Tax works out to {rate:.2f}%, which is not a standard GST rate "
                "(may be fine if items have different rates)")
        elif nearest in (12, 28) and inv.invoice_date and inv.invoice_date >= GST_2_START:
            add("old_slab", "warning", f"{nearest}% rate on an invoice after 22 Sep 2025, when most "
                "12% and 28% items moved to 5%, 18% or 40%: check the rate")

    if inv.invoice_date:
        if inv.invoice_date > today:
            add("future_date", "error", "Invoice date is in the future", "invoice_date")
        else:
            deadline = itc_deadline(inv.invoice_date)
            if today > deadline:
                add("itc_time_limit", "warning", f"ITC for FY {financial_year(inv.invoice_date)} could be "
                    f"claimed only up to {deadline:%d %b %Y} (section 16(4))", "invoice_date")
    if inv.invoice_no and (len(inv.invoice_no) > 16 or not all(c.isalnum() or c in "-/" for c in inv.invoice_no)):
        add("invoice_no_format", "warning", "Invoice number should be at most 16 characters: letters, digits, "
            "- and / only", "invoice_no")
    return out
