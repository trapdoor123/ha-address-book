"""Upcoming birthdays with ages and post-by dates."""
from __future__ import annotations

from datetime import date

from . import audit, posting, repo


def next_occurrence(day: int, month: int, today: date) -> date:
    if not (isinstance(month, int) and 1 <= month <= 12 and isinstance(day, int) and 1 <= day <= 31):
        raise ValueError(f"Invalid day/month: {day}/{month}")
    for year in (today.year, today.year + 1, today.year + 2):
        try:
            d = date(year, month, day)
        except ValueError:
            if month == 2 and day == 29:  # 29 February in a non-leap year -> 28th
                d = date(year, 2, 28)
            else:
                raise
        if d >= today:
            return d
    raise ValueError("unreachable")


def ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


SOON_DAYS = 5


def upcoming(conn, today: date, days: int, settings: dict) -> list[dict]:
    hh = {h["id"]: h for h in repo.all_households(conn)}
    out = []
    for m in conn.execute("SELECT * FROM members WHERE deleted_at IS NULL AND status='current'"
                          " AND bday_day IS NOT NULL AND bday_month IS NOT NULL"):
        m = dict(m)
        h = hh.get(m["household_id"])
        if h is None or h["archived"]:
            continue
        try:
            nxt = next_occurrence(m["bday_day"], m["bday_month"], today)
        except ValueError:
            continue
        until = (nxt - today).days
        if until > days:
            continue
        addr = h["address"] or {}
        item = {
            "member": m, "household": h, "date": nxt, "days": until,
            "turning": (nxt.year - m["bday_year"]) if m["bday_year"] else None,
            "can_label": m["greeting"] in ("post", "hand", "gift") and repo.has_address(addr),
            "post_by": None,
        }
        if m["greeting"] in ("post", "gift") and repo.has_address(addr):  # a gift usually goes in the post too
            item["post_by"] = posting.post_by(nxt, addr.get("country", ""), settings)
        out.append(item)
    sent = card_sent_set(conn)
    for i in out:
        i["card"] = i["member"]["greeting"] in ("post", "hand", "gift")
        i["sent"] = (i["member"]["id"], i["date"].year) in sent
        # Red once the card should already have gone; amber when it's due within SOON_DAYS.
        deadline = i["post_by"] or i["date"]
        i["urgency"] = ""
        if i["card"] and not i["sent"]:
            left = (deadline - today).days
            i["urgency"] = "overdue" if left < 0 else "soon" if left <= SOON_DAYS else ""
    out.sort(key=lambda i: (i["days"], i["member"]["first_name"]))
    return out


def card_sent_set(conn) -> set[tuple[int, int]]:
    """(member id, year) for every birthday card marked as sent."""
    return {(r["member_id"], r["year"]) for r in conn.execute(
        "SELECT member_id, year FROM birthday_cards WHERE deleted_at IS NULL")}


def toggle_card_sent(conn, batch: int, member_id: int, year: int) -> bool:
    """Mark this year's birthday card as sent, or not. Returns the new state."""
    row = conn.execute("SELECT id FROM birthday_cards WHERE member_id=? AND year=? AND deleted_at IS NULL",
                       (member_id, year)).fetchone()
    if row:
        audit.soft_delete(conn, batch, "birthday_cards", row["id"])
        return False
    audit.insert(conn, batch, "birthday_cards", {"member_id": member_id, "year": year})
    return True


def by_month(conn) -> list[tuple[int, list[dict]]]:
    hh = {h["id"]: h for h in repo.all_households(conn)}
    months: dict[int, list] = {i: [] for i in range(1, 13)}
    for m in conn.execute("SELECT * FROM members WHERE deleted_at IS NULL AND bday_month IS NOT NULL"
                          " ORDER BY bday_month, bday_day"):
        m = dict(m)
        h = hh.get(m["household_id"])
        if h is None or m["bday_month"] not in months:
            continue
        months[m["bday_month"]].append({"member": m, "household": h})
    return list(months.items())


_MISSING_WHERE = (" FROM members m JOIN households h ON h.id=m.household_id"
                  " WHERE m.deleted_at IS NULL AND h.deleted_at IS NULL AND h.archived=0"
                  " AND m.kind='person' AND m.status='current' AND (m.bday_day IS NULL OR m.bday_month IS NULL)")


def missing_count(conn) -> int:
    """People living in a (not archived) household whose birthday isn't known."""
    return conn.execute("SELECT COUNT(*)" + _MISSING_WHERE).fetchone()[0]


def missing(conn) -> list[dict]:
    """Those people, grouped by household, households in name order."""
    groups: dict[int, dict] = {}
    for row in conn.execute("SELECT m.*, h.display_name AS h_display_name, h.label_name AS h_label_name"
                            + _MISSING_WHERE + " ORDER BY lower(h.display_name), h.id, m.sort_order, m.id"):
        row = dict(row)
        g = groups.setdefault(row["household_id"], {"id": row["household_id"], "display_name": row["h_display_name"],
                                                    "label_name": row["h_label_name"], "members": []})
        g["members"].append(row)
    return list(groups.values())
