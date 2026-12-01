"""Comparing people's names: nicknames, initials and surname spellings."""
from __future__ import annotations

import difflib
from functools import lru_cache

from .textutil import _norm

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


@lru_cache(maxsize=4096)
def first_word(name: str) -> str:
    words = _norm(name).split()
    return words[0] if words else ""


@lru_cache(maxsize=16384)
def first_names_match(a: str, b: str) -> bool:
    """Same first name, a known nickname, or one a short form of the other (Fred / Freddie)."""
    a, b = first_word(a), first_word(b)
    if len(a) < 2 or len(b) < 2:
        return False
    if a == b or b in NICKNAMES.get(a, ()):
        return True
    short, long_ = sorted((a, b), key=len)
    return len(short) >= 3 and long_.startswith(short)


@lru_cache(maxsize=4096)
def surname_tokens(text: str) -> frozenset[str]:
    raw = _norm((text or "").replace("/", " ").replace("-", " "))
    toks = set(raw.split())
    toks.add(raw.replace(" ", ""))  # Smith-Jones and Smith Jones
    return frozenset(t for t in toks if len(t) > 1)


def surnames_match(a: frozenset[str] | set[str], b: frozenset[str] | set[str]) -> bool:
    if a & b:
        return True
    return any(difflib.SequenceMatcher(None, x, y).ratio() >= 0.85 for x in a for y in b
               if len(x) > 3 and len(y) > 3)
