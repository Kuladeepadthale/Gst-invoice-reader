"""Web app and API. Run: uvicorn gstreader.api:app"""
import base64
import re
from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, Response

from . import __version__
from . import gstin as G
from .export import to_excel
from .extract import Extractor
from .pipeline import analyze

app = FastAPI(title="GST Invoice Reader", version=__version__)
SAMPLE = Path(__file__).parent.parent / "data" / "sample"
MAX_FILES, MAX_MB = 200, 10
ALLOWED = (".pdf", ".jpg", ".jpeg", ".png", ".tif", ".tiff")


@lru_cache
def extractor():
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass
    return Extractor.from_env()


async def _files(uploads):
    if not uploads:
        raise HTTPException(400, "Add at least one invoice")
    if len(uploads) > MAX_FILES:
        raise HTTPException(400, f"At most {MAX_FILES} files at a time")
    out = []
    for u in uploads:
        name = Path(u.filename or "invoice").name
        if not name.lower().endswith(ALLOWED):
            raise HTTPException(400, f"{name}: only PDF, JPG, PNG or TIFF files")
        data = await u.read()
        if len(data) > MAX_MB * 1024 * 1024:
            raise HTTPException(400, f"{name} is larger than {MAX_MB} MB")
        out.append((name, data))
    return out


def _company(value):
    value = (value or "").strip().upper()
    if value and G.validate(value):
        raise HTTPException(400, f"Your GSTIN {value}: {G.validate(value)}")
    return value or None


def _with_excel(report):
    report["excel_base64"] = base64.b64encode(to_excel(report)).decode()
    return report


@app.get("/health")
def health():
    e = extractor()
    return {"status": "ok", "azure_document_intelligence": e.azure is not None, "language_model": e.llm is not None}


@app.post("/analyze")
async def analyze_upload(invoices: list[UploadFile] = File(...), gstr2b: UploadFile | None = File(None),
                         company_gstin: str = Form("")):
    files = await _files(invoices)
    portal = await gstr2b.read() if gstr2b and gstr2b.filename else None
    try:
        report = analyze(files, extractor(), portal, _company(company_gstin))
    except ValueError as e:                          # bad GSTR-2B JSON
        raise HTTPException(400, f"Could not read the GSTR-2B file: {e}") from None
    return _with_excel(report)


@app.post("/analyze/sample")
def analyze_sample():
    import json
    truth = json.loads((SAMPLE / "ground_truth.json").read_text())
    files = [(f.name, f.read_bytes()) for f in sorted((SAMPLE / "invoices").glob("*.pdf"))]
    report = analyze(files, extractor(), (SAMPLE / "gstr2b_112026.json").read_bytes(), truth["company_gstin"])
    report["company_gstin"] = truth["company_gstin"]
    return _with_excel(report)


@app.post("/report.xlsx")
async def excel(invoices: list[UploadFile] = File(...), gstr2b: UploadFile | None = File(None),
                company_gstin: str = Form("")):
    files = await _files(invoices)
    portal = await gstr2b.read() if gstr2b and gstr2b.filename else None
    report = analyze(files, extractor(), portal, _company(company_gstin))
    return Response(to_excel(report), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="gst-invoice-report.xlsx"'})


@app.get("/check-gstin/{value}")
def check_gstin(value: str):
    v = re.sub(r"\s", "", value).upper()
    reason = G.validate(v)
    return {"gstin": v, "valid": reason is None, "reason": reason, "state": G.STATES.get(v[:2])}


@app.get("/", response_class=HTMLResponse)
def home():
    return (Path(__file__).parent / "web" / "index.html").read_text(encoding="utf-8")
