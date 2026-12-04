#!/usr/bin/env python3
import os
import sys
import psycopg2

def main():
    db_uri = os.environ.get("DATABASE_URI")
    if not db_uri:
        print("ERROR: DATABASE_URI environment variable not set", file=sys.stderr)
        sys.exit(1)

    print("Connecting to PostgreSQL...")
    conn = psycopg2.connect(db_uri)
    conn.autocommit = True

    with conn.cursor() as cur:
        print("Step 1: Creating 'announcements' table...")
        cur.execute("""
            CREATE TABLE IF NOT EXISTS announcements (
                id SERIAL PRIMARY KEY,
                title TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT NOW()
            );
        """)

        print("Step 2: Running seed binary/script to populate data...")
        cur.execute("SELECT COUNT(*) FROM announcements;")
        if cur.fetchone()[0] == 0:
            cur.execute("""
                INSERT INTO announcements (title) VALUES
                ('v2 Migration Complete!'),
                ('Ephemeral Job Rock Architecture Works!');
            """)
            print("Inserted 2 seed rows.")
        else:
            print("Table already populated; skipping seed.")

    conn.close()
    print("Migration finished successfully.")

if __name__ == "__main__":
    main()
