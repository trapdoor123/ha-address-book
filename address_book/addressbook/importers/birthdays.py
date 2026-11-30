"""Import birthdays from a CSV and match them to people already in the address book.

CSV columns: name, day, month, year, lead_days, greeting, note
(greeting is one of post, hand, message, gift; year and lead_days may be blank).
"""
from __future__ import annotations

import csv
import difflib
import io
import re

from .. import audit, repo
from ..textutil import _norm

GREETINGS = {"post", "hand", "message", "gift", "none"}

_NICK_GROUPS = [
    "david dave", "peter pete", "michael mike mick", "stephen steven steve", "christopher chris",
    "christine chris", "samantha sam", "samuel sam", "joanne jo joanna", "alison ali", "elizabeth liz beth",
    "anthony tony", "andrew andy", "robert bob rob bobby", "william bill will", "james jim jimmy jamie",
    "jennifer jen jenny", "katherine kate katy katie cathy", "catherine kate cathy", "natalie nat",
    "nathan nat", "nicholas nick", "nicola nicky niki", "thomas tom tommy", "benjamin ben",
    "daniel dan danny", "matthew matt", "susan sue suzanne", "pamela pam", "terence terry",
    "leonard len", "richard rich rick dick", "edward ed eddie ted", "margaret maggie peggy",
    "patricia pat trish", "deborah debbie deb", "rebecca becky becs", "jonathan jon", "philip phil",
    "phillip phil", "kenneth ken", "gerald gerry jerry", "frederick fred", "alexander alex",
    "alexandra alex", "victoria vicky", "stephanie steph", "lesley les", "leslie les", "barbara barb",
]
NICKNAMES: dict[str, set[str]] = {}
for _g in _NICK_GROUPS:
    _names = _g.split()
    for _n in _names:
        NICKNAMES.setdefault(_n, set()).update(x for x in _names if x != _n)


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
        rows.append({
            "line": i, "name": name, "day": _int(r.get("day")), "month": _int(r.get("month")),
            "year": _int(r.get("year")), "lead_days": _int(r.get("lead_days")),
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


def _surname_match(row_surnames: set[str], known: set[str]) -> bool:
    if row_surnames & known:
        return True
    return any(difflib.SequenceMatcher(None, a, b).ratio() >= 0.85 for a in row_surnames for b in known
               if len(a) > 3 and len(b) > 3)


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


def commit(conn, user: audit.User, rows: list[dict], choices: dict[int, str],
           default_lead: int = 7) -> tuple[int, int, int]:
    """Apply chosen matches. Returns (batch id, updated, created)."""
    batch = audit.start_batch(conn, user, f"Imported {len(rows)} birthdays")
    updated = created = 0
    for r in rows:
        choice = choices.get(r["line"], r["choice"])
        if not choice or choice == "skip" or not r["day"] or not r["month"]:
            continue
        values = {"bday_day": r["day"], "bday_month": r["month"]}
        if r["year"]:
            values["bday_year"] = r["year"]
        if r["greeting"]:
            values["greeting"] = r["greeting"]
        if r["lead_days"] is not None and r["lead_days"] != default_lead:
            values["lead_days"] = r["lead_days"]
        if choice.startswith("m:"):
            member = repo.get_member(conn, int(choice[2:]))
            if member is None:
                continue
            new_surname = surname_update(r["name"], member["surname"])
            if new_surname:
                values["surname"] = new_surname
            repo.update_member(conn, batch, member["id"], values)
            updated += 1
        elif choice.startswith("new:"):
            hid = int(choice[4:])
            h = conn.execute("SELECT surname FROM households WHERE id=?", (hid,)).fetchone()
            words = r["name"].split()
            first = words[0].split("/")[0]
            surname = words[-1].split("/")[-1] if len(words) > 1 else (h["surname"] if h else "")
            repo.create_member(conn, batch, hid, {"kind": "person", "first_name": first,
                                                  "surname": surname, **values})
            created += 1
    return batch, updated, created
