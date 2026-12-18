"""SQLite-хранилище учебной мини-CRM."""
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent / "crm.db"

# id, name, status, days_since_contact, next_step, priority
INITIAL_DEALS = [
    (1, "Альфа",   "Открыта", 10, "Позвонить клиенту",   "Обычный"),
    (2, "Бета",    "Открыта",  2, None,                  "Обычный"),
    (3, "Гамма",   "Открыта",  3, "Отправить предложение", "Обычный"),
    (4, "Дельта",  "Закрыта", 20, None,                  "Обычный"),
    (5, "Эпсилон", "Открыта",  8, None,                  "Обычный"),
]


def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = connect()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS deals (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL UNIQUE,
            status TEXT NOT NULL,
            days_since_contact INTEGER NOT NULL,
            next_step TEXT,
            priority TEXT NOT NULL
        )
    """)
    conn.commit()
    conn.close()


def reset_data():
    conn = connect()
    conn.execute("DELETE FROM deals")
    conn.executemany(
        "INSERT INTO deals (id, name, status, days_since_contact, next_step, priority) "
        "VALUES (?,?,?,?,?,?)",
        INITIAL_DEALS,
    )
    conn.commit()
    conn.close()


def get_deals():
    conn = connect()
    rows = [dict(r) for r in conn.execute("SELECT * FROM deals ORDER BY id")]
    conn.close()
    return rows


def get_deal(deal_id):
    conn = connect()
    row = conn.execute("SELECT * FROM deals WHERE id=?", (deal_id,)).fetchone()
    conn.close()
    return dict(row) if row else None