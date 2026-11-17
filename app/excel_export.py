"""
Read-only Excel export, generated FROM the database. This is the only
direction data ever flows into Excel now — nothing reads this file back in.

Run manually: `python -m app.excel_export`
Or on a schedule: wire this into a GitHub Actions cron job / Azure
WebJob that runs it nightly and drops the file into SharePoint/OneDrive
for whoever still wants the familiar workbook view.
"""
import os
from datetime import datetime, timezone

import openpyxl
from openpyxl.styles import Font

from app import create_app
from app.models import db, Specialist, Opportunity
from app.config import get_config


HEADER = [
    "Solution Area", "Solution Owner", "Account", "AM", "ACTIVITY",
    "Number of Activities", "Products", "Quantity", "Description",
    "Deal Stage", "Target Stream", "Use Cases", "Profit", "Revenue",
    "Expected Close", "Quarter",
]


def build_workbook() -> openpyxl.Workbook:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)

    for specialist in Specialist.query.order_by(Specialist.full_name).all():
        ws = wb.create_sheet(title=specialist.full_name[:31])  # Excel's 31-char sheet-name limit
        ws["B2"] = "SS — PERFORMANCE TRACKER (read-only export, generated from the live system)"
        ws["B2"].font = Font(bold=True)
        ws["B3"] = f"Generated {datetime.now(timezone.utc).isoformat(timespec='minutes')} UTC — edits here are NOT saved back."
        ws.append([])
        ws.append([])
        ws.append([])
        ws.append(["Solution Area"] + [None] * (len(HEADER) - 1))
        for col, title in enumerate(HEADER, start=1):
            ws.cell(row=7, column=col, value=title).font = Font(bold=True)

        row = 8
        for opp in Opportunity.query.filter_by(specialist_id=specialist.id).all():
            # activity_count comes from the audit trail, not a hand-typed number
            activity_count = len(opp.activity_log)
            ws.append([
                opp.solution_area.name,
                specialist.full_name,
                opp.account.name,
                opp.account_manager.canonical_name,
                opp.current_activity.value if opp.current_activity else None,
                activity_count,
                opp.products,
                opp.quantity_raw,
                opp.description,
                opp.deal_stage.value,
                opp.target_stream.code if opp.target_stream else None,
                opp.use_cases,
                float(opp.profit) if opp.profit is not None else None,
                float(opp.revenue) if opp.revenue is not None else None,
                opp.expected_close,
                opp.quarter,
            ])
            row += 1

    summary = wb.create_sheet(title="Summary", index=0)
    total_opps = Opportunity.query.count()
    total_revenue = db.session.query(db.func.coalesce(db.func.sum(Opportunity.revenue), 0)).scalar()
    summary["A1"] = "SS Performance Tracker — All Owners Dashboard (read-only export)"
    summary["A4"] = "OPPORTUNITIES"
    summary["A5"] = total_opps
    summary["D4"] = "TOTAL REVENUE"
    summary["D5"] = float(total_revenue)

    return wb


def main():
    app = create_app()
    with app.app_context():
        wb = build_workbook()
        out_dir = app.config["EXCEL_EXPORT_DIR"]
        os.makedirs(out_dir, exist_ok=True)
        path = os.path.join(out_dir, f"northstar_export_{datetime.now(timezone.utc):%Y%m%d_%H%M}.xlsx")
        wb.save(path)
        print(f"Wrote {path}")


if __name__ == "__main__":
    main()
