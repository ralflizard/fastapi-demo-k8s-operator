#!/usr/bin/env python3
import os
import sys

import psycopg2

TITLE = "v3 Migration Complete!"


def main():
    db_uri = os.environ.get("DATABASE_URI")
    if not db_uri:
        print("ERROR: DATABASE_URI environment variable not set", file=sys.stderr)
        sys.exit(1)

    print("Connecting to PostgreSQL...")
    conn = psycopg2.connect(db_uri)
    conn.autocommit = True

    with conn.cursor() as cur:
        print("Adding v3 announcement (idempotent)...")
        cur.execute(
            "INSERT INTO announcements (title) "
            "SELECT %s WHERE NOT EXISTS (SELECT 1 FROM announcements WHERE title = %s);",
            (TITLE, TITLE),
        )
        print(f"Inserted {cur.rowcount} row(s).")

    conn.close()
    print("Migration finished successfully.")


if __name__ == "__main__":
    main()
