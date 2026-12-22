"""Match your purchase invoices with GSTR-2B, the ITC statement from the GST portal."""
import json

from . import parsing
from .duplicates import norm_no

TOLERANCE = 1.0


def load_gstr2b(data):
    """Accepts the portal JSON (data.docdata.b2b) or a file with docdata at the top level."""
    doc = json.loads(data) if isinstance(data, (str, bytes)) else data
    if not isinstance(doc, dict):
        raise ValueError("expected a JSON object")
    docdata = (doc.get("data") if isinstance(doc.get("data"), dict) else doc).get("docdata") or {}
    if not docdata.get("b2b"):
        raise ValueError("no B2B invoices found (expected data.docdata.b2b)")
    records = []
    for supplier in docdata.get("b2b", []):
        for inv in supplier.get("inv", []):
            items = inv.get("items") or []

            def amount(key):
                if inv.get(key) is not None:
                    return float(inv[key])
                return round(sum(float(i.get(key) or 0) for i in items), 2)

            records.append({
                "supplier_gstin": supplier.get("ctin"), "supplier_name": supplier.get("trdnm"),
                "invoice_no": inv.get("inum"), "invoice_date": parsing.to_date(inv.get("dt")),
                "total": float(inv.get("val") or 0), "taxable_value": amount("txval"),
                "igst": amount("igst"), "cgst": amount("cgst"), "sgst": amount("sgst"), "cess": amount("cess"),
                "itc_available": inv.get("itcavl", "Y") != "N", "reason": inv.get("rsn") or "",
                "period": supplier.get("supprd"),
            })
    return records


def _tax(r):
    return sum(r.get(k) or 0 for k in ("igst", "cgst", "sgst", "cess"))


def _money(v):
    return round(float(v or 0), 2)


def reconcile(invoices, gstr2b):
    portal = {(r["supplier_gstin"], norm_no(r["invoice_no"])): r for r in gstr2b}
    used, rows = {}, []                         # portal key -> file it was matched to
    for inv in invoices:
        row = {"invoice_id": inv.id, "file": inv.file, "supplier_gstin": inv.supplier_gstin,
               "invoice_no": inv.invoice_no, "books_tax": _money(inv.tax()), "portal_tax": None}
        if inv.missing():
            row.update(status="Not checked", books_tax=None, itc_at_risk=0.0,
                       note="Invoice could not be read fully; fix the errors and run again")
            rows.append(row)
            continue
        key, how = (inv.supplier_gstin, norm_no(inv.invoice_no)), ""
        match = portal.get(key)
        if match is None:          # number written differently: same supplier, value and date
            for k, r in portal.items():
                if (k[0] == inv.supplier_gstin and k not in used and abs(r["total"] - inv.total) <= TOLERANCE
                        and r["invoice_date"] == inv.invoice_date):
                    match, key, how = r, k, "number"
                    break
        if match is None:          # GSTIN read or typed wrongly: same number, value and date
            for k, r in portal.items():
                if (k[1] == norm_no(inv.invoice_no) and k not in used and abs(r["total"] - inv.total) <= TOLERANCE
                        and r["invoice_date"] == inv.invoice_date):
                    match, key, how = r, k, "gstin"
                    break
        if match is None:
            row.update(status="Missing in GSTR-2B", itc_at_risk=_money(inv.tax()),
                       note="Supplier has not reported it yet: ITC cannot be claimed until they do")
            rows.append(row)
            continue
        row["portal_tax"] = _money(_tax(match))
        if key in used:
            row.update(status="Duplicate", itc_at_risk=_money(inv.tax()),
                       note=f"GSTR-2B has this invoice once, already matched to {used[key]}")
            rows.append(row)
            continue
        used[key] = inv.file
        tax_diff, total_diff = inv.tax() - _tax(match), (inv.total or 0) - match["total"]
        if not match["itc_available"]:
            row.update(status="ITC not available", itc_at_risk=_money(inv.tax()),
                       note=f"GSTR-2B marks ITC as not available. {match['reason']}".strip())
        elif how == "gstin":
            row.update(status="GSTIN differs", itc_at_risk=0.0,
                       note=f"GSTR-2B has supplier GSTIN {match['supplier_gstin']}: correct it in your books")
        elif abs(tax_diff) > TOLERANCE or abs(total_diff) > TOLERANCE:
            parts = []
            if abs(tax_diff) > TOLERANCE:
                parts.append(f"tax {inv.tax():,.2f} vs {_tax(match):,.2f} in GSTR-2B")
            if abs(total_diff) > TOLERANCE:
                parts.append(f"total {inv.total:,.2f} vs {match['total']:,.2f} in GSTR-2B")
            row.update(status="Value mismatch", itc_at_risk=_money(max(tax_diff, 0)),
                       note="Your " + "; ".join(parts))
        else:
            row.update(status="Matched", itc_at_risk=0.0,
                       note="Invoice number is written differently in GSTR-2B" if how == "number" else "")
        rows.append(row)
    for key, r in portal.items():
        if key not in used:
            rows.append({"invoice_id": None, "file": None, "supplier_gstin": r["supplier_gstin"],
                         "invoice_no": r["invoice_no"], "books_tax": None, "portal_tax": _money(_tax(r)),
                         "status": "Only in GSTR-2B", "itc_at_risk": 0.0,
                         "note": f"{r['supplier_name'] or 'Supplier'} reported it, but it is not in your invoices: "
                                 "you may be missing a bill"})
    return rows
