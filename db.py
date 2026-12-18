import sqlite3
from datetime import datetime
import pandas as pd

DB_PATH = "timetable.db"
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]

def get_conn():
    return sqlite3.connect(DB_PATH, check_same_thread=False)

def add_log(action, details, conn=None):
    close_after = False
    if conn is None:
        conn = get_conn()
        close_after = True
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn.execute("INSERT INTO logs (timestamp, action, details) VALUES (?, ?, ?)", (ts, action, details))
    conn.commit()
    if close_after:
        conn.close()

def init_db():
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT,
            action TEXT,
            details TEXT
        )
    """)
    conn.commit()

    existing = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    if "allocations" not in existing:
        pd.DataFrame(columns=[
            "Semester", "Division", "Subject", "Type", "Faculty", "Weekly_Hours", "Semester_Load"
        ]).to_sql("allocations", conn, if_exists="replace", index=False)
        add_log("INIT", "Initialized empty allocations table.", conn)
    if "rooms" not in existing:
        pd.DataFrame(columns=["Room", "Type"]).to_sql("rooms", conn, if_exists="replace", index=False)
        add_log("INIT", "Initialized empty rooms table.", conn)
    if "faculty" not in existing:
        pd.DataFrame(columns=["Faculty", "Full_Name", "Max_Weekly_Hours", "Color", "Start_Slot", "Fixed_Room"]).to_sql("faculty", conn, if_exists="replace", index=False)
        add_log("INIT", "Initialized empty faculty table.", conn)
    if "timetable" not in existing:
        pd.DataFrame(columns=[
            "Day", "Slot", "Semester", "Division", "Sem_Div", "Subject", "Type", "Faculty", "Room"
        ]).to_sql("timetable", conn, if_exists="replace", index=False)
    conn.close()

def load_table(table_name):
    conn = get_conn()
    try:
        df = pd.read_sql(f'SELECT * FROM "{table_name}"', conn)
    except Exception:
        df = pd.DataFrame()
    conn.close()
    return df

def save_table(table_name, df, log_action=None, log_details=None):
    conn = get_conn()
    df.to_sql(table_name, conn, if_exists="replace", index=False)
    if log_action and log_details:
        add_log(log_action, log_details, conn)
    conn.close()

def get_setting(key, default=None):
    conn = get_conn()
    try:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    except sqlite3.OperationalError:
        row = None
    conn.close()
    return row[0] if row else default


def set_setting(key, value):
    conn = get_conn()
    conn.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")
    conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) "
                 "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, str(value)))
    conn.commit()
    add_log("SETTING", f"{key} = {value}", conn)
    conn.close()