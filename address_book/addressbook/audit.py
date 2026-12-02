"""Audit log and undo.

Every change to an audited table goes through insert/update/soft_delete/restore
so that it is recorded as a revision inside a batch. A batch groups the
changes made by one action (an edit, an import, a bulk tick-off) and records
which Home Assistant user made it. Undo works on a single revision or on a
whole batch, and is itself recorded as a new batch.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass

from .db import now_iso

AUDITED = {"households", "addresses", "members", "mailings", "mailing_recipients", "quality_acks",
           "partnerships", "name_history", "birthday_cards"}


@dataclass
class User:
    id: str = ""
    name: str = ""
    display: str = "Local user"


SYSTEM = User(id="system", name="system", display="System")


class UndoConflict(Exception):
    def __init__(self, conflicts: list[str]):
        super().__init__("; ".join(conflicts))
        self.conflicts = conflicts


def start_batch(conn: sqlite3.Connection, user: User, label: str) -> int:
    cur = conn.execute(
        "INSERT INTO batches(ts, label, user_id, user_name, user_display) VALUES(?,?,?,?,?)",
        (now_iso(), label, user.id, user.name, user.display),
    )
    return cur.lastrowid


def discard_if_empty(conn: sqlite3.Connection, batch_id: int) -> bool:
    """Remove a batch that ended up recording no changes. Returns True if it was empty."""
    if conn.execute("SELECT 1 FROM revisions WHERE batch_id=? LIMIT 1", (batch_id,)).fetchone():
        return False
    conn.execute("DELETE FROM batches WHERE id=?", (batch_id,))
    return True


def _check(table: str) -> None:
    if table not in AUDITED:
        raise ValueError(f"{table} is not an audited table")


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    _check(table)
    return {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}


def _check_columns(conn: sqlite3.Connection, table: str, cols, allow_id: bool = False) -> None:
    valid = _table_columns(conn, table)
    if not allow_id:
        valid = valid - {"id"}
    bad = [c for c in cols if c not in valid]
    if bad:
        raise ValueError(f"Invalid column(s) for {table}: {', '.join(bad)}")


def _row(conn, table, entity_id) -> dict | None:
    _check(table)
    row = conn.execute(f"SELECT * FROM {table} WHERE id=?", (entity_id,)).fetchone()
    return dict(row) if row else None


def _household_of(table: str, row: dict | None, conn: sqlite3.Connection | None = None) -> int | None:
    if not row:
        return None
    if table == "households":
        return row["id"]
    member = row.get("member_id") if table in ("name_history", "birthday_cards") else row.get("member_a") if table == "partnerships" else None
    if member and conn is not None:
        found = conn.execute("SELECT household_id FROM members WHERE id=?", (member,)).fetchone()
        return found[0] if found else None
    return row.get("household_id")


def _record(conn, batch_id, action, table, entity_id, before, after, household_id):
    conn.execute(
        "INSERT INTO revisions(batch_id, ts, action, entity, entity_id, before, after, household_id)"
        " VALUES(?,?,?,?,?,?,?,?)",
        (
            batch_id,
            now_iso(),
            action,
            table,
            entity_id,
            json.dumps(before) if before is not None else None,
            json.dumps(after) if after is not None else None,
            household_id,
        ),
    )


def insert(conn: sqlite3.Connection, batch_id: int, table: str, values: dict) -> int:
    _check(table)
    values = dict(values)
    values.setdefault("created_at", now_iso())
    _check_columns(conn, table, values.keys(), allow_id=True)
    cols = ", ".join(values)
    marks = ", ".join("?" for _ in values)
    cur = conn.execute(f"INSERT INTO {table}({cols}) VALUES({marks})", tuple(values.values()))
    new_id = cur.lastrowid
    row = _row(conn, table, new_id)
    _record(conn, batch_id, "create", table, new_id, None, row, _household_of(table, row, conn))
    return new_id


def update(conn: sqlite3.Connection, batch_id: int, table: str, entity_id: int, changes: dict,
           action: str = "update") -> dict:
    """Apply changes; returns the fields that actually changed."""
    _check(table)
    _check_columns(conn, table, changes.keys())
    current = _row(conn, table, entity_id)
    if current is None:
        raise KeyError(f"{table} {entity_id} not found")
    diff = {k: v for k, v in changes.items() if current.get(k) != v}
    if not diff:
        return {}
    sets = ", ".join(f"{k}=?" for k in diff)
    conn.execute(f"UPDATE {table} SET {sets} WHERE id=?", (*diff.values(), entity_id))
    before = {k: current.get(k) for k in diff}
    _record(conn, batch_id, action, table, entity_id, before, diff, _household_of(table, current, conn))
    return diff


def soft_delete(conn: sqlite3.Connection, batch_id: int, table: str, entity_id: int) -> bool:
    current = _row(conn, table, entity_id)
    if current is None or current["deleted_at"]:
        return False
    update(conn, batch_id, table, entity_id, {"deleted_at": now_iso()}, action="delete")
    return True


def restore(conn: sqlite3.Connection, batch_id: int, table: str, entity_id: int) -> bool:
    current = _row(conn, table, entity_id)
    if current is None or not current["deleted_at"]:
        return False
    update(conn, batch_id, table, entity_id, {"deleted_at": None}, action="restore")
    return True


# -------------------------------------------------------------------- undo
def _plan(conn, rev: dict, force: bool, state: dict[tuple[str, int], dict | None] | None = None) -> tuple[list[tuple], list[str]]:
    """Work out the steps needed to reverse one revision, and any conflicts."""
    table, entity_id = rev["entity"], rev["entity_id"]
    _check(table)
    key = (table, entity_id)
    if state is not None and key in state:
        current = state[key]
    else:
        current = _row(conn, table, entity_id)
        if state is not None:
            state[key] = current
    if current is None:
        return [], [f"{table} #{entity_id} no longer exists"]
    action = rev["action"]
    if action == "create":
        if not current["deleted_at"]:
            if state is not None:
                state[key] = {**current, "deleted_at": "<deleted>"}
            return [("delete", table, entity_id)], []
        return [], []
    if action == "delete":
        if current["deleted_at"]:
            if state is not None:
                state[key] = {**current, "deleted_at": None}
            return [("restore", table, entity_id)], []
        return [], []
    if action == "restore":
        if not current["deleted_at"]:
            if state is not None:
                state[key] = {**current, "deleted_at": "<deleted>"}
            return [("delete", table, entity_id)], []
        return [], []
    before = json.loads(rev["before"] or "{}")
    after = json.loads(rev["after"] or "{}")
    _check_columns(conn, table, after.keys())
    revert, conflicts = {}, []
    for field, new_value in after.items():
        if current.get(field) == new_value or force:
            revert[field] = before.get(field)
        elif current.get(field) != before.get(field):
            conflicts.append(f"'{field}' has been changed again since")
    if revert and state is not None:
        state[key] = {**current, **revert}
    return ([("update", table, entity_id, revert)] if revert else []), conflicts


def _apply(conn, batch_id, steps):
    for step in steps:
        if step[0] == "delete":
            soft_delete(conn, batch_id, step[1], step[2])
        elif step[0] == "restore":
            restore(conn, batch_id, step[1], step[2])
        else:
            update(conn, batch_id, step[1], step[2], step[3])


def undo_revisions(conn, user: User, revisions: list[dict], label: str, force: bool = False) -> int:
    steps, conflicts = [], []
    state: dict[tuple[str, int], dict | None] = {}
    for rev in sorted(revisions, key=lambda r: r["id"], reverse=True):
        s, c = _plan(conn, rev, force, state)
        steps.extend(s)
        conflicts.extend(c)
    if conflicts and not force:
        raise UndoConflict(conflicts)
    new_batch = start_batch(conn, user, label)
    _apply(conn, new_batch, steps)
    ids = [r["id"] for r in revisions]
    if ids:
        conn.execute(
            f"UPDATE revisions SET undone_by=? WHERE id IN ({','.join('?' for _ in ids)})",
            (new_batch, *ids),
        )
    return new_batch


def undo_batch(conn, user: User, batch_id: int, force: bool = False) -> int:
    batch = conn.execute("SELECT * FROM batches WHERE id=?", (batch_id,)).fetchone()
    if batch is None:
        raise KeyError("batch not found")
    if batch["undone_by"]:
        raise UndoConflict(["This change has already been undone"])
    revs = [dict(r) for r in conn.execute(
        "SELECT * FROM revisions WHERE batch_id=? AND undone_by IS NULL", (batch_id,))]
    if not revs:
        raise UndoConflict(["This change has already been undone"])
    new_batch = undo_revisions(conn, user, revs, f"Undo: {batch['label']}", force)
    conn.execute("UPDATE batches SET undone_by=? WHERE id=?", (new_batch, batch_id))
    return new_batch


def undo_revision(conn, user: User, revision_id: int, force: bool = False) -> int:
    rev = conn.execute("SELECT r.*, b.label FROM revisions r JOIN batches b ON b.id=r.batch_id"
                       " WHERE r.id=?", (revision_id,)).fetchone()
    if rev is None:
        raise KeyError("revision not found")
    if rev["undone_by"]:
        raise UndoConflict(["This change has already been undone"])
    return undo_revisions(conn, user, [dict(rev)], f"Undo: {rev['label']}", force)
