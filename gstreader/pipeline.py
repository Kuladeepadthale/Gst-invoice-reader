"""Run everything on a batch: read, check, find duplicates and unusual bills, reconcile."""
from datetime import date

from .anomaly import find_anomalies
from .checks import check_invoice
from .duplicates import find_duplicates
from .reconcile import load_gstr2b, reconcile


def analyze(files, extractor, gstr2b=None, company_gstin=None, today=None):
    """files: list of (name, bytes). gstr2b: JSON bytes/str/dict or None."""
    invoices = []
    for i, (name, data) in enumerate(files, start=1):
        inv = extractor.read(name, data)
        inv.id = i
        invoices.append(inv)
    issues = []
    for inv in invoices:
        issues += check_invoice(inv, company_gstin, today or date.today())
    issues += find_duplicates(invoices)
    issues += find_anomalies(invoices)
    recon = reconcile(invoices, load_gstr2b(gstr2b)) if gstr2b else []

    worst = {}
    for issue in issues:
        if worst.get(issue.invoice_id) != "error":
            worst[issue.invoice_id] = issue.severity
    rows = []
    for inv in invoices:
        d = inv.as_dict()
        d["status"] = {"error": "Error", "warning": "Check"}.get(worst.get(inv.id), "OK")
        rows.append(d)

    books_itc = sum(inv.tax() for inv in invoices)
    summary = {
        "invoices": len(invoices),
        "with_errors": sum(r["status"] == "Error" for r in rows),
        "to_check": sum(r["status"] == "Check" for r in rows),
        "itc_in_books": round(books_itc, 2),
    }
    if recon:
        summary["itc_at_risk"] = round(sum(r["itc_at_risk"] for r in recon), 2)
        summary["itc_matched"] = round(sum(r["books_tax"] or 0 for r in recon if r["status"] == "Matched"), 2)
        summary["only_in_gstr2b"] = sum(r["status"] == "Only in GSTR-2B" for r in recon)
    return {"summary": summary, "invoices": rows, "issues": [i.as_dict() for i in issues],
            "reconciliation": recon}
