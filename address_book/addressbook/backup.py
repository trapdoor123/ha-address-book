"""Exports (CSV, Excel, JSON backup) and restore from a JSON backup."""
from __future__ import annotations

import csv
import io
import json

import openpyxl

from . import repo
from .db import SCHEMA_VERSION, now_iso, transaction
from .textutil import greeting_names

TABLES = ["households", "addresses", "members", "partnerships", "name_history", "birthday_cards", "mailings", "mailing_recipients",
          "quality_acks", "posting_dates",
          "batches", "revisions", "settings", "label_jobs"]
COLUMNS = ["Envelope name", "Name", "Surname", "Address line 1", "Address line 2", "Address line 3",
           "Address line 4", "Town", "County", "Postcode", "Country", "Christmas card", "Delivery",
           "People and pets", "Birthdays", "Phone", "Email", "Tags", "Notes", "Archived"]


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
    w.writerows(household_rows(conn))
    return buf.getvalue()


def to_xlsx(conn) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Addresses"
    ws.append(COLUMNS)
    for r in household_rows(conn):
        ws.append(r)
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
    if data.get("app") != "address_book" or "tables" not in data:
        raise ValueError("That isn't an Address Book backup file")
    total = 0
    with transaction(conn):
        conn.execute("PRAGMA defer_foreign_keys=ON")
        for t in reversed(TABLES):
            conn.execute(f"DELETE FROM {t}")
        for t in TABLES:
            cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({t})")}
            for row in data["tables"].get(t, []):
                row = {k: v for k, v in row.items() if k in cols}
                if not row:
                    continue
                conn.execute(f"INSERT INTO {t}({', '.join(row)}) VALUES({', '.join('?' for _ in row)})",
                             tuple(row.values()))
                total += 1
    return total
