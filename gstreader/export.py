"""Excel report: Summary, Invoices, Issues and Reconciliation sheets."""
import io

import pandas as pd

LABELS = {"invoices": "Invoices read", "with_errors": "Invoices with errors", "to_check": "Invoices to check",
          "itc_in_books": "ITC in your invoices (Rs)", "itc_matched": "ITC matched with GSTR-2B (Rs)",
          "itc_at_risk": "ITC at risk (Rs)", "only_in_gstr2b": "In GSTR-2B but not in your invoices"}


def to_excel(report):
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xl:
        pd.DataFrame([(LABELS.get(k, k), v) for k, v in report["summary"].items()],
                     columns=["Measure", "Value"]).to_excel(xl, sheet_name="Summary", index=False)
        pd.DataFrame(report["invoices"]).to_excel(xl, sheet_name="Invoices", index=False)
        pd.DataFrame(report["issues"] or [{"message": "No issues found"}]).to_excel(xl, sheet_name="Issues", index=False)
        if report["reconciliation"]:
            pd.DataFrame(report["reconciliation"]).to_excel(xl, sheet_name="GSTR-2B match", index=False)
        for sheet in xl.sheets.values():
            for col in sheet.columns:
                width = max(len(str(c.value or "")) for c in col)
                sheet.column_dimensions[col[0].column_letter].width = min(max(width + 2, 10), 60)
            sheet.freeze_panes = "A2"
    return buf.getvalue()
