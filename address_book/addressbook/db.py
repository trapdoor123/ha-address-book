"""SQLite storage: connection handling, schema and settings."""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

SCHEMA_VERSION = 8

SCHEMA = """
CREATE TABLE IF NOT EXISTS households (
    id INTEGER PRIMARY KEY,
    display_name TEXT NOT NULL,
    label_name TEXT NOT NULL DEFAULT '',
    surname TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    xmas_on_list INTEGER NOT NULL DEFAULT 0,
    xmas_method TEXT,
    archived INTEGER NOT NULL DEFAULT 0,
    import_notes TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    deleted_at TEXT
);

CREATE TABLE IF NOT EXISTS partnerships (
    id INTEGER PRIMARY KEY,
    member_a INTEGER NOT NULL REFERENCES members(id),
    member_b INTEGER NOT NULL REFERENCES members(id),
    kind TEXT NOT NULL DEFAULT 'married',
    start_day INTEGER,
    start_month INTEGER,
    start_year INTEGER,
    anniversary INTEGER NOT NULL DEFAULT 1,
    end_reason TEXT NOT NULL DEFAULT '',
    end_day INTEGER,
    end_month INTEGER,
    end_year INTEGER,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    deleted_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_partnerships_a ON partnerships(member_a);
CREATE INDEX IF NOT EXISTS ix_partnerships_b ON partnerships(member_b);

CREATE TABLE IF NOT EXISTS name_history (
    id INTEGER PRIMARY KEY,
    member_id INTEGER NOT NULL REFERENCES members(id),
    title TEXT NOT NULL DEFAULT '',
    first_name TEXT NOT NULL DEFAULT '',
    surname TEXT NOT NULL DEFAULT '',
    until_day INTEGER,
    until_month INTEGER,
    until_year INTEGER,
    reason TEXT NOT NULL DEFAULT '',
    partnership_id INTEGER REFERENCES partnerships(id),
    created_at TEXT NOT NULL,
    deleted_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_name_history_member ON name_history(member_id);

CREATE TABLE IF NOT EXISTS birthday_cards (
    id INTEGER PRIMARY KEY,
    member_id INTEGER NOT NULL REFERENCES members(id),
    year INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    deleted_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_birthday_cards ON birthday_cards(member_id, year);

CREATE TABLE IF NOT EXISTS quality_acks (
    id INTEGER PRIMARY KEY,
    household_id INTEGER NOT NULL REFERENCES households(id),
    rule_key TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    label TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    deleted_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_quality_acks_household ON quality_acks(household_id);

CREATE TABLE IF NOT EXISTS addresses (
    id INTEGER PRIMARY KEY,
    household_id INTEGER NOT NULL REFERENCES households(id),
    line1 TEXT NOT NULL DEFAULT '',
    line2 TEXT NOT NULL DEFAULT '',
    line3 TEXT NOT NULL DEFAULT '',
    line4 TEXT NOT NULL DEFAULT '',
    town TEXT NOT NULL DEFAULT '',
    county TEXT NOT NULL DEFAULT '',
    postcode TEXT NOT NULL DEFAULT '',
    country TEXT NOT NULL DEFAULT '',
    valid_from TEXT,
    valid_to TEXT,
    created_at TEXT NOT NULL,
    deleted_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_addresses_household ON addresses(household_id);

CREATE TABLE IF NOT EXISTS members (
    id INTEGER PRIMARY KEY,
    household_id INTEGER NOT NULL REFERENCES households(id),
    kind TEXT NOT NULL DEFAULT 'person',
    title TEXT NOT NULL DEFAULT '',
    first_name TEXT NOT NULL DEFAULT '',
    surname TEXT NOT NULL DEFAULT '',
    species TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'current',
    bday_day INTEGER,
    bday_month INTEGER,
    bday_year INTEGER,
    greeting TEXT NOT NULL DEFAULT 'post',
    remind INTEGER NOT NULL DEFAULT 1,
    lead_days INTEGER,
    notes TEXT NOT NULL DEFAULT '',
    xmas_gift TEXT NOT NULL DEFAULT '',
    bday_gift TEXT NOT NULL DEFAULT '',
    relation TEXT NOT NULL DEFAULT '',
    relation_of TEXT NOT NULL DEFAULT '',
    relation_of_id INTEGER REFERENCES members(id) ON DELETE SET NULL,
    died_day INTEGER,
    died_month INTEGER,
    died_year INTEGER,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    deleted_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_members_household ON members(household_id);

CREATE TABLE IF NOT EXISTS mailings (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'christmas',
    year INTEGER,
    track_sent INTEGER NOT NULL DEFAULT 1,
    track_received INTEGER NOT NULL DEFAULT 1,
    reply_label TEXT NOT NULL DEFAULT 'Card received',
    created_at TEXT NOT NULL,
    deleted_at TEXT
);

CREATE TABLE IF NOT EXISTS mailing_recipients (
    id INTEGER PRIMARY KEY,
    mailing_id INTEGER NOT NULL REFERENCES mailings(id),
    household_id INTEGER NOT NULL REFERENCES households(id),
    member_id INTEGER REFERENCES members(id),
    sending INTEGER NOT NULL DEFAULT 1,
    method TEXT,
    written INTEGER NOT NULL DEFAULT 0,
    sent INTEGER NOT NULL DEFAULT 0,
    label_printed INTEGER NOT NULL DEFAULT 0,
    received INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    deleted_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_recipients_mailing ON mailing_recipients(mailing_id);
CREATE INDEX IF NOT EXISTS ix_recipients_household ON mailing_recipients(household_id);

CREATE TABLE IF NOT EXISTS posting_dates (
    id INTEGER PRIMARY KEY,
    year INTEGER NOT NULL,
    kind TEXT NOT NULL,            -- 'inland' or 'international'
    key TEXT NOT NULL,             -- e.g. '2nd', '1st', or the destination text
    label TEXT NOT NULL,
    date TEXT NOT NULL,            -- ISO date
    source TEXT NOT NULL,          -- 'royalmail', 'bundled' or 'manual'
    fetched_at TEXT NOT NULL,
    UNIQUE(year, kind, key)
);

CREATE TABLE IF NOT EXISTS batches (
    id INTEGER PRIMARY KEY,
    ts TEXT NOT NULL,
    label TEXT NOT NULL,
    user_id TEXT NOT NULL DEFAULT '',
    user_name TEXT NOT NULL DEFAULT '',
    user_display TEXT NOT NULL DEFAULT '',
    undone_by INTEGER
);

CREATE TABLE IF NOT EXISTS revisions (
    id INTEGER PRIMARY KEY,
    batch_id INTEGER NOT NULL REFERENCES batches(id),
    ts TEXT NOT NULL,
    action TEXT NOT NULL,          -- create, update, delete, restore
    entity TEXT NOT NULL,
    entity_id INTEGER NOT NULL,
    before TEXT,
    after TEXT,
    household_id INTEGER,
    undone_by INTEGER
);
CREATE INDEX IF NOT EXISTS ix_revisions_entity ON revisions(entity, entity_id);
CREATE INDEX IF NOT EXISTS ix_revisions_household ON revisions(household_id);
CREATE INDEX IF NOT EXISTS ix_revisions_batch ON revisions(batch_id);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS import_sessions (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    filename TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    data TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS label_jobs (
    id INTEGER PRIMARY KEY,
    created_at TEXT NOT NULL,
    user_display TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    spec TEXT NOT NULL
);
"""

DEFAULT_SETTINGS = {
    "our_address": "",
    "uk_class": "2nd",
    "label_layout": "avery_j8163",
    "label_offset_x": 0.0,
    "label_offset_y": 0.0,
    "label_font": "sans",
    "label_text_size": "medium",
    "label_side_notes": False,
    "print_county": True,
    "notify_targets": [],
    "delivery_days_uk": 3,
    "delivery_days_overseas": 7,
    "default_lead_days": 7,
    "buy_lead_days": 14,
    "bank_holiday_division": "england-and-wales",
    "bank_holidays": [],
    "bank_holidays_fetched": "",
    "posting_dates_last_check": "",
    "posting_dates_status": "",
    # Thermal label printer (spec §7)
    "label_output": "",
    "thermal_enabled": False,
    "thermal_transport": "usb",
    "thermal_device": "/dev/usb/lp0",
    "thermal_host": "",
    "thermal_port": 9100,
    "thermal_language": "tspl",
    "thermal_width_mm": 102.0,
    "thermal_height_mm": 51.0,
    "thermal_gap_mm": 3.0,
    "thermal_dpi": 203,
    "thermal_offset_x": 0.0,
    "thermal_offset_y": 0.0,
    "thermal_density": 8,
    "thermal_font": "sans",
    "thermal_text_size": "medium",
    "thermal_upside_down": False,
}


def data_dir() -> str:
    path = os.environ.get("DATA_DIR", "/data")
    os.makedirs(path, exist_ok=True)
    return path


def db_path() -> str:
    return os.path.join(data_dir(), "addressbook.db")


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def connect(path: str | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(path or db_path(), isolation_level=None, check_same_thread=False, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    existing = {r["name"] for r in conn.execute("PRAGMA table_info(households)")}
    if existing and "import_notes" not in existing:
        conn.execute("ALTER TABLE households ADD COLUMN import_notes TEXT NOT NULL DEFAULT '[]'")
    members = {r["name"] for r in conn.execute("PRAGMA table_info(members)")}
    for col in ("xmas_gift", "bday_gift", "relation", "relation_of"):  # columns added since the first release
        if members and col not in members:
            conn.execute(f"ALTER TABLE members ADD COLUMN {col} TEXT NOT NULL DEFAULT ''")
    for col in ("died_day", "died_month", "died_year"):
        if members and col not in members:
            conn.execute(f"ALTER TABLE members ADD COLUMN {col} INTEGER")
    if members and "relation_of_id" not in members:
        conn.execute("ALTER TABLE members ADD COLUMN relation_of_id INTEGER REFERENCES members(id) ON DELETE SET NULL")
    conn.executescript(SCHEMA)
    if existing and version < 2:
        # 0.1.4: the "Check import" tag is replaced by live data-quality checks
        for row in conn.execute("SELECT id, tags FROM households WHERE tags LIKE '%Check import%'").fetchall():
            tags = [t.strip() for t in row["tags"].split(",") if t.strip() and t.strip() != "Check import"]
            conn.execute("UPDATE households SET tags=? WHERE id=?", (", ".join(tags), row["id"]))
    conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")


@contextmanager
def transaction(conn: sqlite3.Connection):
    """Run a block in one write transaction (rolled back on error)."""
    if conn.in_transaction:
        yield conn
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except Exception:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def row_to_dict(row) -> dict | None:
    return dict(row) if row is not None else None


# ---------------------------------------------------------------- settings
def get_setting(conn: sqlite3.Connection, key: str):
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    if row is None:
        return DEFAULT_SETTINGS.get(key)
    return json.loads(row["value"])


def get_settings(conn: sqlite3.Connection) -> dict:
    out = dict(DEFAULT_SETTINGS)
    for row in conn.execute("SELECT key, value FROM settings"):
        out[row["key"]] = json.loads(row["value"])
    return out


def set_setting(conn: sqlite3.Connection, key: str, value) -> None:
    conn.execute(
        "INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, json.dumps(value)),
    )
