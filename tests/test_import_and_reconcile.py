"""
Stage 3: the workbook import keeps every deal, flags every fix, merges only
safe account duplicates, refuses to run twice, and the reconciliation
explains every difference against the Summary tab.

Uses a small synthetic workbook with the same shape as the real one, so the
tests never need client data.
"""
from decimal import Decimal

import openpyxl
import pytest
from openpyxl.worksheet.table import Table

from app import create_app
from app.models import db, Opportunity, Account, AccountManager
from scripts import seed_from_excel, reconcile_workbook
from scripts.seed_from_excel import SPECIALIST_TABS, SPECIALIST_META

HEADERS = ["Solution Area", "Solution Owner", "Account", "AM", "ACTIVITY",
           "Number of Activities", "Deal Stage", "Target Stream", "Revenue", "Quarter"]


def _write_workbook(path):
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    rows_by_tab = {tab: [] for tab in SPECIALIST_TABS}
    rows_by_tab["Mary"] = [
        ["AI", "Mary Mutiso", "KENYA AIRWAYS", "James Warui", "DEMOS", 3, "Pipeline", "WP", 1000, "Q3"],
        ["AI", "Mary Mutiso", "kenya Airways", None, "TOR'S", None, "Focused", "WS", 500, "Q4"],
        ["FastTrack", "Mary Mutiso", "Equity Bank", "James warui", None, None, "Closed-Won", "NS", "$ 250.00\xa0", "Solution Area"],
    ]
    rows_by_tab["Ted"] = [
        ["Security", "Ted Mbugua", "EQUITY LIMITED", "Anode Godwin", "POCS", 2, "Nonsense", "ZZ", "$ 100.00\xa0", "Q1"],
    ]
    for tab in SPECIALIST_TABS:
        ws = wb.create_sheet(tab)
        for c, h in enumerate(HEADERS, start=2):
            ws.cell(7, c, h)
        for i, row in enumerate(rows_by_tab[tab]):
            for c, v in enumerate(row, start=2):
                ws.cell(8 + i, c, v)
        # Excel table covers header + all rows except Mary's last one, which
        # is "typed below the table" like the real Opiyo row 121.
        last = 7 + max(1, len(rows_by_tab[tab]) - (1 if tab == "Mary" else 0))
        ws.add_table(Table(displayName=f"T_{tab}", ref=f"B7:K{last}"))

    summary = wb.create_sheet("Summary")
    for c, h in enumerate(["Solution Owner", "Opportunities", "Activities", "Revenue"], start=1):
        summary.cell(12, c, h)
    claims = {"Mary": (2, 4, 1500), "Ted": (1, 2, 0)}  # Excel: misses row below table + text revenue
    for i, tab in enumerate(SPECIALIST_TABS):
        deals, acts, rev = claims.get(tab, (0, 0, 0))
        for c, v in enumerate([SPECIALIST_META[tab][0], deals, acts, rev], start=1):
            summary.cell(13 + i, c, v)
    wb.save(path)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    app = create_app({"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'import.db'}"})
    with app.app_context():
        db.create_all()
    xlsx = tmp_path / "wb.xlsx"
    _write_workbook(xlsx)
    return app, xlsx, tmp_path


def _import(env, aliases=None):
    app, xlsx, tmp_path = env
    seed_from_excel.main(str(xlsx), str(tmp_path / "dq.csv"),
                         str(aliases or tmp_path / "none.csv"), app=app)
    return (tmp_path / "dq.csv").read_text(encoding="utf-8")


def test_keeps_deal_with_missing_am_and_flags_it(env):
    app, xlsx, tmp = env
    report = _import(env)
    with app.app_context():
        assert Opportunity.query.count() == 4
        unassigned = Opportunity.query.filter(Opportunity.account_manager_id.is_(None)).one()
        assert unassigned.account_manager_name == "Unassigned"
        assert (unassigned.source_sheet, unassigned.source_row) == ("Mary", 9)
    assert "missing AM -> imported as Unassigned" in report


def test_flags_every_value_it_had_to_change(env):
    app, xlsx, tmp = env
    report = _import(env)
    for expected in ["bad Quarter value", "Revenue typed as text", "unknown Deal Stage",
                     "unknown Target Stream"]:
        assert expected in report
    with app.app_context():
        text_rev = Opportunity.query.filter_by(source_sheet="Mary", source_row=10).one()
        assert text_rev.revenue == Decimal("250.00")


def test_merges_case_only_duplicates_but_not_fuzzy_ones(env):
    app, xlsx, tmp = env
    _import(env)
    with app.app_context():
        names = sorted(a.name for a in Account.query.all())
        assert names == ["EQUITY LIMITED", "Equity Bank", "KENYA AIRWAYS"]
        ams = sorted(a.canonical_name for a in AccountManager.query.all())
        assert ams == ["Godwin Anode", "James Warui"]


def test_confirmed_aliases_merge_fuzzy_duplicates(env):
    app, xlsx, tmp = env
    aliases = tmp / "aliases.csv"
    aliases.write_text("workbook_name,use_name\nEQUITY LIMITED,Equity Bank\n", encoding="utf-8")
    _import(env, aliases)
    with app.app_context():
        assert sorted(a.name for a in Account.query.all()) == ["Equity Bank", "KENYA AIRWAYS"]


def test_refuses_to_import_twice(env):
    app, xlsx, tmp = env
    _import(env)
    with pytest.raises(SystemExit):
        _import(env)
    with app.app_context():
        assert Opportunity.query.count() == 4


def test_reconciliation_matches_and_explains_summary_gaps(env):
    app, xlsx, tmp = env
    _import(env)
    with app.app_context():
        report, ok = reconcile_workbook.build_report(str(xlsx))
    assert ok
    assert "Nothing was lost in the import" in report
    assert "row 10 (Equity Bank) sits below the end of the Excel table" in report
    assert "revenue typed as text" in report
