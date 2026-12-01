"""Spotting the same person listed under two households.

Typical case: a grown-up child is in the family list at their parents' home
and also has a household of their own, where the envelope name ("Mr D Jones")
may be the only mention of them.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import date

from .names import NICKNAMES, first_names_match, first_word, surname_tokens, surnames_match
from .textutil import KNOWN_TITLES, _norm

_SKIP = KNOWN_TITLES | {"and", "the", "family", "household", "all", "at", "of", "children", "kids"}
MIN_AGE = 16  # younger than this, assume they don't have a home of their own


def _member_surname(m: dict, h: dict) -> set[str]:
    return surname_tokens(m.get("surname") or h.get("surname") or "")


def household_names(h: dict) -> dict:
    """First names, initials and surnames on a household's envelope and display name."""
    surnames = set(surname_tokens(h.get("surname") or ""))
    # In an envelope name the surname ends each part: "Fred & Tess Jones", "Hugo Platt & Gwen Lark"
    for part in re.split(r"&|,|\band\b", h.get("label_name") or ""):
        words = [w for w in _norm(part).split() if w not in _SKIP]
        if words and len(words[-1]) > 1 and (len(words) > 1 or not surnames):
            surnames |= surname_tokens(words[-1])
    firsts, initials = set(), set()
    for text in (h.get("label_name") or "", h.get("display_name") or ""):
        for w in _norm(text.replace("&", " ")).split():
            if w in _SKIP or w in surnames:
                continue
            (initials if len(w) == 1 else firsts).add(w)
    return {"firsts": firsts, "initials": initials, "surnames": surnames}


def named_on(names: dict, m: dict, own: dict) -> str | None:
    """'name' if a household's name includes this person by first name and surname,
    'initial' if only by initial and surname."""
    first = first_word(m.get("first_name", ""))
    if not first:
        return None
    if any(first_names_match(first, f) for f in names["firsts"]):
        how = "name"
    elif first[0] in names["initials"]:
        how = "initial"
    else:
        return None
    return how if surnames_match(_member_surname(m, own), names["surnames"]) else None


def same_person(a: dict, ah: dict, b: dict, bh: dict) -> bool:
    return (first_names_match(a.get("first_name", ""), b.get("first_name", ""))
            and surnames_match(_member_surname(a, ah), _member_surname(b, bh)))


def eligible(m: dict, today: date | None = None) -> bool:
    """People who might have a home of their own: not pets, not passed away, not children."""
    today = today or date.today()
    young = bool(m.get("bday_year")) and today.year - m["bday_year"] < MIN_AGE
    return m.get("kind") == "person" and m.get("status") != "deceased" and not m.get("deleted_at") and not young


def _initial_taken(h: dict, m: dict, today: date) -> bool:
    """Does someone who lives in h already account for m's initial on its envelope?"""
    first = first_word(m.get("first_name", ""))
    return any(o["kind"] == "person" and o["status"] == "current"
               and first_word(o["first_name"])[:1] == first[:1] for o in h.get("members", []))


def strength(names: dict, m: dict, own: dict) -> float:
    """How clearly a household's name points at this person: 2 by name, 1 by initial
    (0.5 if someone else living there shares the initial), 0 not at all."""
    how = named_on(names, m, own)
    if how == "name":
        return 2
    if how == "initial":
        first = first_word(m["first_name"])[:1]
        others = [o for o in own.get("members", []) if o["id"] != m["id"] and o["kind"] == "person"
                  and o["status"] == "current" and first_word(o["first_name"])[:1] == first]
        return 0.5 if others else 1
    return 0


def _letters(name: str) -> set[str]:
    """First letters a matching first name could start with (Ted may be Edward)."""
    w = first_word(name)
    return {w[0], *(n[0] for n in NICKNAMES.get(w, ()))} if w else set()


def build_index(households: list[dict], names: dict[int, dict]) -> dict:
    """Look-ups by first letter, so checking everyone against everyone stays quick."""
    members, named = defaultdict(list), defaultdict(set)
    for h in households:
        if h.get("archived") or h.get("deleted_at"):
            continue
        for o in h.get("members", []):
            for letter in _letters(o.get("first_name", "")):
                members[letter].append((o, h))
        hn = names.get(h["id"]) or household_names(h)
        for f in hn["firsts"]:
            for letter in _letters(f):
                named[letter].add(h["id"])
        for i in hn["initials"]:
            named[i].add(h["id"])
    return {"members": members, "named": named, "by_id": {h["id"]: h for h in households}}


def elsewhere(m: dict, own: dict, households: list[dict], names: dict[int, dict] | None = None,
              today: date | None = None, index: dict | None = None) -> list[dict]:
    """Other households where this person may also be listed, best matches first.

    Each result: {"household", "twin" (their member record there, or None), "how"}
    where how is "member", "name" or "initial".
    """
    today = today or date.today()
    if not eligible(m, today):
        return []
    names = names if names is not None else {}
    index = index or build_index(households, names)
    twins: dict[int, dict] = {}
    hids: set[int] = set()
    for letter in _letters(m.get("first_name", "")):
        for o, h in index["members"].get(letter, ()):
            if h["id"] != own["id"] and h["id"] not in twins and eligible(o, today) and same_person(m, own, o, h):
                twins[h["id"]] = o
        hids |= index["named"].get(letter, set())
    out = []
    for hid in (hids | set(twins)) - {own["id"]}:
        h = index["by_id"][hid]
        twin = twins.get(hid)
        if twin:
            how = "member"
        else:
            how = named_on(names.get(hid) or household_names(h), m, own)
            if how == "initial" and _initial_taken(h, m, today):
                how = None  # "Miss C Smith" is the Cora who lives there, not this Cyril
        if how:
            out.append({"household": h, "twin": twin, "how": how})
    rank = {"member": 0, "name": 1, "initial": 2}
    out.sort(key=lambda c: (rank[c["how"]], c["household"]["id"]))
    return out


def reported_here(m: dict, own: dict, cand: dict, names: dict[int, dict]) -> bool:
    """Show the warning on this household? Stops one pair of records showing twice.

    It goes with the record that's probably in the wrong place: the one whose
    household's name points at them less clearly. If that's a tie, the record
    without a birthday, and failing that the newer one.
    """
    twin, other = cand["twin"], cand["household"]
    here = strength(names.get(own["id"]) or household_names(own), m, own)
    if twin is None:
        # Only their envelope name points elsewhere: worth asking unless the
        # household they're in already names them at least as clearly.
        return here < {"name": 2, "initial": 1}[cand["how"]]
    there = strength(names.get(other["id"]) or household_names(other), twin, other)
    if here != there:
        return here < there
    if bool(m.get("bday_day")) != bool(twin.get("bday_day")):
        return not m.get("bday_day")
    return m["id"] > twin["id"]


def household_matches(own: dict, households: list[dict], names: dict[int, dict] | None = None,
                      today: date | None = None, index: dict | None = None) -> list[dict]:
    """People in this household who may also be listed elsewhere, grouped by the other household.

    Returns [{"household": other, "people": [{"member", "twin", "how"}, ...]}].
    """
    names = names if names is not None else {h["id"]: household_names(h) for h in households}
    index = index or build_index(households, names)
    groups: dict[int, dict] = {}
    own_label = same_label_key(own)
    for m in own.get("members", []):
        for cand in elsewhere(m, own, households, names, today, index):
            if not reported_here(m, own, cand, names):
                continue
            if cand["twin"] is None and own_label and same_label_key(cand["household"]) == own_label:
                continue  # two households with the same envelope name: the duplicate check covers it
            g = groups.setdefault(cand["household"]["id"], {"household": cand["household"], "people": []})
            g["people"].append({"member": m, "twin": cand["twin"], "how": cand["how"]})
    return list(groups.values())


def same_label_key(h: dict) -> str:
    """Envelope name, ignoring case, punctuation and spacing (for spotting duplicates)."""
    return _norm(h.get("label_name") or "")
