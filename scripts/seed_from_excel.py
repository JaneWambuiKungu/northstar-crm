"""
One-time migration: load SS_Northstar_Reporting_template_-_Quantity_2.xlsx
into the new normalized schema.

Run: python -m scripts.seed_from_excel /path/to/the/workbook.xlsx

This is intentionally NOT silent about the data-quality issues found during
inspection:
  - AM_NAME_CANONICAL below merges name variants that are the same person
    typed two ways. Anything not in this map is trusted as typed.
  - Rows whose 'Quarter' cell doesn't look like a quarter (Q1-Q4) are
    imported with quarter=None and written to data_quality_report.csv for
    manual review, instead of silently importing garbage like "Solution
    Area" or an AM's name into a quarter field.
"""
import re
import sys
import csv
from datetime import datetime, date

import openpyxl

from app import create_app
from app.models import (
    db, SolutionArea, TargetStream, Specialist, SpecialistSolutionArea,
    AccountManager, Account, Opportunity, DealStage, ActivityType,
)

SPECIALIST_TABS = ["George", "Amwata", "Mary", "Opiyo", "Peter", "Kimiti", "Ted"]

# Confirmed from the workbook's own inspection — same person, typed two ways.
# Anything else is imported as its own AccountManager row.
AM_NAME_CANONICAL = {
    "James Warui": "James Warui",
    "James warui": "James Warui",
    "Godwin Anode": "Godwin Anode",
    "Anode Godwin": "Godwin Anode",
    # Confirmed by Jane 2026-12-04: same person, canonical name is Lorraine Cheruiyot.
    "Lorainne Tich": "Lorraine Cheruiyot",
    "Lorraine Cheruiyot": "Lorraine Cheruiyot",
}

VALID_QUARTERS = {"Q1", "Q2", "Q3", "Q4"}

TARGET_STREAMS = {
    "WP": "Within Plan",
    "WS": "Within Stream",
    "NS": "New Stream",
    "C": "Carryover",
}

# Maps the specialist tab name to their full name + primary Solution Area,
# as read directly off row 8 (B3 banner / row 8 Solution Owner + Area).
SPECIALIST_META = {
    "George": ("George Kinuthia", ["Datacentre"]),
    "Amwata": ("Kevin Amwata", ["AWS"]),
    "Mary": ("Mary Mutiso", ["AI", "FastTrack"]),  # confirmed two areas in the source data
    "Opiyo": ("Mercylus Opiyo", ["Infra"]),
    "Peter": ("Peter Mwangi", ["Azure"]),
    "Kimiti": ("John Kimiti", ["Messaging & Applications"]),
    "Ted": ("Ted Mbugua", ["Security"]),
}


def get_or_create(model, defaults=None, **kwargs):
    instance = model.query.filter_by(**kwargs).first()
    if instance:
        return instance, False
    params = dict(kwargs)
    params.update(defaults or {})
    instance = model(**params)
    db.session.add(instance)
    db.session.flush()
    return instance, True


def canonical_am_name(raw: str) -> str:
    return AM_NAME_CANONICAL.get(raw.strip(), raw.strip())


def col_map(ws):
    m = {}
    for c in range(1, ws.max_column + 1):
        v = ws.cell(row=7, column=c).value
        if v:
            m[v] = c
    return m


def safe_enum(enum_cls, value):
    if value is None:
        return None
    try:
        return enum_cls(str(value).strip())
    except ValueError:
        return None


def safe_date(value):
    """openpyxl hands back datetime.datetime for date-formatted cells;
    the column is a DATE, not a timestamp, so normalize it."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return None


def safe_money(value):
    """Revenue/Profit cells are mostly numeric, but a few specialists typed
    currency text into the cell ('$ 707.00\xa0', with a trailing non-breaking
    space). Strip currency symbols, commas and stray whitespace rather than
    letting the import crash or silently dropping the row."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return value
    cleaned = re.sub(r"[^\d.\-]", "", str(value))
    if not cleaned:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def split_quantity(value):
    """Quantity is typed inconsistently: most rows are a bare number (9,
    200), some specialists add units ('8 servers'). Keep both: the exact
    text as typed, and the leading integer when one is actually present —
    never guess, never truncate silently."""
    if value is None:
        return None, None
    raw = str(value).strip()
    match = re.match(r"^-?\d+", raw)
    numeric = int(match.group()) if match else None
    return raw, numeric


def main(xlsx_path: str):
    app = create_app()
    quality_issues = []

    with app.app_context():
        wb = openpyxl.load_workbook(xlsx_path, data_only=True)

        # --- reference data -------------------------------------------
        for code, name in TARGET_STREAMS.items():
            get_or_create(TargetStream, code=code, defaults={"name": name})

        am_cache = {}

        for tab in SPECIALIST_TABS:
            full_name, areas = SPECIALIST_META[tab]
            specialist, _ = get_or_create(Specialist, full_name=full_name)
            for area_name in areas:
                area, _ = get_or_create(SolutionArea, name=area_name)
                if not SpecialistSolutionArea.query.filter_by(
                    specialist_id=specialist.id, solution_area_id=area.id
                ).first():
                    db.session.add(SpecialistSolutionArea(
                        specialist_id=specialist.id, solution_area_id=area.id
                    ))

            ws = wb[tab]
            cm = col_map(ws)

            for r in range(8, ws.max_row + 1):
                account_name = ws.cell(row=r, column=cm.get("Account", 0)).value if cm.get("Account") else None
                if not account_name:
                    continue  # blank row

                raw_am = ws.cell(row=r, column=cm.get("AM", 0)).value if cm.get("AM") else None
                if not raw_am:
                    quality_issues.append((tab, r, "missing AM", account_name))
                    continue

                canon_am = canonical_am_name(raw_am)
                if canon_am not in am_cache:
                    am, created = get_or_create(AccountManager, canonical_name=canon_am, defaults={"raw_aliases": []})
                    am_cache[canon_am] = am
                am = am_cache[canon_am]
                if raw_am not in (am.raw_aliases or []):
                    am.raw_aliases = (am.raw_aliases or []) + [raw_am]

                area_name = ws.cell(row=r, column=cm.get("Solution Area", 0)).value if cm.get("Solution Area") else areas[0]
                area, _ = get_or_create(SolutionArea, name=area_name or areas[0])

                account, _ = get_or_create(Account, name=str(account_name).strip())

                stream_code = ws.cell(row=r, column=cm.get("Target Stream", 0)).value if cm.get("Target Stream") else None
                stream = TargetStream.query.filter_by(code=stream_code).first() if stream_code else None

                deal_stage = safe_enum(DealStage, ws.cell(row=r, column=cm.get("Deal Stage", 0)).value if cm.get("Deal Stage") else None) or DealStage.PIPELINE
                activity = safe_enum(ActivityType, ws.cell(row=r, column=cm.get("ACTIVITY", 0)).value if cm.get("ACTIVITY") else None)

                raw_quarter = ws.cell(row=r, column=cm.get("Quarter", 0)).value if cm.get("Quarter") else None
                quarter = str(raw_quarter).strip() if raw_quarter else None
                if quarter and quarter not in VALID_QUARTERS:
                    quality_issues.append((tab, r, f"bad Quarter value: {quarter!r} -> dropped", account_name))
                    quarter = None

                def cell(name):
                    c = cm.get(name)
                    return ws.cell(row=r, column=c).value if c else None

                quantity_raw, quantity_numeric = split_quantity(cell("Quantity"))

                for money_field in ("Profit", "Revenue", "ARR"):
                    raw_money = cell(money_field)
                    if isinstance(raw_money, str) and raw_money.strip():
                        quality_issues.append((tab, r, f"{money_field} typed as text: {raw_money!r} -> parsed", account_name))

                opp = Opportunity(
                    specialist_id=specialist.id,
                    account_manager_id=am.id,
                    account_id=account.id,
                    solution_area_id=area.id,
                    target_stream_id=stream.id if stream else None,
                    deal_stage=deal_stage,
                    current_activity=activity,
                    description=cell("Description"),
                    use_cases=cell("Use Cases"),
                    products=cell("Products"),
                    quantity_raw=quantity_raw,
                    quantity_numeric=quantity_numeric,
                    profit=safe_money(cell("Profit")),
                    revenue=safe_money(cell("Revenue") or cell("ARR")),
                    expected_close=safe_date(cell("Expected Close")),
                    quarter=quarter,
                )
                db.session.add(opp)

            db.session.commit()
            print(f"Imported {tab} ({full_name})")

    if quality_issues:
        with open("data_quality_report.csv", "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["tab", "row", "issue", "account"])
            writer.writerows(quality_issues)
        print(f"{len(quality_issues)} rows flagged -> data_quality_report.csv (review before trusting fully)")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: python -m migrations.seed_from_excel /path/to/workbook.xlsx")
        sys.exit(1)
    main(sys.argv[1])
