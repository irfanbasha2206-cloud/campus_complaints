"""
Run this ONCE locally before deploying to migrate your SQLite data to Neon.

Usage:
    pip install psycopg2-binary
    python migrate_to_neon.py
"""

import sqlite3
import psycopg2

SQLITE_PATH = r"C:\Users\OVIYA\OneDrive\Desktop\Irfan Projects\Campus Complaints\instance\campus_local.db"
NEON_URL = "postgresql://neondb_owner:npg_IKsYRSy7qJ4Z@ep-patient-frost-aoyuyyqb.c-2.ap-southeast-1.aws.neon.tech/neondb?sslmode=require"

print("Connecting to Neon...")
pg_conn = psycopg2.connect(NEON_URL)
pg_cur = pg_conn.cursor()
print("Connected to Neon!")

# --- Create tables ---
pg_cur.execute("""
CREATE TABLE IF NOT EXISTS users (
    id SERIAL PRIMARY KEY,
    username VARCHAR(80) NOT NULL,
    email VARCHAR(120) UNIQUE NOT NULL,
    password_hash VARCHAR(256) NOT NULL,
    role VARCHAR(20) NOT NULL DEFAULT 'student'
)
""")

pg_cur.execute("""
CREATE TABLE IF NOT EXISTS complaints (
    id SERIAL PRIMARY KEY,
    title VARCHAR(200) NOT NULL,
    description TEXT NOT NULL,
    location VARCHAR(100) NOT NULL,
    image_url VARCHAR(500),
    status VARCHAR(20) NOT NULL DEFAULT 'Pending',
    created_at TIMESTAMP NOT NULL DEFAULT NOW(),
    user_id INTEGER NOT NULL REFERENCES users(id)
)
""")
pg_conn.commit()
print("Tables created in Neon")

# --- Migrate from SQLite ---
sqlite_conn = sqlite3.connect(SQLITE_PATH)
sqlite_cur = sqlite_conn.cursor()

sqlite_cur.execute("SELECT id, username, email, password_hash, role FROM users")
users = sqlite_cur.fetchall()
print(f"Migrating {len(users)} users...")
for row in users:
    pg_cur.execute("""
        INSERT INTO users (id, username, email, password_hash, role)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (email) DO NOTHING
    """, row)

sqlite_cur.execute("SELECT id, title, description, location, image_url, status, created_at, user_id FROM complaints")
complaints = sqlite_cur.fetchall()
print(f"Migrating {len(complaints)} complaints...")
for row in complaints:
    pg_cur.execute("""
        INSERT INTO complaints (id, title, description, location, image_url, status, created_at, user_id)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT DO NOTHING
    """, row)

# Fix auto-increment sequences
pg_cur.execute("SELECT setval('users_id_seq', (SELECT COALESCE(MAX(id),1) FROM users))")
pg_cur.execute("SELECT setval('complaints_id_seq', (SELECT COALESCE(MAX(id),1) FROM complaints))")

pg_conn.commit()
print("Migration complete! All data is now in Neon.")

pg_cur.close()
pg_conn.close()
sqlite_conn.close()
