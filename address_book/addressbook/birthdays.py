"""Upcoming birthdays with ages and post-by dates."""
from __future__ import annotations

from datetime import date

from . import posting, repo


def next_occurrence(day: int, month: int, today: date) -> date:
    for year in (today.year, today.year + 1, today.year + 2):
        try:
            d = date(year, month, day)
        except ValueError:  # 29 February in a non-leap year -> 28th
            d = date(year, month, 28)
        if d >= today:
            return d
    raise ValueError("unreachable")


def ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def upcoming(conn, today: date, days: int, settings: dict) -> list[dict]:
    hh = {h["id"]: h for h in repo.all_households(conn)}
    out = []
    for m in conn.execute("SELECT * FROM members WHERE deleted_at IS NULL AND status='current'"
                          " AND bday_day IS NOT NULL AND bday_month IS NOT NULL"):
        m = dict(m)
        h = hh.get(m["household_id"])
        if h is None or h["archived"]:
            continue
        nxt = next_occurrence(m["bday_day"], m["bday_month"], today)
        until = (nxt - today).days
        if until > days:
            continue
        addr = h["address"] or {}
        item = {
            "member": m, "household": h, "date": nxt, "days": until,
            "turning": (nxt.year - m["bday_year"]) if m["bday_year"] else None,
            "can_label": m["greeting"] in ("post", "hand") and repo.has_address(addr),
            "post_by": None,
        }
        if m["greeting"] == "post" and repo.has_address(addr):
            item["post_by"] = posting.post_by(nxt, addr.get("country", ""), settings)
        out.append(item)
    out.sort(key=lambda i: (i["days"], i["member"]["first_name"]))
    return out


def by_month(conn) -> list[tuple[int, list[dict]]]:
    hh = {h["id"]: h for h in repo.all_households(conn)}
    months: dict[int, list] = {i: [] for i in range(1, 13)}
    for m in conn.execute("SELECT * FROM members WHERE deleted_at IS NULL AND bday_month IS NOT NULL"
                          " ORDER BY bday_month, bday_day"):
        m = dict(m)
        h = hh.get(m["household_id"])
        if h is None:
            continue
        months[m["bday_month"]].append({"member": m, "household": h})
    return list(months.items())
