import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent / "planner.db"
DATE = "2026-12-20"          # выбранная будущая дата
WORK_START = 540             # 09:00 в минутах от полуночи
WORK_END = 1080              # 18:00

INITIAL_EVENTS = [
    (1, "Встреча с командой", 600, 660, 1),   # 10:00–11:00
    (2, "Обед",              780, 840, 1),   # 13:00–14:00
    (3, "Встреча с клиентом", 840, 900, 1),   # 14:00–15:00
]
INITIAL_TASKS = [
    (1, "Подготовить отчёт",      90, "Высокий", 780),   # до 13:00
    (2, "Подготовить презентацию", 120, "Высокий", 1080), # до 18:00
    (3, "Ответить на письма",      30, "Средний", 1080),
    (4, "Обновить инструкцию",     60, "Низкий",  1080),
]

def connect():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    return c

def init_db():
    c = connect()
    c.executescript("""
    CREATE TABLE IF NOT EXISTS events (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        start INTEGER NOT NULL,
        end INTEGER NOT NULL,
        fixed INTEGER NOT NULL DEFAULT 1
    );
    CREATE TABLE IF NOT EXISTS tasks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        duration INTEGER NOT NULL,
        priority TEXT NOT NULL,
        deadline INTEGER NOT NULL,
        scheduled_start INTEGER,
        scheduled_end INTEGER
    );
    """)
    c.commit(); c.close()

def reset_data():
    c = connect()
    c.execute("DELETE FROM events")
    c.execute("DELETE FROM tasks")
    c.execute("DELETE FROM sqlite_sequence WHERE name='tasks'")
    c.executemany("INSERT INTO events VALUES (?,?,?,?,?)", INITIAL_EVENTS)
    c.executemany(
        "INSERT INTO tasks (id,name,duration,priority,deadline) VALUES (?,?,?,?,?)",
        INITIAL_TASKS,
    )
    c.commit(); c.close()

def get_events():
    c = connect(); rows = [dict(r) for r in c.execute("SELECT * FROM events ORDER BY start")]; c.close(); return rows

def get_tasks():
    c = connect(); rows = [dict(r) for r in c.execute("SELECT * FROM tasks ORDER BY id")]; c.close(); return rows

def get_task(task_id):
    c = connect(); r = c.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone(); c.close()
    return dict(r) if r else None

def add_task(name, duration, priority, deadline_minutes):
    c = connect()
    c.execute("INSERT INTO tasks (name,duration,priority,deadline) VALUES (?,?,?,?)",
              (name, duration, priority, deadline_minutes))
    c.commit()
    tid = c.execute("SELECT last_insert_rowid()").fetchone()[0]
    c.close()
    return tid