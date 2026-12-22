"""Machine learning: flag bills that look unusual for that supplier.

An Isolation Forest scores how different each invoice is from the rest, using
features a person would also look at. The reason shown is the feature that is
furthest from normal, so the flag can be explained.
"""
import math
from statistics import median

import numpy as np
from sklearn.ensemble import IsolationForest

from .models import Issue

MIN_INVOICES = 15


def _rate(inv):
    return inv.tax() / inv.taxable_value * 100 if inv.taxable_value else 0.0


def features(invoices):
    """Per invoice: size of the bill, size compared with the supplier's usual bill,
    tax rate, and tax rate compared with the supplier's usual rate."""
    by_supplier = {}
    for inv in invoices:
        by_supplier.setdefault(inv.supplier_gstin, []).append(inv)
    rows, context = [], []
    for inv in invoices:
        peers = [p for p in by_supplier[inv.supplier_gstin] if p is not inv]
        usual = median(p.total for p in peers) if len(peers) >= 2 else None
        usual_rate = median(_rate(p) for p in peers) if len(peers) >= 2 else None
        ratio = inv.total / usual if usual else 1.0
        rate_gap = _rate(inv) - usual_rate if usual_rate is not None else 0.0
        rows.append([math.log10(max(inv.total, 1)), math.log2(max(ratio, 1e-3)), _rate(inv), rate_gap])
        context.append((ratio, usual, rate_gap, usual_rate))
    return np.array(rows), context


def find_anomalies(invoices, contamination=0.08, seed=42):
    usable = [i for i in invoices if i.total and i.taxable_value and i.supplier_gstin]
    if len(usable) < MIN_INVOICES:
        return []
    X, reasons = features(usable)
    model = IsolationForest(n_estimators=200, contamination=contamination, random_state=seed).fit(X)
    flagged = model.predict(X) == -1
    issues = []
    for inv, flag, (ratio, usual, rate_gap, usual_rate) in zip(usable, flagged, reasons):
        # Only show a flag we can explain; the model ranks, the reason makes it actionable.
        if not flag:
            continue
        if usual and (ratio >= 3 or ratio <= 1 / 3):
            why = f"amount is {ratio:.1f}x this supplier's usual bill of {usual:,.0f}"
        elif usual_rate is not None and abs(rate_gap) >= 1:
            why = f"tax rate {_rate(inv):.1f}% differs from this supplier's usual {usual_rate:.1f}%"
        else:
            continue
        issues.append(Issue(inv.id, "unusual", "warning", f"Unusual bill: {why}. Please verify."))
    return issues
