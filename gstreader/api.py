"""Web app and API. Run: uvicorn gstreader.api:app"""
import base64
import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import __version__, auth, billing
from . import gstin as G
from .export import to_excel
from .extract import Extractor
from .pipeline import analyze

app = FastAPI(title="GST Invoice Reader", version=__version__)
WEB = Path(__file__).parent / "web"
SAMPLE = Path(__file__).parent.parent / "data" / "sample"
MAX_FILES, MAX_MB = 200, 10
ALLOWED = (".pdf", ".jpg", ".jpeg", ".png", ".tif", ".tiff")
app.mount("/static", StaticFiles(directory=WEB / "static"), name="static")


@app.middleware("http")
async def security(request: Request, call_next):
    # Forms and fetches from other websites cannot change anything here (CSRF protection).
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and request.url.path != "/webhooks/razorpay":
        origin = request.headers.get("origin")
        if origin and urlparse(origin).netloc != request.headers.get("host", ""):
            return JSONResponse({"detail": "Request from another website was blocked"}, status_code=403)
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault("X-Frame-Options", "DENY")
    return response


@lru_cache
def extractor():
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass
    return Extractor.from_env()


def _ip(request):
    return request.client.host if request.client else "?"


# ---------------- accounts ----------------
class SignupIn(BaseModel):
    name: str = ""
    email: str
    password: str


class LoginIn(BaseModel):
    email: str
    password: str


class EmailIn(BaseModel):
    email: str


class ResetIn(BaseModel):
    token: str
    password: str


@app.post("/api/signup")
def signup(body: SignupIn, request: Request):
    auth.rate_limit(f"signup:{_ip(request)}", limit=10, window=3600)
    user = auth.create_user(body.name, body.email, body.password)
    resp = JSONResponse({"ok": True, "name": user.name})
    auth.set_cookie(resp, request, auth.start_session(user.id))
    return resp


@app.post("/api/login")
def login(body: LoginIn, request: Request):
    user = auth.authenticate(body.email, body.password, _ip(request))
    resp = JSONResponse({"ok": True, "name": user.name})
    auth.set_cookie(resp, request, auth.start_session(user.id))
    return resp


@app.post("/api/logout")
def logout(request: Request):
    auth.end_session(request.cookies.get(auth.COOKIE))
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(auth.COOKIE, path="/")
    return resp


@app.post("/api/forgot")
def forgot(body: EmailIn, request: Request):
    auth.request_reset(body.email, str(request.base_url).rstrip("/"), _ip(request))
    return {"ok": True, "message": "If an account exists for that email, a reset link has been sent."}


@app.post("/api/reset")
def reset(body: ResetIn, request: Request):
    user = auth.reset_password(body.token, body.password)
    resp = JSONResponse({"ok": True})
    auth.set_cookie(resp, request, auth.start_session(user.id))
    return resp


@app.get("/api/plans")
def plans():
    return {"price_label": billing.settings()["price_label"], "free_invoices": billing.FREE_INVOICES,
            "payments_ready": billing.configured()}


@app.get("/api/me")
def me(request: Request):
    user = auth.current_user(request, required=False)
    return {"logged_in": False} if not user else {"logged_in": True, **billing.account_summary(user)}


# ---------------- billing ----------------
class VerifyIn(BaseModel):
    razorpay_payment_id: str
    razorpay_subscription_id: str
    razorpay_signature: str


@app.post("/api/billing/subscribe")
def subscribe(request: Request):
    return billing.start_subscription(auth.current_user(request))


@app.post("/api/billing/verify")
def verify(body: VerifyIn, request: Request):
    status = billing.confirm_payment(auth.current_user(request), body.razorpay_payment_id,
                                     body.razorpay_subscription_id, body.razorpay_signature)
    return {"ok": True, "status": status}


@app.post("/api/billing/cancel")
def cancel(request: Request):
    return {"ok": True, "access_until": billing.cancel(auth.current_user(request))}


@app.post("/webhooks/razorpay")
async def razorpay_webhook(request: Request):
    raw = await request.body()                         # verify the raw bytes, before any parsing
    result = billing.handle_webhook(raw, request.headers.get("x-razorpay-signature"),
                                    request.headers.get("x-razorpay-event-id"))
    return {"ok": True, "result": result}


# ---------------- invoices ----------------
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


async def _run(request, invoices, gstr2b, company_gstin):
    user = auth.current_user(request)
    files = await _files(invoices)
    company = _company(company_gstin)
    portal = await gstr2b.read() if gstr2b and gstr2b.filename else None
    billing.charge_usage(user, len(files))
    try:
        return analyze(files, extractor(), portal, company)
    except ValueError as e:                            # bad GSTR-2B JSON
        raise HTTPException(400, f"Could not read the GSTR-2B file: {e}") from None


@app.get("/health")
def health():
    e = extractor()
    return {"status": "ok", "azure_document_intelligence": e.azure is not None,
            "language_model": e.llm is not None, "payments": billing.configured()}


@app.post("/analyze")
async def analyze_upload(request: Request, invoices: list[UploadFile] = File(...), gstr2b: UploadFile | None = File(None),
                         company_gstin: str = Form("")):
    report = await _run(request, invoices, gstr2b, company_gstin)
    report["excel_base64"] = base64.b64encode(to_excel(report)).decode()
    return report


@app.post("/report.xlsx")
async def excel(request: Request, invoices: list[UploadFile] = File(...), gstr2b: UploadFile | None = File(None),
                company_gstin: str = Form("")):
    report = await _run(request, invoices, gstr2b, company_gstin)
    return Response(to_excel(report), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="gst-invoice-report.xlsx"'})


@app.post("/analyze/sample")
def analyze_sample():
    import json
    truth = json.loads((SAMPLE / "ground_truth.json").read_text())
    files = [(f.name, f.read_bytes()) for f in sorted((SAMPLE / "invoices").glob("*.pdf"))]
    report = analyze(files, extractor(), (SAMPLE / "gstr2b_112026.json").read_bytes(), truth["company_gstin"])
    report["company_gstin"] = truth["company_gstin"]
    report["excel_base64"] = base64.b64encode(to_excel(report)).decode()
    return report


@app.get("/check-gstin/{value}")
def check_gstin(value: str):
    v = re.sub(r"\s", "", value).upper()
    reason = G.validate(v)
    return {"gstin": v, "valid": reason is None, "reason": reason, "state": G.STATES.get(v[:2])}


# ---------------- pages ----------------
PAGES = {"": "index.html", "login": "login.html", "signup": "signup.html", "forgot": "forgot.html",
         "reset": "reset.html", "account": "account.html", "pricing": "pricing.html", "terms": "terms.html",
         "privacy": "privacy.html", "refund": "refund.html", "contact": "contact.html"}


def _page(name):
    return HTMLResponse((WEB / PAGES[name]).read_text(encoding="utf-8"))


for _slug in PAGES:
    app.add_api_route("/" + _slug, (lambda n: (lambda: _page(n)))(_slug), methods=["GET"],
                      response_class=HTMLResponse, include_in_schema=False)


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return FileResponse(WEB / "static" / "icon-192.png")
