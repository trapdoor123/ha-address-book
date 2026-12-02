"""Exports (CSV, Excel, JSON backup) and restore from a JSON backup."""
from __future__ import annotations

import csv
import io
import json

import openpyxl

from . import audit, repo
from .db import SCHEMA_VERSION, now_iso, transaction
from .textutil import greeting_names

TABLES = ["households", "addresses", "members", "partnerships", "name_history", "birthday_cards", "mailings", "mailing_recipients",
          "quality_acks", "posting_dates",
          "batches", "revisions", "settings", "label_jobs"]
COLUMNS = ["Envelope name", "Name", "Surname", "Address line 1", "Address line 2", "Address line 3",
           "Address line 4", "Town", "County", "Postcode", "Country", "Christmas card", "Delivery",
           "People and pets", "Birthdays", "Phone", "Email", "Tags", "Notes", "Archived"]
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _safe_cell(value):
    if isinstance(value, str) and value.startswith(_FORMULA_PREFIXES):
        return "'" + value
    return value


def household_rows(conn) -> list[list]:
    rows = []
    for h in repo.all_households(conn):
        a = h["address"] or {}
        bdays = "; ".join(
            f"{m['first_name']} {m['bday_day']}/{m['bday_month']}" + (f"/{m['bday_year']}" if m['bday_year'] else "")
            for m in h["members"] if m["bday_day"])
        rows.append([h["label_name"], h["display_name"], h["surname"], a.get("line1", ""), a.get("line2", ""),
                     a.get("line3", ""), a.get("line4", ""), a.get("town", ""), a.get("county", ""),
                     a.get("postcode", ""), a.get("country", ""), "Yes" if h["xmas_on_list"] else "No",
                     (h["xmas_method"] or "").title(), greeting_names(h["members"]), bdays, h["phone"],
                     h["email"], h["tags"], h["notes"], "Yes" if h["archived"] else "No"])
    return rows


def to_csv(conn) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(COLUMNS)
    for r in household_rows(conn):
        w.writerow([_safe_cell(v) for v in r])
    return buf.getvalue()


def to_xlsx(conn) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Addresses"
    ws.append(COLUMNS)
    for r in household_rows(conn):
        ws.append(r)
        # Store every text value as a plain string cell, so "=..." is never saved as a formula.
        # Unlike CSV this needs no visible apostrophe, so phone numbers like "+44 ..." stay as typed.
        for cell in ws[ws.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = "s"
    ws.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def to_json(conn) -> str:
    data = {"app": "address_book", "schema": SCHEMA_VERSION, "exported_at": now_iso(), "tables": {}}
    for t in TABLES:
        data["tables"][t] = [dict(r) for r in conn.execute(f"SELECT * FROM {t}")]
    return json.dumps(data, indent=1, default=str)


def restore_json(conn, text: str) -> int:
    data = json.loads(text)
    if not isinstance(data, dict) or data.get("app") != "address_book" or not isinstance(data.get("tables"), dict):
        raise ValueError("That isn't an Address Book backup file")
    tables = data["tables"]
    for t in TABLES:
        rows = tables.get(t, [])
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise ValueError(f"Backup table '{t}' is malformed")
    for rev in tables.get("revisions", []):
        if rev.get("entity") not in audit.AUDITED:
            raise ValueError(f"Backup contains an unknown audited table: {rev.get('entity')!r}")
    total = 0
    with transaction(conn):
        conn.execute("PRAGMA defer_foreign_keys=ON")
        conn.execute("DELETE FROM import_sessions")
        for t in reversed(TABLES):
            conn.execute(f"DELETE FROM {t}")
        for t in TABLES:
            cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({t})")}
            for row in tables.get(t, []):
                row = {k: v for k, v in row.items() if k in cols}
                if not row:
                    continue
                conn.execute(f"INSERT INTO {t}({', '.join(row)}) VALUES({', '.join('?' for _ in row)})",
                             tuple(row.values()))
                total += 1
    return total
