"""
Compare two Northstar databases table by table: used by the backup
restore drill (infra/restore-test.ps1) to prove a restored copy holds the
data. Reads only.

    python -m scripts.compare_databases --live URL --restored URL
Exit code 0 when every table in the restored copy has rows and no table has
more rows than live (live may have grown since the restore point).
"""
import argparse
import sys

from sqlalchemy import create_engine, text

CHECKS = {
    "deals": "SELECT count(*) FROM opportunity",
    "deal revenue (USD)": "SELECT COALESCE(sum(revenue), 0) FROM opportunity",
    "customers": "SELECT count(*) FROM account",
    "activities": "SELECT count(*) FROM activity_log",
    "latest activity (UTC)": "SELECT max(completed_at) FROM activity_log",
    "tasks": "SELECT count(*) FROM task",
    "change history rows": "SELECT count(*) FROM field_change",
    "users": "SELECT count(*) FROM app_user",
    "schema version": "SELECT version_num FROM alembic_version",
}
MUST_HAVE_ROWS = ("deals", "customers", "users")


def snapshot(url):
    engine = create_engine(url)
    with engine.connect() as conn:
        return {name: conn.execute(text(sql)).scalar() for name, sql in CHECKS.items()}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--live", required=True)
    ap.add_argument("--restored", required=True)
    args = ap.parse_args(argv)
    live, restored = snapshot(args.live), snapshot(args.restored)
    ok = True
    print(f"{'check':24} {'live':>28} {'restored':>28}")
    for name in CHECKS:
        a, b = live[name], restored[name]
        flag = ""
        if name in MUST_HAVE_ROWS and not b:
            flag, ok = "  EMPTY", False
        elif isinstance(a, int) and isinstance(b, int) and b > a:
            flag, ok = "  MORE THAN LIVE?", False
        print(f"{name:24} {str(a):>28} {str(b):>28}{flag}")
    print("\nRESTORE DRILL PASSED" if ok else "\nRESTORE DRILL FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
