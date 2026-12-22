"""Create FICTIONAL sample invoices and a matching GSTR-2B file, with problems planted
on purpose, so the whole product can be tried without real data.

python scripts/make_samples.py
"""
import json
import random
import sys
from datetime import date, timedelta
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

sys.path.insert(0, str(Path(__file__).parent.parent))
from gstreader.gstin import STATES, make  # noqa: E402

OUT = Path(__file__).parent.parent / "data" / "sample"
COMPANY = {"name": "Sahyadri Traders (sample)", "gstin": make("29", "ZZXPS1234K")}
OTHER_BUYER = make("29", "ZZXPO9876L")
SUPPLIERS = [  # name, state, PAN, usual bill, rate, layout
    ("Kaveri Steel Works", "29", "ZZXPK4521C", 42000, 18, "A"),
    ("Malnad Packaging", "29", "ZZXPM7310F", 9500, 18, "B"),
    ("Udupi Office Supplies", "29", "ZZXPU2207H", 3200, 5, "A"),
    ("Deccan Chemicals", "36", "ZZXPD6614J", 61000, 18, "B"),
    ("Konkan Logistics", "27", "ZZXPL3390M", 15500, 18, "A"),
    ("Coromandel Textiles", "33", "ZZXPC8853N", 26000, 5, "B"),
]


def build(rng):
    invoices, n = [], 0
    for name, state, pan, usual, rate, layout in SUPPLIERS:
        gstin = make(state, pan)
        prefix = "".join(w[0] for w in name.split())[:3].upper()
        for k in range(rng.randint(4, 6)):
            n += 1
            d = date(2026, 11, 1) + timedelta(days=rng.randint(0, 29))
            taxable = round(usual * rng.uniform(0.75, 1.3), 2)
            invoices.append({"supplier": name, "supplier_gstin": gstin, "state": state, "layout": layout,
                             "invoice_no": f"{prefix}/{26}-{27}/{100 + n:04d}", "invoice_date": d,
                             "taxable_value": taxable, "rate": rate, "buyer_gstin": COMPANY["gstin"],
                             "file": f"{prefix.lower()}_{100 + n:04d}.pdf", "expect": [], "in_2b": True})
    return invoices


def taxes(inv):
    t = round(inv["taxable_value"] * inv["rate"] / 100, 2)
    intra = inv["state"] == "29"
    if inv.get("force_igst"):
        intra = False
    inv.update(cgst=round(t / 2, 2) if intra else 0.0, sgst=round(t / 2, 2) if intra else 0.0,
               igst=0.0 if intra else t)
    inv.setdefault("total", round(inv["taxable_value"] + t, 2))


def plant_problems(invoices, rng):
    by = lambda supplier: [i for i in invoices if i["supplier"] == supplier]  # noqa: E731
    i = by("Kaveri Steel Works")[0]; i["supplier_gstin_printed"] = i["supplier_gstin"][:14] + "X"
    i["expect_recon"] = "GSTIN differs"
    i["expect"].append("bad_gstin"); i["note"] = "check digit typo"
    i = by("Malnad Packaging")[1]; i["total_override"] = True; i["expect"].append("total_mismatch")
    i["expect_recon"] = "Value mismatch"
    i = by("Udupi Office Supplies")[0]; i["force_igst"] = True; i["expect"].append("wrong_tax_type")
    i = by("Deccan Chemicals")[0]; i["taxable_value"] = round(i["taxable_value"] * 10, 2)
    i["expect"].append("unusual")
    i = by("Coromandel Textiles")[0]; i["rate"] = 12; i["expect"].append("old_slab")
    i = by("Konkan Logistics")[0]; i["buyer_gstin"] = OTHER_BUYER; i["expect"].append("not_your_gstin")
    i["in_2b"] = False; i["expect_recon"] = "Missing in GSTR-2B"
    i = by("Konkan Logistics")[1]; i["in_2b"] = False; i["expect_recon"] = "Missing in GSTR-2B"
    i = by("Deccan Chemicals")[1]; i["in_2b"] = False; i["expect_recon"] = "Missing in GSTR-2B"
    i = by("Malnad Packaging")[2]; i["portal_tax_change"] = 0.5; i["expect_recon"] = "Value mismatch"
    i = by("Udupi Office Supplies")[1]; i["itcavl"] = "N"; i["expect_recon"] = "ITC not available"
    i = by("Kaveri Steel Works")[1]; i["portal_inum"] = i["invoice_no"].replace("/", "-").replace("-0", "-")
    i["expect_recon"] = "Matched"
    for inv in invoices:
        taxes(inv)
        if inv.pop("total_override", False):
            inv["total"] = round(inv["total"] + 1000, 2)
    # possible duplicate: same supplier, same amount, 2 days later, new number
    src = by("Udupi Office Supplies")[2]
    twin = {**src, "invoice_no": src["invoice_no"][:-4] + "0999", "file": "uos_0999.pdf",
            "invoice_date": src["invoice_date"] + timedelta(days=2), "expect": ["possible_duplicate"]}
    if twin["invoice_date"].month != 11:
        twin["invoice_date"] = src["invoice_date"] - timedelta(days=2)
    invoices.append(twin)
    # exact duplicate: the same bill saved twice under another file name
    dup = {**by("Kaveri Steel Works")[2], "file": "scan_copy_kaveri.pdf", "expect": ["duplicate"], "in_2b": False,
           "expect_recon": "Duplicate"}
    invoices.append(dup)
    # an old bill, past the ITC time limit
    old = {**by("Malnad Packaging")[0], "invoice_no": "MP/24-25/0731", "file": "mp_old_0731.pdf",
           "invoice_date": date(2025, 3, 15), "expect": ["itc_time_limit"], "in_2b": False,
           "expect_recon": "Missing in GSTR-2B"}
    taxes(old); invoices.append(old)
    # a scanned bill with no text layer
    scan = {**by("Konkan Logistics")[2], "file": "photo_scan_konkan.pdf", "scanned": True,
            "expect": ["unreadable"], "in_2b": False,
            "expect_recon": "Not checked"}
    invoices.append(scan)
    # in GSTR-2B but not in the invoices
    extra = {**by("Coromandel Textiles")[1], "invoice_no": "CT/26-27/0888", "only_2b": True}
    return extra


def lines(inv):
    st = STATES[COMPANY["gstin"][:2]]
    gst_s = inv.get("supplier_gstin_printed", inv["supplier_gstin"])
    money = lambda v: f"{v:,.2f}"  # noqa: E731
    d = inv["invoice_date"]
    if inv["layout"] == "A":
        out = [inv["supplier"], "TAX INVOICE", f"Supplier GSTIN: {gst_s}",
               f"Invoice No: {inv['invoice_no']}", f"Invoice Date: {d:%d-%m-%Y}",
               f"Bill To: {COMPANY['name']}", f"Buyer GSTIN: {inv['buyer_gstin']}",
               f"Place of Supply: 29-{st}", "", "Description    HSN    Qty    Rate",
               f"Goods as per order    7214    1    {money(inv['taxable_value'])}", "",
               f"Taxable Value: {money(inv['taxable_value'])}"]
        if inv["cgst"]:
            out += [f"CGST @ {inv['rate'] / 2:g}%: {money(inv['cgst'])}", f"SGST @ {inv['rate'] / 2:g}%: {money(inv['sgst'])}"]
        else:
            out += [f"IGST @ {inv['rate']:g}%: {money(inv['igst'])}"]
        return out + [f"Grand Total: {money(inv['total'])}"]
    out = ["TAX INVOICE", f"Sold by: {inv['supplier']}", f"GSTIN: {gst_s}",
           f"Invoice # {inv['invoice_no']}    Date: {d:%d %b %Y}",
           f"Billed to: {COMPANY['name']}, GSTIN {inv['buyer_gstin']}", f"Place of supply: {st}", "",
           f"Sub Total    Rs. {money(inv['taxable_value'])}"]
    if inv["cgst"]:
        out += [f"CGST ({inv['rate'] / 2:g}%)    Rs. {money(inv['cgst'])}", f"SGST ({inv['rate'] / 2:g}%)    Rs. {money(inv['sgst'])}"]
    else:
        out += [f"IGST ({inv['rate']:g}%)    Rs. {money(inv['igst'])}"]
    return out + [f"Total Amount Payable    Rs. {money(inv['total'])}"]


def write_pdf(inv, path):
    c = canvas.Canvas(str(path), pagesize=A4)
    text = lines(inv)
    if inv.get("scanned"):
        from PIL import Image, ImageDraw
        img = Image.new("L", (1240, 900), 250)
        draw = ImageDraw.Draw(img)
        for k, line in enumerate(text):
            draw.text((60, 50 + k * 50), line, fill=20)
        c.drawImage(ImageReader(img.rotate(0.6, fillcolor=250)), 40, 300, width=515, height=374)
    else:
        y = 800
        for k, line in enumerate(text):
            c.setFont("Helvetica-Bold" if k == 0 else "Helvetica", 14 if k == 0 else 10)
            c.drawString(50, y, line)
            y -= 20
    c.save()


def gstr2b(invoices, extra):
    suppliers = {}
    for inv in [i for i in invoices if i.get("in_2b")] + [extra]:
        if extra is inv:
            taxes(inv)
        factor = 1 + inv.get("portal_tax_change", 0)
        rec = {"inum": inv.get("portal_inum", inv["invoice_no"]), "typ": "R", "dt": f"{inv['invoice_date']:%d-%m-%Y}",
               "val": round(inv["taxable_value"] + (inv["cgst"] + inv["sgst"] + inv["igst"]) * factor, 2),
               "pos": "29", "rev": "N", "itcavl": inv.get("itcavl", "Y"),
               "rsn": "Supplier cancelled registration (sample)" if inv.get("itcavl") == "N" else "",
               "items": [{"num": 1, "rt": inv["rate"], "txval": inv["taxable_value"],
                          "igst": round(inv["igst"] * factor, 2), "cgst": round(inv["cgst"] * factor, 2),
                          "sgst": round(inv["sgst"] * factor, 2), "cess": 0}]}
        s = suppliers.setdefault(inv["supplier_gstin"], {"ctin": inv["supplier_gstin"], "trdnm": inv["supplier"].upper(),
                                                         "supprd": "112026", "inv": []})
        s["inv"].append(rec)
    return {"chksum": "sample", "data": {"gstin": COMPANY["gstin"], "rtnprd": "112026", "version": "sample",
                                         "docdata": {"b2b": list(suppliers.values())}}}


def main(seed=7):
    rng = random.Random(seed)
    invoices = build(rng)
    extra = plant_problems(invoices, rng)
    folder = OUT / "invoices"
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("*.pdf"):
        old.unlink()
    truth = []
    for inv in invoices:
        write_pdf(inv, folder / inv["file"])
        truth.append({"file": inv["file"], "supplier_gstin": inv.get("supplier_gstin_printed", inv["supplier_gstin"]),
                      "buyer_gstin": inv["buyer_gstin"], "invoice_no": inv["invoice_no"],
                      "invoice_date": inv["invoice_date"].isoformat(), "taxable_value": inv["taxable_value"],
                      "cgst": inv["cgst"], "sgst": inv["sgst"], "igst": inv["igst"], "total": inv["total"],
                      "scanned": bool(inv.get("scanned")), "expected_issues": inv["expect"],
                      "expected_match": inv.get("expect_recon")})
    (OUT / "gstr2b_112026.json").write_text(json.dumps(gstr2b(invoices, extra), indent=1, default=str))
    (OUT / "ground_truth.json").write_text(json.dumps({"company_gstin": COMPANY["gstin"], "invoices": truth}, indent=1))
    print(f"{len(invoices)} invoices, company GSTIN {COMPANY['gstin']}, written to {OUT}")


if __name__ == "__main__":
    main()
