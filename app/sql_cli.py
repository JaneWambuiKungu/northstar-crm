"""
`flask sql "SELECT ..."`: run a read-only SQL query against the configured
database and print the result as a table. A learning and support tool:
anything other than a single SELECT (or WITH ... SELECT) is refused, and the
query runs inside a transaction that is always rolled back.
"""
import re

import click
from sqlalchemy import text

from app.models import db

_READ_ONLY = re.compile(r"^\s*(select|with)\b", re.IGNORECASE)


@click.command("sql")
@click.argument("query")
@click.option("--limit", default=50, show_default=True, help="Maximum rows to print.")
def sql_command(query, limit):
    """Run a read-only SQL query and print the rows."""
    if not _READ_ONLY.match(query) or ";" in query.strip().rstrip(";"):
        raise click.UsageError("Only a single SELECT (or WITH ... SELECT) query is allowed.")
    with db.engine.connect() as conn:
        trans = conn.begin()
        try:
            result = conn.execute(text(query.strip().rstrip(";")))
            cols = list(result.keys())
            rows = result.fetchmany(limit + 1)
        finally:
            trans.rollback()
    shown = [[("" if v is None else str(v)) for v in r] for r in rows[:limit]]
    widths = [min(40, max([len(c)] + [len(r[i]) for r in shown])) for i, c in enumerate(cols)]
    line = "  ".join(c.ljust(w)[:w] for c, w in zip(cols, widths))
    click.echo(line)
    click.echo("  ".join("-" * w for w in widths))
    for r in shown:
        click.echo("  ".join(v.ljust(w)[:w] for v, w in zip(r, widths)))
    more = " (more rows not shown, use --limit)" if len(rows) > limit else ""
    click.echo(f"\n{len(shown)} row(s){more}")
