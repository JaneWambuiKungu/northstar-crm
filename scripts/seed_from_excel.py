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


LEGACY_ACTIVITY_OUTLIER = 100  # one deal with more activities than this is almost certainly a typo


def account_key(name):
    """Two spellings are the same account when they differ only in letter
    case, spacing or punctuation: "KENYA AIRWAYS" = "kenya Airways",
    "Kenswitch ltd." = "Kenswitch ltd". Anything fuzzier ("Equity Bank" vs
    "EQUITY LIMITED") is NOT merged here; a person confirms it in
    data/account_aliases.csv."""
    return re.sub(r"[^a-z0-9]+", " ", str(name).casefold()).strip()


def load_account_aliases(path):
    """Optional CSV with columns workbook_name,use_name, confirmed by a person."""
    import os
    aliases = {}
    if path and os.path.exists(path):
        with open(path, newline="", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                if row.get("workbook_name") and row.get("use_name"):
                    aliases[account_key(row["workbook_name"])] = row["use_name"].strip()
    return aliases


def plan_accounts(wb, aliases):
    """Decide each account's single name before importing anything.
    Returns {account_key: display name}. The display name is the spelling
    used most often in the workbook (ties: the first one seen), unless a
    confirmed alias says otherwise."""
    from collections import Counter, defaultdict
    spellings = defaultdict(Counter)
    for tab in SPECIALIST_TABS:
        ws, cm = wb[tab], col_map(wb[tab])
        if "Account" not in cm:
            continue
        for r in range(8, ws.max_row + 1):
            v = ws.cell(row=r, column=cm["Account"]).value
            if v and str(v).strip():
                spellings[account_key(v)][str(v).strip()] += 1
    plan = {}
    for key, counter in spellings.items():
        target = aliases.get(key) or counter.most_common(1)[0][0]
        plan[key] = target
    # a confirmed alias may point at another workbook spelling: follow it
    for key, target in list(plan.items()):
        plan[key] = plan.get(account_key(target), target)
    return plan


def parse_count(value):
    """Number of Activities: a whole number, or None. Returns (count, problem)."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None, None
    if isinstance(value, bool):
        return None, f"not a number: {value!r}"
    if isinstance(value, (int, float)) and float(value).is_integer() and value >= 0:
        return int(value), None
    match = re.fullmatch(r"\s*(\d+)\s*", str(value))
    if match:
        return int(match.group(1)), None
    return None, f"not a whole number: {value!r}"


def main(xlsx_path: str, report_path: str = "data_quality_report.csv",
         aliases_path: str = "data/account_aliases.csv", app=None):
    app = app or create_app()
    quality_issues = []

    with app.app_context():
        existing = Opportunity.query.count()
        if existing:
            print(f"Refusing to import: the database already has {existing} opportunities.")
            print("Importing twice would duplicate every deal. Use a fresh database.")
            sys.exit(2)

        wb = openpyxl.load_workbook(xlsx_path, data_only=True)
        aliases = load_account_aliases(aliases_path)
        account_plan = plan_accounts(wb, aliases)
        account_cache = {}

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
            imported = 0

            for r in range(8, ws.max_row + 1):
                def cell(name):
                    c = cm.get(name)
                    return ws.cell(row=r, column=c).value if c else None

                def flag(issue):
                    quality_issues.append((tab, r, issue, account_name))

                account_name = cell("Account")
                if not account_name:
                    continue  # blank row

                # --- account manager: keep the deal even when AM is blank ---
                raw_am = cell("AM")
                am = None
                if raw_am and str(raw_am).strip():
                    canon_am = canonical_am_name(str(raw_am))
                    if canon_am not in am_cache:
                        am_cache[canon_am], _ = get_or_create(
                            AccountManager, canonical_name=canon_am, defaults={"raw_aliases": []})
                    am = am_cache[canon_am]
                    if raw_am not in (am.raw_aliases or []):
                        am.raw_aliases = (am.raw_aliases or []) + [raw_am]
                else:
                    flag("missing AM -> imported as Unassigned")

                area_name = cell("Solution Area")
                if area_name not in areas:
                    if area_name:
                        flag(f"Solution Area {area_name!r} not one of {areas} -> used {areas[0]}")
                    area_name = areas[0]
                area, _ = get_or_create(SolutionArea, name=area_name)

                display = account_plan[account_key(account_name)]
                if display not in account_cache:
                    account_cache[display], _ = get_or_create(
                        Account, name=display, defaults={"raw_aliases": []})
                account = account_cache[display]
                if str(account_name).strip() not in (account.raw_aliases or []):
                    account.raw_aliases = (account.raw_aliases or []) + [str(account_name).strip()]

                stream_code = cell("Target Stream")
                stream = None
                if stream_code:
                    stream = TargetStream.query.filter_by(code=str(stream_code).strip()).first()
                    if stream is None:
                        flag(f"unknown Target Stream {stream_code!r} -> left blank")

                raw_stage = cell("Deal Stage")
                deal_stage = safe_enum(DealStage, raw_stage)
                if deal_stage is None:
                    if raw_stage:
                        flag(f"unknown Deal Stage {raw_stage!r} -> set to Pipeline")
                    deal_stage = DealStage.PIPELINE

                raw_activity = cell("ACTIVITY")
                activity = safe_enum(ActivityType, raw_activity)
                if activity is None and raw_activity:
                    flag(f"unknown Activity {raw_activity!r} -> left blank")

                raw_quarter = cell("Quarter")
                quarter = str(raw_quarter).strip() if raw_quarter else None
                if quarter and quarter not in VALID_QUARTERS:
                    flag(f"bad Quarter value: {quarter!r} -> dropped")
                    quarter = None

                legacy_count, problem = parse_count(cell("Number of Activities"))
                if problem:
                    flag(f"Number of Activities {problem} -> left blank")
                elif legacy_count is not None and legacy_count > LEGACY_ACTIVITY_OUTLIER:
                    flag(f"Number of Activities is {legacy_count}, far above normal -> imported, please confirm")

                quantity_raw, quantity_numeric = split_quantity(cell("Quantity"))

                for money_field in ("Profit", "Revenue", "ARR"):
                    raw_money = cell(money_field)
                    if isinstance(raw_money, str) and raw_money.strip():
                        flag(f"{money_field} typed as text: {raw_money!r} -> parsed as {safe_money(raw_money)}")

                db.session.add(Opportunity(
                    specialist_id=specialist.id,
                    account_manager_id=am.id if am else None,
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
                    revenue=safe_money(cell("Revenue") if cell("Revenue") is not None else cell("ARR")),
                    expected_close=safe_date(cell("Expected Close")),
                    quarter=quarter,
                    legacy_activity_count=legacy_count,
                    source_sheet=tab,
                    source_row=r,
                ))
                imported += 1

            db.session.commit()
            print(f"Imported {tab} ({full_name}): {imported} deals")

    with open(report_path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["tab", "row", "issue", "account"])
        writer.writerows(quality_issues)
    print(f"{len(quality_issues)} rows flagged -> {report_path} (review before trusting fully)")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="One-time import of the Northstar workbook.")
    parser.add_argument("workbook", help="path to the .xlsx workbook")
    parser.add_argument("--report", default="data_quality_report.csv",
                        help="where to write the list of rows that needed cleaning")
    parser.add_argument("--aliases", default="data/account_aliases.csv",
                        help="optional CSV (workbook_name,use_name) of account merges a person confirmed")
    args = parser.parse_args()
    main(args.workbook, args.report, args.aliases)
