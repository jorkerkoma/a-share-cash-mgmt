import argparse
import json
from pathlib import Path

from app.config import DB_PATH
from app.overseas_sync import sync_overseas_prospects


def main():
    ap = argparse.ArgumentParser(description="Sync HK, US, and SG Mainland China non-financial company financials into prospect_scores.")
    ap.add_argument("--dry-run", action="store_true", help="Fetch and audit only without writing to SQLite")
    ap.add_argument("--proxy", default=None, help="Explicit HTTP proxy URL (empty string for direct, omit for auto-detect)")
    ap.add_argument("--sg-cache", default="", help="Optional cached SGX yfinance metadata JSON path")
    ap.add_argument("--report", default="", help="Optional output path for JSON quality audit report")
    ap.add_argument("--db", default=str(DB_PATH), help="SQLite DB path")
    args = ap.parse_args()

    audit = sync_overseas_prospects(
        db_path=Path(args.db),
        proxy_url=args.proxy,
        dry_run=args.dry_run,
        sg_cache_path=Path(args.sg_cache) if args.sg_cache else None,
        report_path=Path(args.report) if args.report else None,
    )
    print("\n================ OVERSEAS SYNC AUDIT SUMMARY ================")
    print(json.dumps({
        "elapsed_sec": audit["elapsed_sec"],
        "fx_rates": audit["fx_rates"],
        "total_overseas": audit["total_overseas"],
        "primary_overseas": audit["primary_overseas"],
        "secondary_overseas": audit["secondary_overseas"],
        "dual_links_breakdown": audit["dual_links"]["breakdown"],
        "by_market_counts": {k: {kk: vv for kk, vv in v.items() if kk != "top15"} for k, v in audit["by_market"].items()},
        "anomalies_count": len(audit["anomalies"]),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
