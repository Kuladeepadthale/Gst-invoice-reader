"""Score the reader on the sample set: field accuracy, planted problems found, GSTR-2B status.

The samples are synthetic and written by the same author as the rules, so this is a
regression check, not proof of real-world accuracy. Add real, anonymised invoices with
hand-checked answers to ground_truth.json for a real score.
"""
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
from gstreader.extract import Extractor  # noqa: E402
from gstreader.pipeline import analyze  # noqa: E402

FIELDS = ("supplier_gstin", "buyer_gstin", "invoice_no", "invoice_date", "taxable_value", "cgst", "sgst", "igst", "total")


def same(field, got, want):
    if field in ("taxable_value", "cgst", "sgst", "igst", "total"):
        return abs((got or 0) - (want or 0)) <= 0.01
    return got == want


def main():
    sample = ROOT / "data" / "sample"
    truth = json.loads((sample / "ground_truth.json").read_text())
    files = [(t["file"], (sample / "invoices" / t["file"]).read_bytes()) for t in truth["invoices"]]
    report = analyze(files, Extractor.from_env(), (sample / "gstr2b_112026.json").read_bytes(),
                     truth["company_gstin"], today=date(2026, 12, 21))
    by_file = {r["file"]: r for r in report["invoices"]}
    codes = {}
    for i in report["issues"]:
        codes.setdefault(i["invoice_id"], set()).add(i["code"])
    recon = {r["file"]: r["status"] for r in report["reconciliation"] if r["file"]}

    right = total = found = planted = recon_ok = recon_n = 0
    extra = []
    for t in truth["invoices"]:
        got = by_file[t["file"]]
        if not t["scanned"]:
            for f in FIELDS:
                total += 1
                right += same(f, got[f], t[f])
        have = codes.get(got["id"], set())
        for code in t["expected_issues"]:
            planted += 1
            found += code in have
            if code not in have:
                print(f"MISSED {code} in {t['file']}")
        unexpected = have - set(t["expected_issues"]) - {"unusual"}
        if unexpected:
            extra.append((t["file"], sorted(unexpected)))
        want = t["expected_match"] or "Matched"
        recon_n += 1
        recon_ok += recon[t["file"]] == want
        if recon[t["file"]] != want:
            print(f"MATCH {t['file']}: got {recon[t['file']]}, expected {want}")
    print(f"Fields read correctly (text PDFs): {right}/{total}")
    print(f"Planted problems found: {found}/{planted}")
    print(f"GSTR-2B status correct: {recon_ok}/{recon_n}")
    print(f"Unexpected flags: {extra or 'none'}")


if __name__ == "__main__":
    main()
