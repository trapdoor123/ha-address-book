"""Exports (CSV, Excel, JSON backup) and restore from a JSON backup."""
from __future__ import annotations

import csv
import io
import json

import openpyxl

from . import audit, repo
from .db import SCHEMA_VERSION, now_iso, transaction
from .relationships import MONTH_NAMES
from .textutil import format_members
from .web import status_text

TABLES = ["households", "addresses", "members", "partnerships", "name_history", "birthday_cards", "mailings", "mailing_recipients",
          "quality_acks", "posting_dates",
          "batches", "revisions", "settings", "label_jobs"]
# The addresses export uses the same layout as the spreadsheet import (one row per household, the people in
# one column with (d), (dog) and so on, and a "Sent" and "Received" column for each Christmas), so a file
# exported here can be imported again with the columns matched automatically.
COLUMNS = ["Envelope name", "Known as", "Surname", "Address line 1", "Address line 2", "Address line 3",
           "Address line 4", "Town", "County", "Postcode", "Country", "Send Christmas card?",
           "Christmas delivery", "People", "Birthdays", "Phone", "Email", "Tags", "Comments", "Archived"]
PEOPLE_COLUMNS = ["Household", "Envelope name", "Title", "First name", "Surname", "Person or pet", "Status",
                  "Birthday", "Born", "For their birthday we send", "Birthday gift", "Christmas gift",
                  "Godchild or godparent", "Previous surnames", "Notes"]
BIRTHDAY_COLUMNS = ["name", "day", "month", "year", "lead_days", "greeting", "note"]
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _safe_cell(value):
    if isinstance(value, str) and value.startswith(_FORMULA_PREFIXES):
        return "'" + value
    return value


def _christmases(conn) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT id, year, track_sent, track_received FROM mailings WHERE kind='christmas' AND deleted_at IS NULL"
        " AND year IS NOT NULL ORDER BY year")]


def household_header(conn) -> list[str]:
    years = []
    for m in _christmases(conn):
        years += [f"Sent {m['year']}", f"Received {m['year']}"]
    return COLUMNS + years


def household_rows(conn) -> list[list]:
    seasons = _christmases(conn)
    cards: dict[tuple[int, int], dict] = {}
    for r in conn.execute("SELECT mailing_id, household_id, sending, sent, received FROM mailing_recipients"
                          " WHERE deleted_at IS NULL AND member_id IS NULL"):
        cards[(r["mailing_id"], r["household_id"])] = dict(r)
    rows = []
    for h in repo.all_households(conn):
        a = h["address"] or {}
        bdays = "; ".join(
            f"{m['first_name']} {m['bday_day']}/{m['bday_month']}" + (f"/{m['bday_year']}" if m['bday_year'] else "")
            for m in h["members"] if m["bday_day"])
        row = [h["label_name"], h["display_name"], h["surname"], a.get("line1", ""), a.get("line2", ""),
               a.get("line3", ""), a.get("line4", ""), a.get("town", ""), a.get("county", ""),
               a.get("postcode", ""), a.get("country", ""), "Yes" if h["xmas_on_list"] else "No",
               (h["xmas_method"] or "").title(), format_members(h["members"], h["surname"]), bdays, h["phone"],
               h["email"], h["tags"], h["notes"], "Yes" if h["archived"] else "No"]
        for m in seasons:
            c = cards.get((m["id"], h["id"]))
            # Blank when that year wasn't tracked, as in the original spreadsheet.
            row.append(("1" if c and c["sending"] and c["sent"] else "0") if m["track_sent"] else "")
            row.append(("1" if c and c["received"] else "0") if m["track_received"] else "")
        rows.append(row)
    return rows


def people_rows(conn) -> list[list]:
    previous: dict[int, list[str]] = {}
    for r in conn.execute("SELECT member_id, surname FROM name_history WHERE deleted_at IS NULL ORDER BY id"):
        if r["surname"]:
            previous.setdefault(r["member_id"], []).append(r["surname"])
    rows = []
    for h in repo.all_households(conn):
        for m in h["members"]:
            bday = ""
            if m["bday_day"] and m["bday_month"]:
                bday = f"{m['bday_day']} {MONTH_NAMES[m['bday_month']]}"
            rows.append([h["display_name"], h["label_name"], m["title"] or "", m["first_name"] or "",
                         m["surname"] or "", "Pet" + (f" ({m['species']})" if m.get("species") else "")
                         if m["kind"] == "pet" else "Person", status_text(m),
                         bday, m["bday_year"] or "", repo.GREETINGS.get(m["greeting"], "") if m["kind"] == "person" else "",
                         m.get("bday_gift") or "", m.get("xmas_gift") or "", repo.relation_text(m),
                         ", ".join(dict.fromkeys(previous.get(m["id"], []))), m["notes"] or ""])
    return rows


def birthday_rows(conn) -> list[list]:
    """Everyone with a birthday, in the same layout as the birthdays CSV import."""
    rows = []
    for h in repo.all_households(conn):
        for m in h["members"]:
            if m["kind"] != "person" or not m["bday_day"] or m["status"] == "deceased":
                continue
            name = " ".join(p for p in (m["first_name"], m["surname"]) if p)
            rows.append([name, m["bday_day"], m["bday_month"], m["bday_year"] or "",
                         "" if m["lead_days"] is None else m["lead_days"], m["greeting"], h["display_name"]])
    return rows


def _csv(header: list[str], rows: list[list]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    for r in rows:
        w.writerow([_safe_cell(v) for v in r])
    return buf.getvalue()


def to_csv(conn) -> str:
    return _csv(household_header(conn), household_rows(conn))


def people_csv(conn) -> str:
    return _csv(PEOPLE_COLUMNS, people_rows(conn))


def birthdays_csv(conn) -> str:
    return _csv(BIRTHDAY_COLUMNS, birthday_rows(conn))


def _sheet(ws, header: list[str], rows: list[list]) -> None:
    ws.append(header)
    for r in rows:
        ws.append(r)
        # Store every text value as a plain string cell, so "=..." is never saved as a formula.
        # Unlike CSV this needs no visible apostrophe, so phone numbers like "+44 ..." stay as typed.
        for cell in ws[ws.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = "s"
    ws.freeze_panes = "A2"


def to_xlsx(conn) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Addresses"
    _sheet(ws, household_header(conn), household_rows(conn))
    _sheet(wb.create_sheet("People"), PEOPLE_COLUMNS, people_rows(conn))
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
