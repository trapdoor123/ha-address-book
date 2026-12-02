"""Turn audit revisions into readable sentences."""
from __future__ import annotations

import json

from . import audit, repo

FIELD_LABELS = {
    "display_name": "name", "label_name": "envelope name", "surname": "surname", "phone": "phone",
    "email": "email", "tags": "tags", "notes": "notes", "xmas_on_list": "Christmas list",
    "xmas_method": "Christmas delivery", "archived": "archived", "line1": "address line 1",
    "line2": "address line 2", "line3": "address line 3", "line4": "address line 4",
    "town": "town", "county": "county", "postcode": "postcode", "country": "country",
    "title": "title", "first_name": "first name", "species": "species", "status": "status",
    "bday_day": "birthday day", "bday_month": "birthday month", "bday_year": "birth year",
    "greeting": "birthday greeting", "remind": "reminders", "lead_days": "days' notice",
    "kind": "type", "sending": "sending", "method": "delivery", "written": "written",
    "sent": "sent", "received": "received", "label_printed": "label printed",
    "start_day": "start day", "start_month": "start month", "start_year": "start year",
    "end_day": "end day", "end_month": "end month", "end_year": "end year", "end_reason": "ended",
    "anniversary": "anniversary shown",
}
SKIP = {"created_at", "sort_order", "deleted_at", "valid_from", "household_id", "mailing_id", "member_id",
        "member_a", "member_b", "partnership_id"}


def _fmt(field: str, value) -> str:
    if value in (None, ""):
        return "blank"
    if field in ("xmas_on_list", "archived", "remind", "sending", "written", "sent", "received",
                 "label_printed"):
        return "yes" if value else "no"
    if field == "status":
        return repo.STATUSES.get(value, value)
    if field == "greeting":
        return repo.GREETINGS.get(value, value)
    return str(value)


class Describer:
    def __init__(self, conn):
        self.conn = conn
        self._cache: dict[tuple, dict | None] = {}

    def _get(self, table, entity_id):
        if table not in audit.AUDITED:
            return None
        key = (table, entity_id)
        if key not in self._cache:
            row = self.conn.execute(f"SELECT * FROM {table} WHERE id=?", (entity_id,)).fetchone()
            self._cache[key] = dict(row) if row else None
        return self._cache[key]

    def subject(self, rev) -> str:
        row = self._get(rev["entity"], rev["entity_id"]) or json.loads(rev["after"] or "{}")
        if rev["entity"] == "households":
            return row.get("display_name") or "household"
        if rev["entity"] == "members":
            return repo.member_name(row) or "member"
        if rev["entity"] in ("addresses", "quality_acks"):
            h = self._get("households", row.get("household_id"))
            return h["display_name"] if h else "address"
        if rev["entity"] == "partnerships":
            a, b = self._get("members", row.get("member_a")), self._get("members", row.get("member_b"))
            return f"{a['first_name'] if a else '?'} & {b['first_name'] if b else '?'}"
        if rev["entity"] == "birthday_cards":
            m = self._get("members", row.get("member_id"))
            return repo.member_name(m) if m else "someone"
        if rev["entity"] == "name_history":
            m = self._get("members", row.get("member_id"))
            return repo.member_name(m) if m else "someone"
        if rev["entity"] == "mailings":
            return row.get("name", "mailing")
        if rev["entity"] == "mailing_recipients":
            h = self._get("households", row.get("household_id"))
            m = self._get("mailings", row.get("mailing_id"))
            return f"{m['name'] if m else 'Mailing'}: {h['display_name'] if h else 'household'}"
        return rev["entity"]

    def describe(self, rev) -> str:
        entity, action = rev["entity"], rev["action"]
        subject = self.subject(rev)
        after = json.loads(rev["after"] or "{}")
        before = json.loads(rev["before"] or "{}")
        if entity == "quality_acks":
            label = after.get("label") or (self._get("quality_acks", rev["entity_id"]) or {}).get("label", "a warning")
            if action in ("create", "update", "restore"):
                return f"{subject}: “{label}” marked as fine"
            return f"{subject}: “{label}” turned back on"
        if entity == "partnerships":
            from .relationships import END_WORD, KINDS
            if action == "create":
                return f"Recorded {subject}: {KINDS.get(after.get('kind'), '').lower()}"
            if action == "update" and after.get("end_reason"):
                return f"{subject}: {END_WORD.get(after['end_reason'], after['end_reason'])}"
            if action == "delete":
                return f"Removed the record of {subject} as a couple"
        if entity == "birthday_cards":
            year = after.get("year") or (before or {}).get("year") or ""
            return f"{subject}: birthday card {'sent' if action == 'create' else 'not sent after all'} ({year})"
        if entity == "name_history" and action == "create":
            old_name = " ".join(x for x in (after.get("title"), after.get("first_name"), after.get("surname")) if x)
            return f"{subject}: previous name kept ({old_name})"
        if action == "create":
            if entity == "addresses":
                return f"Added address for {subject}: {repo.one_line_address(after)}"
            if entity == "mailing_recipients":
                return f"Added to {subject}"
            noun = {"households": "household", "members": "", "mailings": ""}.get(entity, "")
            return f"Added {noun + ' ' if noun else ''}{subject}"
        if action == "delete":
            return f"Moved {subject} to the Bin" if entity != "mailing_recipients" else f"Removed {subject}"
        if action == "restore":
            return f"Restored {subject}"
        if entity == "addresses" and "valid_to" in after:
            if after["valid_to"]:
                return f"{subject} moved house (old address kept)"
            return f"{subject}: address made current again"
        changes = []
        if entity == "members" and after.get("household_id"):
            h = self._get("households", after["household_id"])
            changes.append(f"moved to {h['label_name'] or h['display_name'] if h else 'another household'}")
        for field, value in after.items():
            if field in SKIP:
                continue
            changes.append(f"{FIELD_LABELS.get(field, field)} {_fmt(field, before.get(field))} → {_fmt(field, value)}")
        return f"{subject}: " + "; ".join(changes) if changes else f"Updated {subject}"


def batch_rows(conn, batches: list[dict]) -> list[dict]:
    d = Describer(conn)
    out = []
    for b in batches:
        revs = [dict(r) for r in conn.execute("SELECT * FROM revisions WHERE batch_id=? ORDER BY id", (b["id"],))]
        lines = [d.describe(r) for r in revs]
        out.append({**b, "lines": lines[:8], "more": max(0, len(lines) - 8), "count": len(revs),
                    "undoable": not b["undone_by"] and any(not r["undone_by"] for r in revs)})
    return out


def household_revisions(conn, household_id: int, limit: int = 25) -> list[dict]:
    d = Describer(conn)
    rows = [dict(r) for r in conn.execute(
        "SELECT r.*, b.user_display, b.label AS batch_label, b.undone_by AS batch_undone"
        " FROM revisions r JOIN batches b ON b.id=r.batch_id WHERE r.household_id=?"
        " ORDER BY r.id DESC LIMIT ?", (household_id, limit))]
    for r in rows:
        r["text"] = d.describe(r)
    return rows
