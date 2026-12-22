"""Turn invoice text into fields with rules. Fast, free, and works offline on
text-based PDFs; messy layouts and scans are handled by Azure or a language model."""
import re
from datetime import date, datetime

from . import gstin as G
from .models import Invoice

_NUM = r"(?:Rs\.?|INR|\u20b9)?\s*(-?[\d,]+(?:\.\d{1,2})?)"
_LABELS = {
    "taxable_value": r"(?:taxable\s+(?:value|amount)|sub\s*-?total|assessable\s+value)",
    "cgst": r"cgst", "sgst": r"(?:sgst|utgst)", "igst": r"igst", "cess": r"cess",
    "total": r"(?:grand\s+total|invoice\s+total|total\s+invoice\s+value|total\s+amount|amount\s+payable|total)",
}
_DATE_FORMATS = ("%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%d-%m-%y", "%d/%m/%y",
                 "%d %b %Y", "%d %B %Y", "%d-%b-%Y", "%d-%b-%y", "%Y-%m-%d")


def to_amount(text):
    if text is None:
        return None
    try:
        return float(str(text).replace(",", "").replace("\u20b9", "").strip())
    except ValueError:
        return None


def to_date(text):
    if not text:
        return None
    t = re.sub(r"\s+", " ", str(text).strip().rstrip("."))
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(t, fmt).date()
        except ValueError:
            pass
    return None


def _amount_after(label, text, last=False, skip=None):
    """Amount at the end of a line that has the label, skipping an optional '@ 9%' rate."""
    rx = re.compile(rf"^[^\n]*?\b{label}\b(?:\s*\(?\s*@?\s*[\d.]+\s*%\s*\)?)?[^\d\n-]*{_NUM}\s*$",
                    re.I | re.M)
    found = [m for m in rx.finditer(text) if not (skip and re.search(skip, m.group(0), re.I))]
    if not found:
        return None
    return to_amount((found[-1] if last else found[0]).group(1))


def _labelled_gstin(text, words):
    for line in text.splitlines():
        if re.search(words, line, re.I):
            found = G.FIND.search(line.upper())
            if found:
                return found.group(0)
    return None


def parse_text(text, file=""):
    inv = Invoice(file=file, method="text rules")
    upper = text.upper()
    all_gstins = list(dict.fromkeys(G.FIND.findall(upper)))
    inv.supplier_gstin = _labelled_gstin(text, r"supplier|seller|sold\s+by|from|vendor")
    inv.buyer_gstin = _labelled_gstin(text, r"buyer|bill(?:ed)?\s+to|recipient|customer|ship(?:ped)?\s+to")
    rest = [g for g in all_gstins if g not in (inv.supplier_gstin, inv.buyer_gstin)]
    inv.supplier_gstin = inv.supplier_gstin or (rest.pop(0) if rest else None)
    inv.buyer_gstin = inv.buyer_gstin or (rest.pop(0) if rest else None)

    m = re.search(r"(?:supplier|seller|sold\s+by|vendor)\s*(?:name)?\s*[:\-]\s*(.+)", text, re.I)
    if m:
        inv.supplier_name = m.group(1).strip()
    else:
        first = next((l.strip() for l in text.splitlines() if l.strip()), "")
        inv.supplier_name = first if first and "invoice" not in first.lower() else None

    m = re.search(r"invoice\s*(?:no\.?|number|#)\s*[:\-]?\s*([A-Za-z0-9][A-Za-z0-9/\-]*)", text, re.I)
    inv.invoice_no = m.group(1).strip() if m else None
    m = re.search(r"(?:invoice\s+)?date\s*[:\-]?\s*(\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}|\d{1,2}[ -][A-Za-z]{3,9}[ -]\d{2,4}"
                  r"|\d{4}-\d{2}-\d{2})", text, re.I)
    inv.invoice_date = to_date(m.group(1)) if m else None
    m = re.search(r"place\s+of\s+supply\s*[:\-]?\s*([^\n]+)", text, re.I)
    inv.place_of_supply = G.state_code(m.group(1)) if m else None

    for name, label in _LABELS.items():
        if name == "total":       # the last total line, never "sub total" or "total tax"
            inv.total = _amount_after(label, text, last=True, skip=r"sub\s*-?\s*total|taxable|total\s+tax|tax\s+total")
        else:
            setattr(inv, name, _amount_after(label, text))
    if inv.total is not None and inv.taxable_value is not None and inv.total < inv.taxable_value:
        inv.total = None          # matched a wrong "total" line
    return inv


def pdf_text(path):
    from pypdf import PdfReader
    try:
        return "\n".join(page.extract_text() or "" for page in PdfReader(path).pages)
    except Exception:
        return ""


def financial_year(d: date):
    start = d.year if d.month >= 4 else d.year - 1
    return f"{start}-{str(start + 1)[2:]}"
