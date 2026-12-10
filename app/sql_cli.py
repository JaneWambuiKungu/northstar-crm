"""
`flask sql "SELECT ..."`: run a read-only SQL query against the configured
database and print the result as a table. A learning and support tool:
anything other than a single SELECT (or WITH ... SELECT), optionally with a
plain EXPLAIN in front to see the query plan, is refused, and the query runs
inside a transaction that is always rolled back. EXPLAIN ANALYZE is refused
because it actually runs the statement.
"""
import re

import click
from flask.cli import with_appcontext
from sqlalchemy import text

from app.models import db

_READ_ONLY = re.compile(r"^\s*(explain\s+(?!analy[sz]e\b)(?!\())?(select|with)\b", re.IGNORECASE)


@click.command("sql")
@click.argument("query")
@click.option("--limit", default=50, show_default=True, help="Maximum rows to print.")
@with_appcontext
def sql_command(query, limit):
    """Run a read-only SQL query and print the rows."""
    if not _READ_ONLY.match(query) or ";" in query.strip().rstrip(";"):
        raise click.UsageError("Only a single SELECT (or WITH ... SELECT) query, or EXPLAIN of one, is allowed.")
    with db.engine.connect() as conn:
        trans = conn.begin()
        if conn.dialect.name == "postgresql":
            # Belt and braces: the text check above can't see a data-changing
            # CTE (WITH x AS (DELETE ...) SELECT ...). Postgres itself refuses
            # any write in a READ ONLY transaction.
            conn.execute(text("SET TRANSACTION READ ONLY"))
        try:
            result = conn.execute(text(query.strip().rstrip(";")))
            cols = list(result.keys())
            rows = result.fetchmany(limit + 1)
        finally:
            trans.rollback()
    shown = [[("" if v is None else str(v)) for v in r] for r in rows[:limit]]
    cap = 120 if query.lstrip().lower().startswith("explain") else 40
    widths = [min(cap, max([len(c)] + [len(r[i]) for r in shown])) for i, c in enumerate(cols)]
    line = "  ".join(c.ljust(w)[:w] for c, w in zip(cols, widths))
    click.echo(line)
    click.echo("  ".join("-" * w for w in widths))
    for r in shown:
        click.echo("  ".join(v.ljust(w)[:w] for v, w in zip(r, widths)))
    more = " (more rows not shown, use --limit)" if len(rows) > limit else ""
    click.echo(f"\n{len(shown)} row(s){more}")
