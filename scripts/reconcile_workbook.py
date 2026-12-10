"""
Reconcile the database against the workbook it was imported from.

Run after the import:
    python -m scripts.reconcile_workbook data\\workbook.xlsx --out data\\reconciliation_report.md

Three independent views of the same numbers are compared, per specialist:
  1. Summary tab  - what the workbook's own dashboard claims
  2. Raw tabs     - recounted here directly from every row of each specialist tab
  3. Database     - what Northstar now holds (opportunity.source_sheet)

If raw tabs and database agree, the import lost nothing. Where the Summary
tab disagrees with both, the Summary formulas were wrong, and the report
says which rows explain the gap. It also lists likely duplicate account and
account-manager names for a person to confirm (never merged automatically).
"""
import argparse
import re
import warnings
from collections import defaultdict
from decimal import Decimal
from difflib import SequenceMatcher

import openpyxl
from sqlalchemy import case, func

from app import create_app
from app.models import db, Opportunity, Account, AccountManager
from scripts.seed_from_excel import (
    SPECIALIST_TABS, SPECIALIST_META, col_map, safe_money, parse_count,
)

warnings.filterwarnings("ignore", category=UserWarning, module="openpyxl")

TOLERANCE = Decimal("0.01")


def money(v):
    return Decimal(str(v)).quantize(Decimal("0.01")) if v is not None else Decimal("0.00")


def read_summary(wb):
    """Owner rows of the Summary tab: name -> (opportunities, activities, revenue)."""
    ws = wb["Summary"]
    out, header_row = {}, None
    for r in range(1, ws.max_row + 1):
        if ws.cell(r, 1).value == "Solution Owner" or "Solution Owner" in [
            ws.cell(r, c).value for c in range(1, ws.max_column + 1)
        ]:
            header_row = r
            break
    if header_row is None:
        return out
    hdr = {ws.cell(header_row, c).value: c for c in range(1, ws.max_column + 1) if ws.cell(header_row, c).value}
    for r in range(header_row + 1, ws.max_row + 1):
        name = ws.cell(r, hdr["Solution Owner"]).value
        if not name or name == "Total":
            continue
        out[name] = (
            ws.cell(r, hdr["Opportunities"]).value or 0,
            ws.cell(r, hdr["Activities"]).value or 0,
            money(ws.cell(r, hdr["Revenue"]).value),
        )
    return out


def table_last_row(ws):
    """The Summary formulas read Excel *tables* (SS_Tracker, SS_Tracker2...),
    not whole sheets. A row typed below a table's end is invisible to them."""
    last = 0
    for ref in dict(ws.tables.items()).values():
        last = max(last, int(re.search(r"(\d+)$", ref).group(1)))
    return last or ws.max_row


def workbook_activity_count(count, activity):
    """The Summary tab's own rule (its formula in column D): add up
    'Number of Activities', and count a row with an ACTIVITY but no number
    as 1. Applied identically to the raw tabs and the database."""
    if count is not None:
        return count
    return 1 if activity else 0


def read_raw_tabs(wb, wb_formulas):
    out, rows = {}, defaultdict(list)
    for tab in SPECIALIST_TABS:
        ws, cm = wb[tab], col_map(wb[tab])
        last = table_last_row(wb_formulas[tab])
        deals, acts, rev = 0, 0, Decimal("0")
        for r in range(8, ws.max_row + 1):
            get = lambda name: ws.cell(r, cm[name]).value if name in cm else None
            if not get("Account"):
                continue
            count, _ = parse_count(get("Number of Activities"))
            raw_rev = get("Revenue") if get("Revenue") is not None else get("ARR")
            row = {
                "row": r, "account": str(get("Account")).strip(),
                "outside_table": r > last,
                "activities": workbook_activity_count(count, get("ACTIVITY")),
                "revenue": money(safe_money(raw_rev)),
                "revenue_is_text": isinstance(raw_rev, str) and bool(raw_rev.strip()),
                "revenue_cell": raw_rev,
            }
            rows[tab].append(row)
            deals += 1
            acts += row["activities"]
            rev += row["revenue"]
        out[tab] = (deals, acts, rev)
    return out, rows


def read_database():
    activities = case(
        (Opportunity.legacy_activity_count.isnot(None), Opportunity.legacy_activity_count),
        (Opportunity.current_activity.isnot(None), 1),
        else_=0,
    )
    q = (db.session.query(
            Opportunity.source_sheet,
            func.count(Opportunity.id),
            func.coalesce(func.sum(activities), 0),
            func.coalesce(func.sum(Opportunity.revenue), 0))
         .filter(Opportunity.source_sheet.isnot(None))
         .group_by(Opportunity.source_sheet))
    return {sheet: (n, int(a), money(rev)) for sheet, n, a, rev in q}


def explain_summary_gap(measure, rows):
    """The rows that account for a Summary-vs-raw difference on one measure."""
    notes = []
    for row in rows:
        where = f"row {row['row']} ({row['account']})"
        if row["outside_table"]:
            value = {0: "1 deal", 1: f"{row['activities']} activities",
                     2: f"revenue {row['revenue']:,.2f}"}[measure]
            if measure == 0 or (measure == 1 and row["activities"]) or (measure == 2 and row["revenue"]):
                notes.append(f"{where} sits below the end of the Excel table, so the Summary "
                             f"formulas never read it ({value})")
        elif measure == 2 and row["revenue_is_text"]:
            notes.append(f"{where}: revenue typed as text {row['revenue_cell']!r}, which Excel's "
                         f"SUMIFS skips ({row['revenue']:,.2f} missing from the Summary)")
    return notes


def normalise(name):
    name = re.sub(r"[^a-z0-9 ]", " ", str(name).lower())
    name = re.sub(r"\b(ltd|limited|plc|kenya|ke|co|company|the|group|bank|inc)\b", " ", name)
    return re.sub(r"\s+", " ", name).strip()


def similar_pairs(names, threshold):
    names = sorted(set(names))
    norm = {n: normalise(n) for n in names}
    pairs = []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            na, nb = norm[a], norm[b]
            if not na or not nb:
                continue
            score = 1.0 if na == nb else SequenceMatcher(None, na, nb).ratio()
            if score >= threshold:
                pairs.append((round(score, 2), a, b))
    return sorted(pairs, reverse=True)


def build_report(xlsx_path):
    wb = openpyxl.load_workbook(xlsx_path, data_only=True)
    wb_formulas = openpyxl.load_workbook(xlsx_path)  # table definitions live here
    summary = read_summary(wb)
    raw, raw_rows = read_raw_tabs(wb, wb_formulas)
    dbase = read_database()

    lines = ["# Workbook reconciliation report", ""]
    lines += ["| Specialist | Measure | Summary tab | Raw tabs | Database | Import complete? | Summary right? |",
              "|---|---|---|---|---|---|---|"]
    all_import_ok, problems = True, []  # problems: (tab, measure index, summary, raw)
    for tab in SPECIALIST_TABS:
        owner = SPECIALIST_META[tab][0]
        s = summary.get(owner, (None, None, None))
        r, d = raw[tab], dbase.get(tab, (0, 0, Decimal("0")))
        for i, label in enumerate(["Deals", "Activities", "Revenue"]):
            same_import = abs(Decimal(str(r[i])) - Decimal(str(d[i]))) <= TOLERANCE
            summary_ok = s[i] is not None and abs(Decimal(str(s[i])) - Decimal(str(r[i]))) <= TOLERANCE
            all_import_ok &= same_import
            if not summary_ok:
                problems.append((tab, i, s[i], r[i]))
            fmt = (lambda v: f"{v:,.2f}") if i == 2 else (lambda v: f"{v:,}")
            lines.append(f"| {owner} | {label} | {fmt(s[i]) if s[i] is not None else '-'} | "
                         f"{fmt(r[i])} | {fmt(d[i])} | {'yes' if same_import else '**NO**'} | "
                         f"{'yes' if summary_ok else '**no**'} |")
    tot = lambda src, i: sum((v[i] for v in src.values()), Decimal("0") if i == 2 else 0)
    lines += ["", f"**Totals.** Summary tab: {tot(summary, 0):,} deals, {tot(summary, 2):,.2f} revenue. "
              f"Raw tabs: {tot(raw, 0):,} deals, {tot(raw, 2):,.2f}. "
              f"Database: {tot(dbase, 0):,} deals, {tot(dbase, 2):,.2f}.", ""]
    lines.append("**Verdict:** " + (
        "the database matches every specialist tab exactly. Nothing was lost in the import."
        if all_import_ok else "the database does NOT match the tabs. Do not go live until this is fixed."))
    lines.append("")

    lines += ["## Why the Summary tab disagrees", ""]
    if not problems:
        lines += ["It doesn't: every figure agrees.", ""]
    labels = ["deals", "activities", "revenue"]
    for tab, i, s_val, r_val in problems:
        fmt = (lambda v: f"{v:,.2f}") if i == 2 else (lambda v: f"{v:,}")
        lines.append(f"**{SPECIALIST_META[tab][0]}, {labels[i]}:** Summary {fmt(s_val)}, "
                     f"actual {fmt(r_val)} (difference {fmt(Decimal(str(r_val)) - Decimal(str(s_val)))})")
        notes = explain_summary_gap(i, raw_rows[tab])
        lines += [f"- {n}" for n in notes] or ["- No row-level cause found; check the Summary formula."]
        lines.append("")

    accounts = [a.name for a in Account.query.all()]
    ams = [a.canonical_name for a in AccountManager.query.all()]
    lines += ["## Possible duplicate accounts (confirm before merging)", ""]
    pairs = similar_pairs(accounts, 0.88)
    lines += [f"- {a} / {b} (similarity {s})" for s, a, b in pairs] or ["- None found."]
    lines += ["", "## Possible duplicate account managers (confirm before merging)", ""]
    pairs = similar_pairs(ams, 0.6) + [(0.0, n, "(single name only)") for n in ams if " " not in n.strip()]
    lines += [f"- {a} / {b}" + (f" (similarity {s})" if s else "") for s, a, b in pairs] or ["- None found."]
    unassigned = Opportunity.query.filter(Opportunity.account_manager_id.is_(None)).count()
    lines += ["", f"## Deals with no account manager: {unassigned}", "",
              "Imported as Unassigned. Assign an AM in the app; until then only management "
              "and the specialist can see them.", ""]
    return "\n".join(lines), all_import_ok


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("workbook")
    parser.add_argument("--out", default="reconciliation_report.md")
    args = parser.parse_args()
    app = create_app()
    with app.app_context():
        report, ok = build_report(args.workbook)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(report)
    print(report)
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    main()
