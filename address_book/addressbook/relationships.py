"""Marriages, civil partnerships and couples; name changes that go with them."""
from __future__ import annotations

from datetime import date

from . import audit, repo

KINDS = {"married": "Married", "civil": "Civil partnership", "partners": "Partners"}
PARTNER_WORD = {"married": "married to", "civil": "civil partner of", "partners": "partner of"}
END_REASONS = {
    "married": {"divorced": "Divorced", "separated": "Separated"},
    "civil": {"dissolved": "Dissolved", "separated": "Separated"},
    "partners": {"separated": "Separated"},
}
END_WORD = {"divorced": "divorced", "dissolved": "dissolved", "separated": "separated"}
REASON_WORD = {"married": "marriage", "civil": "civil partnership", "partners": "moving in together",
               "divorced": "divorce", "dissolved": "dissolution", "separated": "separation"}


MONTH_NAMES = ["", "January", "February", "March", "April", "May", "June", "July", "August",
               "September", "October", "November", "December"]


def date_text(day, month, year) -> str:
    parts = []
    valid_month = isinstance(month, int) and 1 <= month <= 12
    if day and valid_month:
        parts.append(f"{day} {MONTH_NAMES[month]}")
    elif valid_month:
        parts.append(MONTH_NAMES[month])
    if year:
        parts.append(str(year))
    return " ".join(parts)


def _member(conn, mid: int) -> dict:
    m = repo.get_member(conn, mid)
    if m is None or m["deleted_at"]:
        raise ValueError("No such person")
    return m


def partnerships_of(conn, member_id: int) -> list[dict]:
    """This person's partnerships, newest first, each with the partner and their household."""
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM partnerships WHERE deleted_at IS NULL AND (member_a=? OR member_b=?)"
        " ORDER BY COALESCE(end_year, 9999) DESC, COALESCE(start_year, 0) DESC, id DESC", (member_id, member_id))]
    for p in rows:
        other = p["member_b"] if p["member_a"] == member_id else p["member_a"]
        p["partner"] = repo.get_member(conn, other)
        p["partner_household"] = repo.get_household(conn, p["partner"]["household_id"]) if p["partner"] else None
        p["active"] = not p["end_reason"]
        p["since"] = date_text(p["start_day"], p["start_month"], p["start_year"])
        p["until"] = date_text(p["end_day"], p["end_month"], p["end_year"])
        p["kind_text"] = KINDS.get(p["kind"], p["kind"])
    return rows


def active_partners(conn) -> dict[int, dict]:
    """member id -> {"partner_id", "kind"} for every current partnership (for lists)."""
    out = {}
    for r in conn.execute("SELECT * FROM partnerships WHERE deleted_at IS NULL AND end_reason=''"):
        out[r["member_a"]] = {"partner_id": r["member_b"], "kind": r["kind"]}
        out[r["member_b"]] = {"partner_id": r["member_a"], "kind": r["kind"]}
    return out


def previous_names(conn, member_id: int) -> list[dict]:
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM name_history WHERE member_id=? AND deleted_at IS NULL"
        " ORDER BY COALESCE(until_year, 0) DESC, id DESC", (member_id,))]
    for r in rows:
        r["until"] = date_text(r["until_day"], r["until_month"], r["until_year"])
        r["reason_text"] = REASON_WORD.get(r["reason"], r["reason"])
    return rows


def all_previous_surnames(conn) -> dict[int, list[str]]:
    out: dict[int, list[str]] = {}
    for r in conn.execute("SELECT member_id, surname FROM name_history WHERE deleted_at IS NULL AND surname != ''"):
        out.setdefault(r["member_id"], []).append(r["surname"])
    return out


def maiden_name(conn, member_id: int, current_surname: str) -> str:
    """The surname before their first name change, if it differs from now ('née Smith')."""
    row = conn.execute("SELECT surname FROM name_history WHERE member_id=? AND deleted_at IS NULL"
                       " ORDER BY COALESCE(until_year, 0), id LIMIT 1", (member_id,)).fetchone()
    return row["surname"] if row and row["surname"] and row["surname"] != current_surname else ""


def change_name(conn, batch: int, m: dict, title: str | None, surname: str | None, when: tuple,
                reason: str, partnership_id: int | None) -> bool:
    """Change someone's title and/or surname, keeping the old name. Returns True if anything changed."""
    changes = {}
    if title is not None and title.strip() != (m["title"] or ""):
        changes["title"] = title.strip()
    if surname is not None and surname.strip() and surname.strip() != (m["surname"] or ""):
        changes["surname"] = surname.strip()
    if not changes:
        return False
    if "surname" in changes:  # a title change alone (Miss -> Mrs) isn't a new name worth listing
        day, month, year = when
        audit.insert(conn, batch, "name_history", {
            "member_id": m["id"], "title": m["title"] or "", "first_name": m["first_name"],
            "surname": m["surname"] or "", "until_day": day, "until_month": month, "until_year": year,
            "reason": reason, "partnership_id": partnership_id})
    audit.update(conn, batch, "members", m["id"], changes)
    return True


def surname_choice(choice: str, own: str, other: str, custom: str) -> str:
    """keep / take / double / double_rev / custom -> the surname to use."""
    own, other = (own or "").strip(), (other or "").strip()
    if choice == "take" and other:
        return other
    if choice == "double" and own and other:
        return f"{own}-{other}"
    if choice == "double_rev" and own and other:
        return f"{other}-{own}"
    if choice == "custom" and custom.strip():
        return custom.strip()
    return own


def _note(conn, batch: int, hid: int, line: str) -> None:
    h = repo.get_household(conn, hid)
    if h:
        audit.update(conn, batch, "households", hid, {"notes": repo._append_note(h["notes"], line)})


def _maybe_archive(conn, batch: int, hid: int) -> bool:
    """Archive a household nobody lives in any more (so it isn't sent a card)."""
    h = repo.get_household(conn, hid)
    if h and not h["archived"] and not any(m["kind"] == "person" and m["status"] == "current" for m in h["members"]):
        audit.update(conn, batch, "households", hid, {"archived": 1})
        return True
    return False


def record(conn, batch: int, a_id: int, partner: dict, kind: str, start: tuple, anniversary: bool,
           names: dict, living: str, new_household: dict | None = None, address: dict | None = None,
           archive_empty: bool = True) -> dict:
    """Record a marriage, civil partnership or couple.

    partner: {"id": member id} for someone already in the address book, or
             {"first_name", "surname", "title"} for someone new.
    names:   {"a": {"title", "surname"}, "b": {...}} new names (None to leave alone).
    living:  "stay" (leave everyone where they are), "with_a" (partner moves to A's household),
             "with_b" (A moves to the partner's), or "new" (a new household for both).
    Returns {"partnership_id", "household_id" (where to go next), "archived": [ids]}.
    """
    a = _member(conn, a_id)
    on = date.today().isoformat()
    created_partner = False
    if partner.get("id"):
        b = _member(conn, int(partner["id"]))
        if b["id"] == a["id"]:
            raise ValueError("Pick someone else")
    else:
        b = None
        created_partner = True
        if living not in ("with_a", "new"):
            living = "with_a"  # someone new joins this household unless they're setting up a new one
    old_a, old_b = a["household_id"], (b["household_id"] if b else None)

    target = {"stay": old_a, "with_a": old_a, "with_b": old_b, "new": None}.get(living, old_a)
    if living == "new":
        fields = dict(new_household or {})
        target = repo.create_household(conn, batch, fields, address)
    if created_partner:
        new_id = repo.create_member(conn, batch, target or old_a, {
            "kind": "person", "title": partner.get("title", ""), "first_name": partner["first_name"].strip(),
            "surname": (partner.get("surname") or "").strip(), "status": "current"})
        b = _member(conn, new_id)
        old_b = None

    pid = audit.insert(conn, batch, "partnerships", {
        "member_a": a["id"], "member_b": b["id"], "kind": kind,
        "start_day": start[0], "start_month": start[1], "start_year": start[2],
        "anniversary": int(bool(anniversary))})

    for key, m in (("a", a), ("b", b)):
        n = names.get(key) or {}
        change_name(conn, batch, _member(conn, m["id"]), n.get("title"), n.get("surname"), start, kind, pid)

    archived = []
    movers = []
    if living == "with_a" and b["household_id"] != old_a:
        movers = [b]
    elif living == "with_b" and old_b and a["household_id"] != old_b:
        movers = [a]
    elif living == "new":
        movers = [m for m in (a, b) if m["household_id"] != target]
    for m in movers:
        left = m["household_id"]
        repo.move_member(conn, batch, m["id"], target)
        partner_name = (b if m["id"] == a["id"] else a)["first_name"]
        _note(conn, batch, left, f"{on}: {m['first_name']} moved in with {partner_name}.")
        if archive_empty and _maybe_archive(conn, batch, left):
            archived.append(left)
    return {"partnership_id": pid, "household_id": target or old_a, "archived": archived}


def end(conn, batch: int, pid: int, reason: str, when: tuple, names: dict[int, dict]) -> None:
    """Record a divorce, dissolution or separation; optionally change names (e.g. back)."""
    p = conn.execute("SELECT * FROM partnerships WHERE id=?", (pid,)).fetchone()
    if p is None or p["deleted_at"]:
        raise ValueError("No such partnership")
    audit.update(conn, batch, "partnerships", pid, {
        "end_reason": reason, "end_day": when[0], "end_month": when[1], "end_year": when[2]})
    for mid in (p["member_a"], p["member_b"]):
        n = names.get(mid) or {}
        m = repo.get_member(conn, mid)
        if m and not m["deleted_at"]:
            change_name(conn, batch, m, n.get("title"), n.get("surname"), when, reason, pid)


def name_before(conn, member_id: int, pid: int) -> dict | None:
    """The name someone had before this partnership changed it (to offer going back)."""
    row = conn.execute("SELECT * FROM name_history WHERE member_id=? AND partnership_id=? AND deleted_at IS NULL"
                       " ORDER BY id LIMIT 1", (member_id, pid)).fetchone()
    return dict(row) if row else None


def upcoming_anniversaries(conn, today: date, days: int) -> list[dict]:
    """Anniversaries of current partnerships with a known day and month."""
    from .birthdays import next_occurrence
    out = []
    for p in conn.execute("SELECT * FROM partnerships WHERE deleted_at IS NULL AND end_reason='' AND anniversary=1"
                          " AND start_day IS NOT NULL AND start_month IS NOT NULL"):
        a, b = repo.get_member(conn, p["member_a"]), repo.get_member(conn, p["member_b"])
        if not a or not b or a["deleted_at"] or b["deleted_at"]:
            continue
        if "deceased" in (a["status"], b["status"]):
            continue
        try:
            nxt = next_occurrence(p["start_day"], p["start_month"], today)
        except ValueError:
            continue
        until = (nxt - today).days
        if until > days:
            continue
        h = repo.get_household(conn, a["household_id"])
        if h is None or h["archived"]:
            continue
        together = a["household_id"] == b["household_id"]
        out.append({"partnership": dict(p), "a": a, "b": b, "household": h, "together": together,
                    "date": nxt, "days": until, "years": (nxt.year - p["start_year"]) if p["start_year"] else None,
                    "kind_text": KINDS.get(p["kind"], ""),
                    "can_label": together and repo.has_address(h["address"])})
    out.sort(key=lambda i: i["days"])
    return out


def member_extras(conn, members: list[dict]) -> dict[int, dict]:
    """Partner and earlier surname for each person, for the Who lives here list."""
    active = active_partners(conn)
    out: dict[int, dict] = {}
    for m in members:
        if m["kind"] != "person":
            continue
        e: dict = {}
        link = active.get(m["id"])
        if link:
            p = repo.get_member(conn, link["partner_id"])
            if p and not p["deleted_at"]:
                e.update(partner=p, kind=link["kind"], word=PARTNER_WORD.get(link["kind"], link["kind"]),
                         partner_here=p["household_id"] == m["household_id"])
        before = maiden_name(conn, m["id"], m["surname"])
        if before:
            e["before"] = before
            e["before_word"] = "formerly" if (m["title"] or "").lower() in ("mr", "master") else "née"
        if e:
            out[m["id"]] = e
    return out
