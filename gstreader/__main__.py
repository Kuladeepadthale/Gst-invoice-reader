"""python -m gstreader analyze FOLDER [--gstr2b FILE] [--company GSTIN] [--excel OUT.xlsx]
python -m gstreader serve"""
import argparse
import json
import sys
from pathlib import Path

SUFFIXES = {".pdf", ".jpg", ".jpeg", ".png", ".tif", ".tiff"}


def main(argv=None):
    p = argparse.ArgumentParser(prog="gstreader")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("analyze", help="read and check a folder of invoices")
    a.add_argument("folder")
    a.add_argument("--gstr2b", help="GSTR-2B JSON downloaded from the GST portal")
    a.add_argument("--company", help="your GSTIN, to check invoices are addressed to you")
    a.add_argument("--excel", help="write an Excel report here")
    a.add_argument("--json", action="store_true", help="print the full report as JSON")
    s = sub.add_parser("serve")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--no-browser", action="store_true", help="do not open the browser")
    args = p.parse_args(argv)

    if args.cmd == "serve":
        import threading
        import webbrowser

        import uvicorn
        url = f"http://localhost:{args.port}"
        print(f"GST Invoice Reader is running at {url}  (press Ctrl+C to stop)")
        if not args.no_browser:
            threading.Timer(2.0, webbrowser.open, [url]).start()
        uvicorn.run("gstreader.api:app", port=args.port)
        return 0

    from dotenv import load_dotenv
    load_dotenv()
    from .export import to_excel
    from .extract import Extractor
    from .pipeline import analyze
    files = [(f.name, f.read_bytes()) for f in sorted(Path(args.folder).iterdir()) if f.suffix.lower() in SUFFIXES]
    if not files:
        print("No invoice files found", file=sys.stderr)
        return 1
    gstr2b = Path(args.gstr2b).read_bytes() if args.gstr2b else None
    report = analyze(files, Extractor.from_env(), gstr2b, args.company)
    if args.json:
        print(json.dumps(report, indent=2, default=str))
    else:
        for k, v in report["summary"].items():
            print(f"{k.replace('_', ' '):>22}: {v:,}" if isinstance(v, (int, float)) else f"{k}: {v}")
        by_id = {r["id"]: r["file"] for r in report["invoices"]}
        for i in report["issues"]:
            print(f"[{i['severity']:7}] {by_id.get(i['invoice_id'])}: {i['message']}")
    if args.excel:
        Path(args.excel).write_bytes(to_excel(report))
        print(f"Excel report: {args.excel}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
