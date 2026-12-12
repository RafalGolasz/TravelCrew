"""Apply the additive migrations to a TravelCrew database."""
import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv


def apply(conn, infra):
    # Serialize two team members running migrations against the same database.
    conn.execute("SELECT pg_advisory_xact_lock(752109681)")
    conn.execute("""CREATE TABLE IF NOT EXISTS travelcrew_migrations (
        name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())""")
    done = {row[0] for row in conn.execute("SELECT name FROM travelcrew_migrations")}
    for sql in [infra / "init.sql", *sorted(infra.glob("[0-9][0-9][0-9]_*.sql"))]:
        if sql.name not in done:
            conn.execute(sql.read_text(encoding="utf-8"))
            conn.execute("INSERT INTO travelcrew_migrations(name) VALUES (%s)", (sql.name,))


def main():
    load_dotenv()
    infra = Path(__file__).resolve().parents[2] / "infra"
    try:
        with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=4) as conn:
            apply(conn, infra)
    except (KeyError, psycopg.Error, ValueError):
        raise SystemExit("Migracja nie powiodła się. Sprawdź połączenie i bazowy schemat TravelCrew.") from None
    print("Migracja zapisanych podróży gotowa.")


if __name__ == "__main__":
    main()

