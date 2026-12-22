# GST Invoice Reader

**Read purchase invoices, catch GST mistakes before they cost input tax credit, and match
them with GSTR-2B.** Built for small and mid-size businesses and the CA firms that serve them.

[![CI](https://github.com/Kuladeepadthale/gst-invoice-reader/actions/workflows/ci.yml/badge.svg)](https://github.com/Kuladeepadthale/gst-invoice-reader/actions/workflows/ci.yml)

![Results page](docs/screenshot.png)

## The problem

Every month, accounts staff type purchase bills into their accounting software by hand and then
compare them with GSTR-2B, the input tax credit (ITC) statement on the GST portal. Typing
mistakes, wrong GSTINs, wrong tax type, duplicates and bills the supplier never reported all
mean ITC is lost or claimed wrongly, and the checking takes days.

## What it does

| Step | What happens |
| --- | --- |
| Read | Text PDFs are read with rules (free, offline). Scans and photos use Azure AI Document Intelligence. A language model fills anything still missing. |
| Check | GSTIN format and check digit, state code, your GSTIN on the bill, CGST + SGST vs IGST for the place of supply, CGST = SGST, totals add up, standard GST rates (and 12% / 28% after 22 Sep 2025), future dates, ITC time limit, invoice number format |
| Duplicates | The same bill twice, even if the number is written differently (`INV/0042` = `inv-42`), and look-alike bills with the same amount a few days apart |
| Unusual bills (ML) | An Isolation Forest scores each bill against that supplier's usual amount and tax rate; only flags with a clear reason are shown |
| GSTR-2B match | Matched, value mismatch, missing in GSTR-2B (ITC at risk), ITC not available, duplicate, GSTIN differs, or only in GSTR-2B (bill missing from your books) |
| Report | Summary numbers, problems to fix, and an Excel file with every sheet |

## Easiest way to run it

- **Windows:** download the project (green **Code** button, then **Download ZIP**, and unzip it, or use `git clone`),
  then double-click **`start.bat`**. The first run installs everything (a few minutes); after that it opens
  straight in your browser. For a desktop shortcut: right-click `start.bat`, **Send to**, **Desktop (create shortcut)**.
- **Mac or Linux:** run `./start.sh`.
- **No install at all:** open **https://kuladeepadthale.github.io/Gst-invoice-reader/** and click **Install app**
  for an icon on your computer or phone. This browser-only version reads text PDFs, runs the same GST checks and
  GSTR-2B matching, works offline after the first visit, and never uploads your invoices. Its code is in [`docs/`](docs/).

## Quick start (no Azure account needed)

```bash
git clone https://github.com/Kuladeepadthale/gst-invoice-reader.git
cd gst-invoice-reader
python -m venv .venv
.venv\Scripts\activate             # Windows. Mac/Linux: source .venv/bin/activate
pip install -r requirements.txt
python -m pytest -q
python -m gstreader serve          # open http://localhost:8000 and press "Try with sample data"
```

Command line:

```bash
python -m gstreader analyze data/sample/invoices --gstr2b data/sample/gstr2b_112026.json \
    --company 29ZZXPS1234K1ZV --excel report.xlsx
```

The sample data is **fictional**: 32 invoices from 6 made-up suppliers in two layouts, one
scanned file, problems planted on purpose, and a matching GSTR-2B file. Rebuild it with
`python scripts/make_samples.py`.

## Accounts and monthly payments

The server version has sign-up, log-in, password reset, a free plan (25 invoices a month) and a paid
monthly plan through **Razorpay Subscriptions**. The free demo (sample data) works without an account.

| Piece | How it works |
| --- | --- |
| Passwords | Hashed with Argon2; never stored or logged in plain text |
| Sessions | Random token in an HttpOnly, SameSite=Lax cookie (Secure on HTTPS); only its SHA-256 is stored |
| Abuse limits | Log-in, sign-up and reset attempts are rate limited; posts from other websites are blocked |
| Payment check | `HMAC-SHA256(payment_id + "|" + stored subscription_id, key_secret)` before access is given |
| Webhooks | Raw-body signature check with the webhook secret, duplicate events ignored (`x-razorpay-event-id`), late older events ignored |
| Access | Active, authenticated or retrying (pending) plans have access; cancelled plans keep access to the end of the paid month; halted plans fall back to free |

**Set up Razorpay (Test mode first)**

1. Create a Razorpay account and switch the Dashboard to **Test mode**.
2. **Account & Settings, API keys:** generate a key; put it in `RAZORPAY_KEY_ID` and `RAZORPAY_KEY_SECRET`.
3. **Subscriptions, Plans:** create a monthly plan; put its `plan_...` id in `RAZORPAY_PLAN_ID` and its price in `PLAN_PRICE_LABEL`.
4. **Webhooks:** add `https://YOUR-SITE/webhooks/razorpay` with a secret (`RAZORPAY_WEBHOOK_SECRET`) and the
   `subscription.*` events (authenticated, activated, charged, pending, halted, cancelled, completed).
   Webhooks need a public HTTPS address, so they work once the app is deployed (or through a tunnel while testing).
5. Restart the app, sign up, and click **Upgrade** on the Account page. Pay with a Razorpay test card.

Before going live, Razorpay asks for KYC and for pages on your website: About or Contact, Pricing, Terms,
Privacy and Cancellation/Refunds. Templates are included at `/terms`, `/privacy`, `/refund`, `/contact` and
`/pricing`; replace everything in capitals and have them reviewed.

## Connect Azure

Copy `.env.example` to `.env`.

- **Scans and photos:** create an Azure AI Document Intelligence resource and set `DOCINTEL_ENDPOINT`
  (and `DOCINTEL_KEY`, or leave it empty and run `az login`). The prebuilt invoice model is used.
- **Messy layouts:** set `LLM_BASE_URL`, `LLM_MODEL` and `LLM_API_KEY` for Azure OpenAI, OpenAI, or a local
  model through Ollama. It is only called when rules and OCR leave required fields empty.

## How it works

```
invoice file ─► text PDF? ─ yes ─► rules read the fields
                    │                       │ fields missing?
                    no ─► Azure Document Intelligence (OCR + invoice model) ─► rules on OCR text
                                            │ still missing?
                                            ▼
                                 language model fills the gaps (JSON only)
                                            ▼
           GST checks ─► duplicates ─► unusual bills (Isolation Forest) ─► GSTR-2B match ─► report + Excel
```

Each source only fills fields that are still empty, and the report shows how every invoice was read.

## API

| Method | Path | Body |
| --- | --- | --- |
| POST | `/analyze` | form-data: `invoices` (files), `gstr2b` (optional JSON file), `company_gstin` |
| POST | `/report.xlsx` | same, returns the Excel file |
| POST | `/analyze/sample` | runs on the sample data |
| GET | `/check-gstin/{gstin}` | format, check digit and state |
| GET | `/health` | which readers are connected |

Interactive docs at `/docs`.

## Evaluation

`python eval/evaluate.py` scores the reader against `data/sample/ground_truth.json`:

| Measure | Result on the sample set |
| --- | --- |
| Fields read correctly (text PDFs) | 279 / 279 |
| Planted problems found | 10 / 10 |
| GSTR-2B status correct | 32 / 32 |

The samples were made by the same author as the rules, so this is a regression check, not
real-world accuracy. Add real, anonymised invoices with hand-checked answers for a real score.

## Deploy on Azure

```bash
az containerapp up --name gst-invoice-reader --resource-group rg-gst-invoice-reader --source . \
    --ingress external --target-port 8000
```

Add login (for example Container Apps built-in authentication) before uploading real invoices.

## Limitations

- Checks are an aid, not tax advice. Review flagged invoices before filing.
- The text rules are tuned to common layouts; unusual layouts need Azure or a language model.
- Credit and debit notes, reverse charge, imports and amended invoices (B2BA) are not yet handled.
- Invoices are processed in memory and not stored, but uploading them to Azure services sends
  them to your Azure account: check your company's data policy.

## Roadmap

- Credit and debit notes, reverse charge and amendments in GSTR-2B
- Tally and Zoho Books import files
- Supplier follow-up emails for bills missing in GSTR-2B
- Multi-client view for CA firms
- Month-on-month history so the unusual-bill model learns each supplier over time

## Tech stack

Python, FastAPI, scikit-learn (Isolation Forest), pandas, pypdf, Azure AI Document Intelligence,
Azure OpenAI (or any OpenAI-compatible model), Docker, GitHub Actions, Azure Container Apps.

## Author

**Kuladeep Adthale** · [GitHub](https://github.com/Kuladeepadthale)

Built from experience working on GST and income tax software for chartered accountants in India.

## License

MIT. See [LICENSE](LICENSE).
