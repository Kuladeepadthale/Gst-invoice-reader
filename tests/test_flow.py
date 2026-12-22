import base64
import io
import json
from datetime import date
from pathlib import Path

import openpyxl
import pytest
from fastapi.testclient import TestClient

from gstreader import api, extract
from gstreader.export import to_excel
from gstreader.extract import Extractor
from gstreader.models import Invoice
from gstreader.pipeline import analyze
from gstreader.reconcile import load_gstr2b, reconcile

SAMPLE = Path(__file__).parent.parent / "data" / "sample"
TRUTH = json.loads((SAMPLE / "ground_truth.json").read_text())
FILES = [(f.name, f.read_bytes()) for f in sorted((SAMPLE / "invoices").glob("*.pdf"))]
GSTR2B = (SAMPLE / "gstr2b_112026.json").read_bytes()


def test_gstr2b_both_shapes_and_bad_files():
    full = load_gstr2b(GSTR2B)
    top = load_gstr2b({"docdata": json.loads(GSTR2B)["data"]["docdata"]})
    assert full == top and len(full) > 20 and full[0]["invoice_date"].year == 2026
    for bad in (b"[]", b"{}", b"not json"):
        with pytest.raises(ValueError):
            load_gstr2b(bad)


def test_reconcile_statuses():
    g, other = "29ZZXPK4521C1ZG", "27ZZXPL3390M1ZP"
    portal = [dict(supplier_gstin=g, supplier_name="K", invoice_no="A-1", invoice_date=date(2026, 11, 1), total=118.0,
                   taxable_value=100.0, igst=0, cgst=9.0, sgst=9.0, cess=0, itc_available=True, reason=""),
              dict(supplier_gstin=other, supplier_name="L", invoice_no="Z-9", invoice_date=date(2026, 11, 2), total=50.0,
                   taxable_value=50.0, igst=0, cgst=0, sgst=0, cess=0, itc_available=True, reason="")]
    mine = [Invoice("a.pdf", supplier_gstin=g, invoice_no="A/001", invoice_date=date(2026, 11, 1), taxable_value=100,
                    cgst=9, sgst=9, total=118, id=1),
            Invoice("b.pdf", supplier_gstin=g, invoice_no="A/1", invoice_date=date(2026, 11, 1), taxable_value=100,
                    cgst=9, sgst=9, total=118, id=2),
            Invoice("c.pdf", supplier_gstin=g, invoice_no="B/5", invoice_date=date(2026, 11, 3), taxable_value=10,
                    cgst=1, sgst=1, total=12, id=3)]
    status = {r["file"]: r["status"] for r in reconcile(mine, portal)}
    assert status == {"a.pdf": "Matched", "b.pdf": "Duplicate", "c.pdf": "Missing in GSTR-2B", None: "Only in GSTR-2B"}


def test_full_sample_run_and_excel():
    report = analyze(FILES, Extractor(), GSTR2B, TRUTH["company_gstin"], today=date(2026, 12, 21))
    s = report["summary"]
    assert s["invoices"] == 32 and s["with_errors"] == 6 and s["itc_at_risk"] > 0
    wb = openpyxl.load_workbook(io.BytesIO(to_excel(report)))
    assert wb.sheetnames == ["Summary", "Invoices", "Issues", "GSTR-2B match"]


class FakeAzure:
    def read(self, data):
        return ("Supplier GSTIN: 29ZZXPK4521C1ZG\nCGST @ 9%: 90.00\nSGST @ 9%: 90.00",
                {"supplier_name": "Kaveri", "invoice_no": "K/1", "invoice_date": date(2026, 11, 2),
                 "taxable_value": 1000, "total": 1180, "buyer_gstin": "29ZZXPS1234K1ZV"})


class FakeLLM:
    def __init__(self):
        self.calls = 0

    def read(self, text):
        self.calls += 1
        return {"invoice_no": "LLM-1", "invoice_date": "03-11-2026", "total": "1,180", "supplier_gstin": "29zzxpk4521c1zg"}


def test_scans_use_azure_and_text_uses_llm_only_when_needed():
    scan = next(d for n, d in FILES if n == "photo_scan_konkan.pdf")
    assert Extractor().read("s.pdf", scan).method.startswith("no text found")
    inv = Extractor(azure=FakeAzure()).read("s.pdf", scan)
    assert inv.supplier_gstin == "29ZZXPK4521C1ZG" and inv.cgst == 90 and inv.missing() == []
    assert "Azure Document Intelligence" in inv.method
    llm = FakeLLM()
    text_pdf = next(d for n, d in FILES if n == "ksw_0104.pdf")
    assert Extractor(llm=llm).read("k.pdf", text_pdf).invoice_no == "KSW/26-27/0104" and llm.calls == 0
    partial = Invoice("p.pdf", supplier_name="X", taxable_value=1000)
    extract._fill(partial, llm.read(""), "language model")
    assert partial.supplier_gstin == "29ZZXPK4521C1ZG" and partial.total == 1180 and partial.invoice_date == date(2026, 11, 3)


@pytest.fixture
def client(monkeypatch):
    for k in ("DOCINTEL_ENDPOINT", "LLM_BASE_URL", "LLM_MODEL"):
        monkeypatch.delenv(k, raising=False)
    api.extractor.cache_clear()
    return TestClient(api.app)


def test_api(client):
    files = [("invoices", (n, d, "application/pdf")) for n, d in FILES[:4]]
    assert client.post("/analyze", files=files).status_code == 401              # must log in
    assert client.post("/analyze/sample").json()["summary"]["invoices"] == 32    # the demo stays open
    client.post("/api/signup", json={"name": "Asha", "email": "asha@example.com", "password": "correct-horse-1"})
    r = client.post("/analyze", files=files + [("gstr2b", ("2b.json", GSTR2B, "application/json"))],
                    data={"company_gstin": TRUTH["company_gstin"]}).json()
    assert r["summary"]["invoices"] == 4 and r["reconciliation"] and base64.b64decode(r["excel_base64"])[:2] == b"PK"
    assert client.post("/analyze", files=[("invoices", ("x.exe", b"MZ", "application/octet-stream"))]).status_code == 400
    assert client.post("/analyze", files=files, data={"company_gstin": "29ABC"}).status_code == 400
    bad = client.post("/analyze", files=files + [("gstr2b", ("2b.json", b"[1]", "application/json"))])
    assert bad.status_code == 400 and "GSTR-2B" in bad.json()["detail"]
    assert client.post("/report.xlsx", files=files).content[:2] == b"PK"
    assert client.get("/check-gstin/27AAPFU0939F1ZV").json()["state"] == "Maharashtra"
    for page in ("/", "/login", "/signup", "/account", "/pricing", "/terms", "/privacy", "/refund", "/contact"):
        assert client.get(page).status_code == 200, page
