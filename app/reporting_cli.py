"""
`flask reporting-reader`: create (or update the password of) the database
login Power BI uses. It can read the `reporting` schema and nothing else,
and every session it opens is read-only.

The password is never typed on the command line (it would land in shell
history). It's read from the POWERBI_READER_PASSWORD environment variable,
which infra/powerbi-reader.ps1 fills from Key Vault.
"""
import os

import click
from flask.cli import with_appcontext
from psycopg2 import sql

from app.models import db

ROLE = "powerbi_reader"


@click.command("reporting-reader")
@with_appcontext
def reporting_reader_command():
    """Create or update the read-only Power BI database login."""
    password = os.environ.get("POWERBI_READER_PASSWORD", "")
    if len(password) < 16:
        raise click.UsageError("Set POWERBI_READER_PASSWORD (16+ characters) first. See infra/powerbi-reader.ps1.")
    if db.engine.dialect.name != "postgresql":
        raise click.UsageError("Reporting needs Postgres; this database is " + db.engine.dialect.name)

    raw = db.engine.raw_connection()
    try:
        cur = raw.cursor()
        role, dbname = sql.Identifier(ROLE), sql.Identifier(db.engine.url.database)
        cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (ROLE,))
        verb = "ALTER" if cur.fetchone() else "CREATE"
        cur.execute(sql.SQL(verb + " ROLE {} LOGIN PASSWORD {} CONNECTION LIMIT 5").format(role, sql.Literal(password)))
        for stmt in [
            "ALTER ROLE {role} SET default_transaction_read_only = on",
            "REVOKE ALL ON SCHEMA public FROM {role}",
            "GRANT CONNECT ON DATABASE {db} TO {role}",
            "GRANT USAGE ON SCHEMA reporting TO {role}",
            "GRANT SELECT ON ALL TABLES IN SCHEMA reporting TO {role}",
            # views added by future migrations are readable too
            "ALTER DEFAULT PRIVILEGES IN SCHEMA reporting GRANT SELECT ON TABLES TO {role}",
        ]:
            cur.execute(sql.SQL(stmt).format(role=role, db=dbname))
        raw.commit()
    finally:
        raw.close()
    click.echo(f"{verb.title()}d login '{ROLE}': read-only, reporting schema only.")
