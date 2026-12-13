"""Christmas card seasons (a built-in kind of mailing)."""
from __future__ import annotations

import re
from datetime import date

from . import audit, posting, repo
from .textutil import country_region, greeting_names


def get_season(conn, year: int) -> dict | None:
    row = conn.execute("SELECT * FROM mailings WHERE kind='christmas' AND year=? AND deleted_at IS NULL"
                       " ORDER BY id LIMIT 1", (year,)).fetchone()
    return dict(row) if row else None


def seasons(conn) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT m.*, (SELECT COUNT(*) FROM mailing_recipients r WHERE r.mailing_id=m.id"
        " AND r.deleted_at IS NULL AND r.sending=1) AS sending_count,"
        " (SELECT COUNT(*) FROM mailing_recipients r WHERE r.mailing_id=m.id"
        " AND r.deleted_at IS NULL AND r.received=1) AS received_count"
        " FROM mailings m WHERE m.kind='christmas' AND m.deleted_at IS NULL ORDER BY m.year DESC")]


def ensure_season(conn, batch: int, year: int, track_sent: bool = True, track_received: bool = True) -> int:
    s = get_season(conn, year)
    if s:
        return s["id"]
    return audit.insert(conn, batch, "mailings", {
        "name": f"Christmas {year}", "kind": "christmas", "year": year,
        "track_sent": int(track_sent), "track_received": int(track_received),
        "reply_label": "Card received"})


def start_season(conn, batch: int, year: int) -> int:
    mid = ensure_season(conn, batch, year)
    existing = {r["household_id"] for r in conn.execute(
        "SELECT household_id FROM mailing_recipients WHERE mailing_id=? AND deleted_at IS NULL", (mid,))}
    for h in conn.execute("SELECT * FROM households WHERE deleted_at IS NULL AND archived=0 AND xmas_on_list=1"):
        if h["id"] in existing:
            continue
        audit.insert(conn, batch, "mailing_recipients", {
            "mailing_id": mid, "household_id": h["id"], "sending": 1,
            "method": h["xmas_method"] or "post"})
    return mid


def add_recipient(conn, batch: int, mailing_id: int, household_id: int, sending: bool = True,
                  received: bool = False) -> int:
    row = conn.execute("SELECT * FROM mailing_recipients WHERE mailing_id=? AND household_id=?"
                       " AND member_id IS NULL AND deleted_at IS NULL", (mailing_id, household_id)).fetchone()
    if row:
        changes = {}
        if sending:
            changes["sending"] = 1
        if received:
            changes["received"] = 1
        audit.update(conn, batch, "mailing_recipients", row["id"], changes)
        return row["id"]
    h = conn.execute("SELECT xmas_method FROM households WHERE id=?", (household_id,)).fetchone()
    return audit.insert(conn, batch, "mailing_recipients", {
        "mailing_id": mailing_id, "household_id": household_id, "sending": int(sending),
        "received": int(received), "method": (h["xmas_method"] if h else None) or "post"})


def recipients(conn, mailing: dict, settings: dict) -> list[dict]:
    hh = {h["id"]: h for h in repo.all_households(conn)}
    dates = posting.get_dates(conn, mailing["year"]) if mailing.get("year") else []
    out = []
    for r in conn.execute("SELECT * FROM mailing_recipients WHERE mailing_id=? AND deleted_at IS NULL",
                          (mailing["id"],)):
        r = dict(r)
        h = hh.get(r["household_id"])
        if h is None:
            continue
        r["household"] = h
        if h["archived"] and not r["sent"]:
            # Archived after the season started (someone has died, or a household closed): no card to send
            # now, so it drops out of the lists, counts and labels. Received cards still show.
            r["sending"] = 0
        addr = h["address"] or {}
        r["has_address"] = repo.has_address(addr)
        r["region"] = country_region(addr.get("country", ""))
        r["greeting"] = greeting_names(h["members"])
        r["gifts"] = christmas_gifts(h["members"])
        r["deadline"] = (posting.deadline_for(dates, addr.get("country", ""), settings["uk_class"])
                         if r["method"] == "post" else None)
        out.append(r)
    out.sort(key=lambda r: (r["household"]["surname"] or r["household"]["display_name"]).lower())
    return out


def christmas_gifts(members: list[dict]) -> list[dict]:
    """People who live in the household and get a Christmas gift from us, with what it is."""
    return [{"name": m["first_name"] or m["title"] or "?", "gift": m["xmas_gift"].strip()}
            for m in members if m["kind"] == "person" and m["status"] == "current"
            and (m.get("xmas_gift") or "").strip()]


_MONEY = re.compile(r"£\s*(\d+(?:\.\d{1,2})?)")


def gift_total(recips: list[dict]) -> float | None:
    """The money in this year's gifts (amounts written as £20), or None when none of them is money."""
    amounts = [float(m.group(1)) for r in recips if r["sending"] for g in r["gifts"]
               for m in [_MONEY.search(g["gift"])] if m]
    return sum(amounts) if amounts else None


def needs_label(r: dict, method: str) -> bool:
    """A card the bulk label buttons should print: still to go out this way, with no label yet. Cards
    already posted or given are left out (they went without one); posted cards also need an address."""
    return bool(r["sending"] and r["method"] == method and not r["sent"] and not r["label_printed"]
                and (method == "hand" or r["has_address"]))


def summary(recips: list[dict]) -> dict:
    sending = [r for r in recips if r["sending"]]
    post = [r for r in sending if r["method"] == "post"]
    return {
        "total": len(sending),
        "hand": sum(1 for r in sending if r["method"] == "hand"),
        "post_uk": sum(1 for r in post if r["region"] == "uk"),
        "post_overseas": sum(1 for r in post if r["region"] != "uk"),
        "written": sum(1 for r in sending if r["written"]),
        "sent": sum(1 for r in sending if r["sent"]),
        "received": sum(1 for r in recips if r["received"]),
        "gifts": sum(len(r["gifts"]) for r in sending),
        "gift_total": gift_total(recips),
        "to_label": sum(1 for r in recips if needs_label(r, "post")),
        "to_label_overseas": sum(1 for r in recips if needs_label(r, "post") and r["region"] != "uk"),
        "to_label_hand": sum(1 for r in recips if needs_label(r, "hand")),
        "printed_post": sum(1 for r in recips if r["label_printed"] and r["method"] == "post"),
        "printed_hand": sum(1 for r in recips if r["label_printed"] and r["method"] == "hand"),
        "no_address": sum(1 for r in post if not r["has_address"]),
    }


def deadline_banner(recips: list[dict], today: date) -> list[dict]:
    """One entry per distinct deadline with the number of posted cards not yet sent."""
    groups: dict[tuple, dict] = {}
    for r in recips:
        if not r["sending"] or r["method"] != "post" or not r["deadline"]:
            continue
        key = (r["deadline"]["date"], r["deadline"]["label"])
        g = groups.setdefault(key, {"date": key[0], "label": key[1], "unsent": 0, "total": 0})
        g["total"] += 1
        if not r["sent"]:
            g["unsent"] += 1
    out = []
    for g in sorted(groups.values(), key=lambda g: g["date"]):
        try:
            g["days"] = (date.fromisoformat(g["date"]) - today).days
        except ValueError:
            continue
        out.append(g)
    return out


def missing_deadlines(recips: list[dict]) -> list[dict]:
    return [r for r in recips if r["sending"] and r["method"] == "post" and r["region"] != "uk"
            and not r["deadline"]]


def review(recips: list[dict]) -> tuple[list[dict], list[dict]]:
    sent_not_received = [r for r in recips if r["sending"] and r["sent"] and not r["received"]]
    received_not_sent = [r for r in recips if r["received"] and not r["sending"]]
    return sent_not_received, received_not_sent


def household_recipient(conn, mailing_id: int, household_id: int) -> dict | None:
    """This household's own entry (not one addressed to a single person) in a mailing."""
    row = conn.execute("SELECT * FROM mailing_recipients WHERE mailing_id=? AND household_id=?"
                       " AND member_id IS NULL AND deleted_at IS NULL ORDER BY id LIMIT 1",
                       (mailing_id, household_id)).fetchone()
    return dict(row) if row else None


def household_history(conn, household_id: int) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT m.year, m.track_sent, m.track_received, r.sending, r.sent, r.received, r.method"
        " FROM mailings m LEFT JOIN mailing_recipients r ON r.mailing_id=m.id AND r.household_id=?"
        " AND r.deleted_at IS NULL WHERE m.kind='christmas' AND m.deleted_at IS NULL"
        " ORDER BY m.year DESC", (household_id,))]
