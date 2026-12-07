"""
One-time migration of StockMaster's local SQLite data into an already-created
PostgreSQL database. Run from the project folder after setting DATABASE_URL.

This script refuses to import if any destination table already contains data.
It does not delete or modify database.db.
"""
import os
import sqlite3
import sys

import psycopg2

SQLITE_FILE = os.path.join(os.path.dirname(__file__), "database.db")
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
TABLES = {
    "businesses": ["id", "name", "email", "phone", "location", "created_at", "plan", "status"],
    "users": ["id", "business_id", "full_name", "email", "password_hash", "role", "created_at"],
    "products": ["id", "business_id", "name", "category", "buying_price", "selling_price", "quantity", "created_at"],
    "stock_movements": ["id", "business_id", "product_id", "quantity", "unit_cost", "total_cost", "movement_date"],
    "sales": ["id", "business_id", "product_id", "product_name", "quantity", "buying_price", "selling_price", "total_revenue", "total_cost", "profit", "sale_date", "cashier_user_id", "payment_method", "transaction_ref"],
    "offline_sale_sync": ["id", "business_id", "client_sale_id", "transaction_ref", "first_sale_id", "created_at"],
}


def main():
    if not DATABASE_URL:
        sys.exit("ERROR: Set DATABASE_URL to your PostgreSQL connection URL first.")
    if not os.path.exists(SQLITE_FILE):
        sys.exit("ERROR: database.db was not found beside this script.")

    source = sqlite3.connect(SQLITE_FILE)
    source.row_factory = sqlite3.Row
    target = psycopg2.connect(DATABASE_URL.replace("postgres://", "postgresql://", 1), sslmode="require")

    try:
        with target:
            with target.cursor() as cur:
                for table in TABLES:
                    cur.execute(f'SELECT COUNT(*) FROM "{table}"')
                    if cur.fetchone()[0] != 0:
                        raise RuntimeError(
                            f"Destination table {table} is not empty. "
                            "Migration stopped to prevent duplicate or overwritten records."
                        )

                totals = {}
                for table, columns in TABLES.items():
                    rows = source.execute(
                        f'SELECT {", ".join(columns)} FROM "{table}" ORDER BY id'
                    ).fetchall()
                    totals[table] = len(rows)
                    if rows:
                        placeholders = ", ".join(["%s"] * len(columns))
                        names = ", ".join(f'"{column}"' for column in columns)
                        cur.executemany(
                            f'INSERT INTO "{table}" ({names}) VALUES ({placeholders})',
                            [tuple(row[column] for column in columns) for row in rows],
                        )

                for table in TABLES:
                    cur.execute(
                        f"""SELECT setval(
                            pg_get_serial_sequence('{table}', 'id'),
                            GREATEST(COALESCE((SELECT MAX(id) FROM "{table}"), 1), 1),
                            EXISTS(SELECT 1 FROM "{table}")
                        )"""
                    )

        print("Migration completed. Records imported:")
        for table, count in totals.items():
            print(f"  {table}: {count}")
        print("Your original database.db has not been changed.")
    finally:
        source.close()
        target.close()


if __name__ == "__main__":
    main()
