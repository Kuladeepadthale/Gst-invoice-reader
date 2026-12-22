from dataclasses import asdict, dataclass, field
from datetime import date

REQUIRED = ("supplier_gstin", "invoice_no", "invoice_date", "taxable_value", "total")
AMOUNTS = ("taxable_value", "cgst", "sgst", "igst", "cess", "total")


@dataclass
class Invoice:
    file: str
    supplier_name: str | None = None
    supplier_gstin: str | None = None
    buyer_gstin: str | None = None
    invoice_no: str | None = None
    invoice_date: date | None = None
    place_of_supply: str | None = None        # state code, e.g. "29"
    taxable_value: float | None = None
    cgst: float | None = None
    sgst: float | None = None
    igst: float | None = None
    cess: float | None = None
    total: float | None = None
    method: str = ""                           # how the fields were read
    id: int = 0

    def tax(self):
        return sum(getattr(self, k) or 0 for k in ("cgst", "sgst", "igst", "cess"))

    def missing(self):
        return [k for k in REQUIRED if getattr(self, k) in (None, "")]

    def as_dict(self):
        d = asdict(self)
        d["invoice_date"] = self.invoice_date.isoformat() if self.invoice_date else None
        d["total_tax"] = round(self.tax(), 2)
        return d


@dataclass
class Issue:
    invoice_id: int
    code: str
    severity: str          # "error" or "warning"
    message: str
    field: str | None = None

    def as_dict(self):
        return asdict(self)
