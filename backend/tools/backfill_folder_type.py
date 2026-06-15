"""CLI for the one-time v6 folder_type backfill (see services/folder_type_backfill.py).

Usage:
    python backend/tools/backfill_folder_type.py --dry-run --format json
    python backend/tools/backfill_folder_type.py        # apply + commit

Only upgrades folders still at the default "data" type that carry form-fill
resources to "business"; never overwrites explicit folder types. Idempotent.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.database import SessionLocal
from app.services.folder_type_backfill import backfill_folder_types


def main() -> int:
    parser = argparse.ArgumentParser(description="Backfill project folder_type for the v6 IA.")
    parser.add_argument("--dry-run", action="store_true", help="Report changes without writing.")
    parser.add_argument("--format", choices=("text", "json"), default="text")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        report = backfill_folder_types(db, dry_run=args.dry_run)
    finally:
        db.close()

    if args.format == "json":
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        verb = "would update" if args.dry_run else "updated"
        print(f"scanned={report['scanned']} fill_bearing={report['fill_bearing']} {verb}={report['updated']}")
        for change in report["changes"]:
            print(f"  -> [{change['id']}] {change['name']} ({change.get('path')}) data -> business")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
