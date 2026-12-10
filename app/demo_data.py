"""
`flask demo-data`: fill an EMPTY local database with fictional companies,
people and activity, for training, rehearsing the demo, and screenshots in
the guides. Nothing here is real: no CRAG client or staff name appears.

Only available where the laptop sign-in is (never in production), and it
refuses to touch a database that already has deals.
"""
import random
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal

import click
from flask.cli import with_appcontext

from app.models import (
    db, Account, AccountManager, ActivityLog, ActivityType, DealStage, LOCAL_TZ, Opportunity,
    PlannedActivity, SolutionArea, Specialist, Task, TaskPriority, TaskStatus, TargetStream, User,
    UserRole, local_today,
)

AREAS = ["AI", "FastTrack", "Security", "Azure", "Modern Work"]
SPECIALISTS = {"Achieng Otieno": ["AI", "FastTrack"], "Brian Kamau": ["Security"],
               "Faith Wanjiru": ["Azure"], "Kevin Oduya": ["Modern Work"]}
AMS = ["Grace Njeri", "David Mwangi", "Hassan Ali"]
STREAMS = {"WP": "Within Plan", "WS": "Within Stream", "NS": "New Stream", "C": "Carryover"}  # as in the workbook
CUSTOMERS = [
    "Acacia Bank", "Baobab Insurance", "Savanna Logistics", "Rift Valley Water Services", "Tana River Foods",
    "Simba Telecom", "Kilima Health Group", "Jacaranda University", "Mvua Energy", "Nyota Microfinance",
    "Pwani Shipping", "Twiga Motors", "Zawadi Retail", "Mlima Tea Estates", "Upendo Hospital", "Coastline Hotels",
]
PRODUCTS = {
    "AI": ["Copilot for Microsoft 365", "Azure OpenAI pilot", "Copilot Studio agents"],
    "FastTrack": ["FastTrack onboarding", "Teams adoption"],
    "Security": ["Defender XDR", "Sentinel SIEM", "Entra ID P2"],
    "Azure": ["Azure landing zone", "Backup and DR", "SQL migration"],
    "Modern Work": ["Microsoft 365 E3", "Teams Phone", "Intune rollout"],
}
WORK = [ActivityType.MEETINGS, ActivityType.TORS, ActivityType.DEMOS, ActivityType.PRESENTATIONS,
        ActivityType.SIZING, ActivityType.POCS, ActivityType.WORKSHOPS]
TASKS = ["Send revised quote", "Chase signed PO", "Book demo room", "Confirm meeting with IT head",
         "Share case study", "Update licence count", "Get budget approval date"]


def _utc(day, hour):
    return datetime.combine(day, time(hour, 0), tzinfo=LOCAL_TZ).astimezone(timezone.utc).replace(tzinfo=None)


@click.command("demo-data")
@with_appcontext
def demo_data_command():
    """Fill an empty local database with fictional training data."""
    if Opportunity.query.count():
        raise click.UsageError("This database already has deals. demo-data only fills an empty one.")
    rnd = random.Random(7)          # same data every time, so the guides match
    today = local_today()

    areas = {n: SolutionArea(name=n) for n in AREAS}
    specs = {n: Specialist(full_name=n, areas=[areas[a] for a in a_list]) for n, a_list in SPECIALISTS.items()}
    ams = {n: AccountManager(canonical_name=n) for n in AMS}
    streams = [TargetStream(code=c, name=n) for c, n in STREAMS.items()]
    customers = [Account(name=n, raw_aliases=[]) for n in CUSTOMERS]
    db.session.add_all([*areas.values(), *specs.values(), *ams.values(), *streams, *customers])
    db.session.flush()

    # users: the laptop test users for these people
    from app.dev_auth import create_dev_users
    click.get_current_context().invoke(create_dev_users)
    by_spec = {u.specialist_id: u for u in User.query.filter(User.role == UserRole.SOLUTION_SPECIALIST)}
    am_user = User.query.filter(User.role == UserRole.ACCOUNT_MANAGER).first()

    stages = [DealStage.PIPELINE] * 5 + [DealStage.FOCUSED] * 3 + [DealStage.CLOSED_WON] * 2 + [DealStage.CLOSED_LOST]
    deals = []
    with db.session.no_autoflush:   # build every deal first, then save them together
        for i in range(34):
            spec = rnd.choice(list(specs.values()))
            area = rnd.choice(spec.areas)
            stage = rnd.choice(stages)
            close = today + timedelta(days=rnd.randint(-40, 200))
            deal = Opportunity(
                account=customers[i % len(customers)], solution_area=area, specialist=spec,
                account_manager=rnd.choice(list(ams.values())), target_stream=rnd.choice(streams), deal_stage=stage,
                products=rnd.choice(PRODUCTS[area.name]), description=f"{rnd.choice(PRODUCTS[area.name])} for {rnd.randint(20, 400)} users",
                revenue=Decimal(rnd.randrange(8, 400) * 1000), expected_close=close, quarter=f"Q{(close.month - 1) // 3 + 1}",
                created_by=by_spec.get(spec.id))
            deals.append(deal)
    db.session.add_all(deals)
    db.session.flush()

    for deal in deals:
        who = by_spec[deal.specialist_id]
        days = sorted(rnd.sample(range(1, 75), rnd.randint(0, 5)), reverse=True)
        for n, d in enumerate(days):
            db.session.add(ActivityLog(opportunity=deal, activity_type=WORK[min(n, len(WORK) - 1)] if n else ActivityType.MEETINGS,
                                       completed_at=_utc(today - timedelta(days=d), rnd.randint(8, 17)),
                                       deal_stage_at_time=deal.deal_stage, completed_by=who))
        if deal.deal_stage in (DealStage.PIPELINE, DealStage.FOCUSED) and rnd.random() < 0.5:
            db.session.add(PlannedActivity(opportunity=deal, activity_type=rnd.choice([ActivityType.DEMOS, ActivityType.TORS, ActivityType.MEETINGS]),
                                           planned_for=today + timedelta(days=rnd.randint(-5, 20)), owner=who, created_by=who))

    if am_user:
        mine = [d for d in deals if d.account_manager_id == am_user.account_manager_id]
        for n, title in enumerate(TASKS):
            deal = mine[n % len(mine)] if mine else None
            due = None if n == 6 else today + timedelta(days=(-2, 0, 1, 3, 6, 12)[n])
            db.session.add(Task(title=f"{title}{' to ' + deal.account.name if deal else ''}", assigned_to=am_user,
                                created_by=am_user, due_date=due, opportunity=deal, account=deal.account if deal else None,
                                priority=TaskPriority.HIGH if n == 1 else TaskPriority.NORMAL,
                                status=TaskStatus.DONE if n == 5 else TaskStatus.OPEN))
    db.session.commit()
    click.echo(f"Demo data ready: {len(deals)} fictional deals for {len(customers)} fictional customers. "
               "Sign in at /dev/login.")
