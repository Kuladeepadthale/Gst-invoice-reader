"""Find the same bill entered twice, even when the number is written differently."""
import re

from .models import Issue
from .parsing import financial_year


def norm_no(no):
    """'INV/0042', 'inv-42', 'INV 042' -> 'INV42'."""
    if not no:
        return ""
    s = re.sub(r"[^A-Z0-9]", "", str(no).upper())
    return re.sub(r"(?<![0-9])0+(?=[0-9])", "", s)


def find_duplicates(invoices, near_days=7):
    issues, seen = [], {}
    for inv in invoices:
        if not (inv.supplier_gstin and inv.invoice_no):
            continue
        fy = financial_year(inv.invoice_date) if inv.invoice_date else ""
        key = (inv.supplier_gstin, norm_no(inv.invoice_no), fy)
        if key in seen:
            issues.append(Issue(inv.id, "duplicate", "error",
                                f"Same supplier and invoice number as {seen[key].file}: do not claim ITC twice",
                                "invoice_no"))
        else:
            seen[key] = inv
    for i, a in enumerate(invoices):
        for b in invoices[i + 1:]:
            if (a.supplier_gstin and a.supplier_gstin == b.supplier_gstin and a.total and b.total
                    and abs(a.total - b.total) <= 1 and norm_no(a.invoice_no) != norm_no(b.invoice_no)
                    and a.invoice_date and b.invoice_date
                    and abs((a.invoice_date - b.invoice_date).days) <= near_days):
                issues.append(Issue(b.id, "possible_duplicate", "warning",
                                    f"Same supplier, same amount and close date as {a.file} "
                                    f"(invoice {a.invoice_no}): check it is a separate purchase"))
    return issues
