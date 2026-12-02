"""Import birthdays from a CSV and match them to people already in the address book.

CSV columns: name, day, month, year, lead_days, greeting, note
(greeting is one of post, hand, message, gift; year and lead_days may be blank).
"""
from __future__ import annotations

import csv
import io
import re

from .. import audit, repo
from ..names import NICKNAMES, surnames_match
from ..textutil import _norm, validate_date_parts

GREETINGS = {"post", "hand", "message", "gift", "none"}


def _int(v) -> int | None:
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


def parse_csv(text: str) -> list[dict]:
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    rows = []
    for i, r in enumerate(reader, start=2):
        r = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items()}
        name = r.get("name", "")
        if not name:
            continue
        greeting = r.get("greeting", "").lower()
        day, month, year = validate_date_parts(_int(r.get("day")), _int(r.get("month")), _int(r.get("year")))
        lead = _int(r.get("lead_days"))
        if lead is not None:
            lead = max(0, min(365, lead))
        rows.append({
            "line": i, "name": name, "day": day, "month": month,
            "year": year, "lead_days": lead,
            "greeting": greeting if greeting in GREETINGS else "",
            "note": r.get("note", "") or r.get("notes", ""),
        })
    return rows


def _tokens(text: str) -> list[str]:
    n = _norm((text or "").replace("/", " ").replace("-", " - "))
    return [t for t in n.split() if t != "-"]


def _surname_tokens(text: str) -> set[str]:
    raw = _norm((text or "").replace("/", " "))
    toks = set(raw.split())
    toks |= {p for t in list(toks) for p in t.split("-")}
    toks |= {t.replace(" ", "") for t in raw.split()}
    return {t for t in toks if len(t) > 1}


def _first_score(first: str, member: dict) -> float:
    m_first = _norm(member["first_name"])
    parts = {m_first, *m_first.split()}
    parts |= {p for p in list(parts) for p in p.split("-")} if "-" in member["first_name"] else set()
    noted = set(re.findall(r"[a-z]+", _norm(member.get("notes", ""))))
    if first in parts or first in noted:
        return 0.6
    if any(first in NICKNAMES.get(p, ()) for p in parts):
        return 0.5
    if len(first) >= 3 and any(len(p) >= 3 and (p.startswith(first) or first.startswith(p)) for p in parts):
        return 0.45
    return 0.0


_surname_match = surnames_match


def score(name: str, member: dict, household: dict) -> float:
    words = _norm(name.replace("/", " ")).split()
    if not words:
        return 0.0
    first, rest = words[0], words[1:]
    s = _first_score(first, member)
    if not s:
        return 0.0
    if rest:
        row_surnames = _surname_tokens(" ".join(rest))
        known = (_surname_tokens(member.get("surname", "")) | _surname_tokens(household.get("surname", ""))
                 | _surname_tokens(household.get("label_name", "")))
        if _surname_match(row_surnames, known):
            s += 0.4
        else:
            s -= 0.2
    else:
        s += 0.1
    return round(max(0.0, min(s, 1.0)), 2)


def surname_update(name: str, current: str) -> str | None:
    """The CSV's surname if it is clearly different from, or a longer form of, the current one."""
    words = name.split()
    if len(words) < 2 or "/" in name:
        return None
    new = " ".join(words[1:])
    row_t, cur_t = _surname_tokens(new), _surname_tokens(current)
    if not cur_t:
        return new
    if row_t == cur_t or _norm(new) == _norm(current):
        return None
    if cur_t < row_t:
        return new  # e.g. Smith -> Jones-Smith
    if row_t & cur_t or _surname_match(row_t, cur_t):
        return None  # spelling variant: keep what's there
    return new


def match(conn, rows: list[dict]) -> list[dict]:
    people = []
    for h in repo.all_households(conn):
        for m in h["members"]:
            if m["kind"] == "person":
                people.append((m, h))
    out = []
    for r in rows:
        cands = []
        for m, h in people:
            sc = score(r["name"], m, h)
            if sc > 0:
                cands.append({"member_id": m["id"], "score": sc,
                              "label": f"{repo.member_name(m)} — {h['display_name']}",
                              "has_birthday": m["bday_day"] is not None})
        cands.sort(key=lambda c: -c["score"])
        cands = cands[:6]
        choice, confident = "skip", False
        if cands and cands[0]["score"] >= 0.6:
            choice = f"m:{cands[0]['member_id']}"
            top_unique = len(cands) == 1 or cands[0]["score"] - cands[1]["score"] >= 0.2
            confident = cands[0]["score"] >= 0.9 and top_unique
        out.append({**r, "candidates": cands, "choice": choice, "confident": confident})
    return out


def _split_name(name: str, fallback_surname: str = "") -> tuple[str, str]:
    """'Rory Jones' -> ('Rory', 'Jones'); a slash keeps the newer name ('Kate Lark/Platt' -> Platt)."""
    words = name.split()
    first = words[0].split("/")[0] if words else name
    surname = words[-1].split("/")[-1] if len(words) > 1 else fallback_surname
    return first, surname


def commit(conn, user: audit.User, rows: list[dict], choices: dict[int, str],
           default_lead: int = 7, summary: dict | None = None) -> tuple[int, int, int]:
    """Apply chosen matches. Returns (batch id, updated, created).

    Choices: "m:<member id>" (match), "new:<household id>" (add to that household),
    "newhh" (a new household with just this person, to fill in later) or "skip".
    If summary is given, it gets "households": the ids of new households.
    """
    batch = audit.start_batch(conn, user, f"Imported {len(rows)} birthdays")
    updated = created = 0
    new_households = []
    for r in rows:
        choice = choices.get(r["line"], r["choice"])
        day, month, year = validate_date_parts(r.get("day"), r.get("month"), r.get("year"))
        if not choice or choice == "skip" or not day or not month:
            continue
        values = {"bday_day": day, "bday_month": month}
        if year:
            values["bday_year"] = year
        if r["greeting"] in GREETINGS:
            values["greeting"] = r["greeting"]
        if r["lead_days"] is not None and r["lead_days"] != default_lead:
            values["lead_days"] = r["lead_days"]
        if choice.startswith("m:"):
            mid = _int(choice[2:])
            member = repo.get_member(conn, mid) if mid is not None else None
            if member is None or member["deleted_at"]:
                continue
            new_surname = surname_update(r["name"], member["surname"])
            if new_surname:
                values["surname"] = new_surname
            repo.update_member(conn, batch, member["id"], values)
            updated += 1
        elif choice.startswith("new:"):
            hid = _int(choice[4:])
            h = (conn.execute("SELECT surname FROM households WHERE id=? AND deleted_at IS NULL", (hid,)).fetchone()
                 if hid is not None else None)
            if h is None:
                continue
            first, surname = _split_name(r["name"], h["surname"])
            repo.create_member(conn, batch, hid, {"kind": "person", "first_name": first,
                                                  "surname": surname, **values})
            created += 1
        elif choice == "newhh":
            # A placeholder household: the data checks flag the missing address for later.
            first, surname = _split_name(r["name"])
            label = " ".join(p for p in (first, surname) if p)
            hid = repo.create_household(conn, batch, {"label_name": label, "display_name": label,
                                                      "surname": surname, "xmas_on_list": 0}, None)
            repo.create_member(conn, batch, hid, {"kind": "person", "first_name": first,
                                                  "surname": surname, **values})
            new_households.append(hid)
            created += 1
    audit.discard_if_empty(conn, batch)
    if summary is not None:
        summary["households"] = new_households
    return batch, updated, created
