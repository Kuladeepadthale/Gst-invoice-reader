from datetime import date

import pytest

from gstreader import gstin as G
from gstreader.anomaly import find_anomalies
from gstreader.checks import check_invoice, itc_deadline
from gstreader.duplicates import find_duplicates, norm_no
from gstreader.models import Invoice
from gstreader.parsing import parse_text, to_date

TODAY = date(2026, 12, 21)
ME, SUP_KA, SUP_MH = G.make("29", "ZZXPS1234K"), G.make("29", "ZZXPK4521C"), G.make("27", "ZZXPL3390M")


def inv(**kw):
    base = dict(file="a.pdf", supplier_gstin=SUP_KA, buyer_gstin=ME, invoice_no="A/1", invoice_date=date(2026, 11, 5),
                place_of_supply="29", taxable_value=1000.0, cgst=90.0, sgst=90.0, igst=0.0, total=1180.0, id=1)
    base.update(kw)
    return Invoice(**base)


def codes(i, **kw):
    return {x.code for x in check_invoice(i, ME, TODAY, **kw)}


def test_gstin_rules():
    assert G.validate("27AAPFU0939F1ZV") is None and G.validate("29AAGCB7383J1Z4") is None
    assert "check digit" in G.validate("27AAPFU0939F1ZA")
    assert "state code" in G.validate("25AAPFU0939F1Z" + G.check_char("25AAPFU0939F1Z"))
    assert "format" in G.validate("27AAPFU0939F1V")
    assert G.state_code("29-Karnataka") == G.state_code("Karnataka") == "29"


def test_parse_both_wordings():
    a = parse_text(f"Acme Ltd\nSupplier GSTIN: {SUP_KA}\nInvoice No: A/12\nInvoice Date: 05-11-2026\nBuyer GSTIN: {ME}\n"
                   "Place of Supply: 29-Karnataka\nTaxable Value: 1,000.00\nCGST @ 9%: 90.00\nSGST @ 9%: 90.00\nGrand Total: 1,180.00")
    assert (a.supplier_name, a.supplier_gstin, a.buyer_gstin, a.invoice_no) == ("Acme Ltd", SUP_KA, ME, "A/12")
    assert (a.taxable_value, a.cgst, a.sgst, a.total, a.invoice_date) == (1000, 90, 90, 1180, date(2026, 11, 5))
    b = parse_text(f"TAX INVOICE\nSold by: Beta Co\nGSTIN: {SUP_MH}\nInvoice # B-7    Date: 12 Nov 2026\n"
                   f"Billed to: Me, GSTIN {ME}\nSub Total    Rs. 2,000.00\nIGST (18%)    Rs. 360.00\nTotal Amount Payable    Rs. 2,360.00")
    assert (b.supplier_name, b.supplier_gstin, b.buyer_gstin, b.invoice_no) == ("Beta Co", SUP_MH, ME, "B-7")
    assert (b.taxable_value, b.igst, b.total) == (2000, 360, 2360)          # not the "Sub Total" line
    assert to_date("2026-11-05") == to_date("05/11/2026") == date(2026, 11, 5)


def test_clean_invoice_has_no_issues():
    assert codes(inv()) == set()


@pytest.mark.parametrize("change,code", [
    (dict(supplier_gstin=SUP_KA[:14] + "Q"), "bad_gstin"),
    (dict(buyer_gstin=SUP_KA), "same_gstin"),
    (dict(buyer_gstin=G.make("29", "ZZXPO9876L")), "not_your_gstin"),
    (dict(cgst=0.0, sgst=0.0, igst=180.0), "wrong_tax_type"),
    (dict(supplier_gstin=SUP_MH), "wrong_tax_type"),
    (dict(sgst=80.0, total=1170.0), "cgst_sgst_differ"),
    (dict(total=1280.0), "total_mismatch"),
    (dict(cgst=60.0, sgst=60.0, total=1120.0), "old_slab"),
    (dict(cgst=33.0, sgst=33.0, total=1066.0), "odd_rate"),
    (dict(invoice_date=date(2027, 1, 5)), "future_date"),
    (dict(invoice_date=date(2025, 3, 15)), "itc_time_limit"),
    (dict(invoice_no="ABCDEFGHIJKLMNOPQ"), "invoice_no_format"),
    (dict(total=None), "missing_field"),
])
def test_each_rule(change, code):
    assert code in codes(inv(**change))


def test_itc_deadline():
    assert itc_deadline(date(2025, 3, 15)) == date(2025, 11, 30)
    assert itc_deadline(date(2026, 4, 1)) == date(2027, 11, 30)


def test_duplicates():
    assert norm_no("INV/0042") == norm_no("inv-42") == norm_no("INV 042")
    a, b = inv(id=1, invoice_no="INV/0042"), inv(id=2, file="b.pdf", invoice_no="inv-42")
    c = inv(id=3, file="c.pdf", invoice_no="INV-43", invoice_date=date(2026, 11, 7))
    found = {(i.invoice_id, i.code) for i in find_duplicates([a, b, c])}
    assert (2, "duplicate") in found and (3, "possible_duplicate") in found


def test_anomaly_flags_a_spike_with_a_reason():
    def bill(k, value):
        return inv(id=k, file=f"{k}.pdf", invoice_no=f"N{k}", taxable_value=value, cgst=value * 0.09,
                   sgst=value * 0.09, total=value * 1.18)
    bills = [bill(k, 1000.0 + 10 * k) for k in range(1, 20)]
    bills.append(bill(99, 20000.0))
    flags = find_anomalies(bills)
    assert [f.invoice_id for f in flags] == [99] and "usual bill" in flags[0].message
    assert find_anomalies(bills[:5]) == []          # too few bills to judge
