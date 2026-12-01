"""Data-quality checks, worked out afresh every time a household is shown.

Each rule looks at particular fields. When someone says a warning is fine, we
store a fingerprint of exactly those fields; the warning stays quiet until one
of them changes. Notes from the import that can't be re-checked later (they're
about how the spreadsheet was laid out) are stored on the household and
removed when dismissed.
"""
from __future__ import annotations

import hashlib
import json
import re

from . import audit, matching, repo
from .textutil import KNOWN_TITLES, _norm, is_uk, is_uk_postcode, join_names

IMPORT_PREFIX = "import:"
BRACKET_NOTE = "Shown in brackets in the spreadsheet"
_IGNORED_WORDS = KNOWN_TITLES | {"and", "the", "family", "household", "all", "at"}

# Import warnings that the live rules below cover. Anything else the importer
# says is kept as a one-off note on the household.
_LIVE_CHECKED = (
    "No address", "No postcode", "No name", "doesn't look like a UK postcode",
    "Posted Christmas card but no address", "Same surname and postcode as row",
    "was in brackets: check whether they live here",
)


def is_live_checked(issue: str) -> bool:
    return any(p in issue for p in _LIVE_CHECKED)


def fingerprint(*values) -> str:
    raw = json.dumps(values, sort_keys=True, default=str)
    return hashlib.sha1(raw.encode()).hexdigest()[:12]


def _addr(h) -> dict:
    return h.get("address") or {}


def _addr_values(h) -> list:
    a = _addr(h)
    return [a.get(f, "") for f in repo.ADDRESS_FIELDS]


def _pc_key(h) -> str:
    return re.sub(r"\s+", "", _addr(h).get("postcode", "")).upper()


def _words(text: str) -> set[str]:
    return {w for w in re.split(r"[^a-z\-']+", _norm(text)) if len(w) >= 3 and w not in _IGNORED_WORDS}


# ----------------------------------------------------------------- context
def build_context(conn, households: list[dict]) -> dict:
    """Things the rules need beyond one household: duplicates and dismissals."""
    dup: dict[tuple, list] = {}
    for h in households:
        if h["surname"].strip() and _pc_key(h):
            dup.setdefault((h["surname"].strip().lower(), _pc_key(h)), []).append(h)
    labels: dict[str, list] = {}
    for h in households:
        if matching.same_label_key(h) and not h["archived"]:
            labels.setdefault(matching.same_label_key(h), []).append(h)
    acks = {(r["household_id"], r["rule_key"]): dict(r) for r in conn.execute(
        "SELECT * FROM quality_acks WHERE deleted_at IS NULL")}
    names = {h["id"]: matching.household_names(h) for h in households}
    return {"dup": dup, "labels": labels, "acks": acks, "households": households, "names": names,
            "index": matching.build_index(households, names)}


def where(h: dict) -> str:
    """'Mr D Jones (Leeds)' — enough to tell two households apart."""
    a = _addr(h)
    place = a.get("town") or a.get("postcode") or a.get("line1") or ""
    name = h["label_name"] or h["display_name"]
    return f"{name} ({place})" if place else name


# ------------------------------------------------------------------- rules
def findings(h: dict, ctx: dict) -> list[dict]:
    """Every warning for a household, each marked dismissed or not."""
    out: list[dict] = []

    def add(key, message, fp, fix=None, fix_label="Fix"):
        ack = ctx["acks"].get((h["id"], key))
        out.append({"key": key, "message": message, "fingerprint": fp, "fix": fix, "fix_label": fix_label,
                    "dismissed": bool(ack and ack["fingerprint"] == fp),
                    "ack_id": ack["id"] if ack else None})

    addr = _addr(h)
    has_addr = repo.has_address(addr)
    edit = f"/households/{h['id']}/edit"
    people = [m for m in h["members"] if m["kind"] == "person"]
    current = [m for m in people if m["status"] == "current"]

    # Names
    if not (h["label_name"] or "").strip():
        add("no_name", "No envelope name", fingerprint(h["label_name"]), edit)

    # Address
    posted = h["xmas_on_list"] and (h["xmas_method"] or "post") == "post"
    if not has_addr:
        if posted:
            add("posted_no_address", "On the Christmas card list (by post) but there's no address",
                fingerprint(_addr_values(h), h["xmas_on_list"], h["xmas_method"]), edit)
        else:
            add("no_address", "No address", fingerprint(_addr_values(h)), edit)
    elif is_uk(addr.get("country", "")):
        pc = addr.get("postcode", "")
        if not pc:
            add("no_postcode", "No postcode", fingerprint(_addr_values(h)), edit)
        elif not is_uk_postcode(pc):
            add("bad_postcode", f"“{pc}” doesn't look like a UK postcode. If this address is abroad, add the country",
                fingerprint(_addr_values(h)), edit)

    if h["xmas_on_list"] and not h["xmas_method"]:
        add("no_xmas_method", "On the Christmas card list, but by hand or post isn't set",
            fingerprint(h["xmas_on_list"], h["xmas_method"]), edit)

    # Possible duplicate
    if h["surname"].strip() and _pc_key(h):
        others = [o for o in ctx["dup"].get((h["surname"].strip().lower(), _pc_key(h)), []) if o["id"] != h["id"]]
        if others:
            names = ", ".join(o["label_name"] or o["display_name"] for o in others)
            add("duplicate", f"Same surname and postcode as {names}. Is it a duplicate?",
                fingerprint(h["surname"].lower(), _pc_key(h), sorted(o["id"] for o in others)))

    # Same envelope name as another household (and not already caught above)
    same = [o for o in ctx["labels"].get(matching.same_label_key(h), [])
            if o["id"] != h["id"] and not (o["surname"].strip().lower() == h["surname"].strip().lower()
                                          and _pc_key(o) and _pc_key(o) == _pc_key(h))]
    if same:
        add("same_label", "Another household has the same envelope name: "
            + ", ".join(where(o) for o in same) + ". Is one of them out of date?",
            fingerprint(matching.same_label_key(h), sorted(o["id"] for o in same)),
            f"/households/{same[0]['id']}", "Open it")

    # People who may also be listed in another household
    for g in matching.household_matches(h, ctx["households"], ctx["names"], index=ctx["index"]):
        o, found = g["household"], g["people"]
        who = join_names([p["member"]["first_name"] for p in found])
        add(f"elsewhere:{o['id']}",
            f"{who} may also be listed at {where(o)}. Same {'person' if len(found) == 1 else 'people'}?",
            fingerprint(o["label_name"], o["display_name"], o["surname"], sorted(
                (p["member"]["id"], p["member"]["first_name"], p["member"]["surname"], p["member"]["status"],
                 p["twin"]["id"] if p["twin"] else None) for p in found)),
            f"/households/{h['id']}/elsewhere/{o['id']}", "Sort out")

    # Envelope name vs the people who live here
    label_words = _words(h["label_name"])
    if current and label_words:
        known = _words(h["surname"]) | {w for m in current for w in _words(f"{m['first_name']} {m['surname']}")}
        if not (label_words & known):
            add("label_mismatch", "The envelope name doesn't mention anyone who lives here",
                fingerprint(h["label_name"], h["surname"],
                            sorted((m["first_name"], m["surname"], m["status"]) for m in people)), edit)
        gone = [m for m in people if m["status"] in ("deceased", "moved_out") and _norm(m["first_name"]) in label_words
                and not any(_norm(c["first_name"]) == _norm(m["first_name"]) for c in current)]
        for m in gone:
            why = "has passed away" if m["status"] == "deceased" else "has moved out"
            add(f"label_mentions:{m['id']}", f"The envelope name still mentions {m['first_name']}, who {why}",
                fingerprint(h["label_name"], m["status"], m["first_name"]), edit)

    # People
    for m in people:
        if m["status"] == "current" and BRACKET_NOTE.lower() in (m["notes"] or "").lower():
            add(f"bracketed:{m['id']}",
                f"{m['first_name']} was in brackets in the spreadsheet. Do they live here? "
                "If they've passed away or moved out, change their status",
                fingerprint(m["status"], m["notes"]), f"/members/{m['id']}/edit")
        if (m["status"] == "current" and m["greeting"] == "post" and m["bday_day"] and m["remind"]
                and not has_addr):
            add(f"bday_no_address:{m['id']}",
                f"{m['first_name']}'s birthday card goes by post, but there's no address",
                fingerprint(m["greeting"], m["remind"], m["status"], _addr_values(h)), edit)

    # One-off notes from the import
    for note in import_notes(h):
        out.append({"key": IMPORT_PREFIX + fingerprint(note), "message": f"From the import: {note}",
                    "fingerprint": "import", "fix": None, "fix_label": "", "dismissed": False, "ack_id": None})
    return out


def import_notes(h: dict) -> list[str]:
    try:
        return list(json.loads(h.get("import_notes") or "[]"))
    except ValueError:
        return []


def annotate(conn, households: list[dict], ctx: dict | None = None) -> list[dict]:
    """Add 'findings' (all) and 'attention' (not dismissed) to each household."""
    ctx = ctx or build_context(conn, repo.all_households(conn))
    for h in households:
        h["findings"] = findings(h, ctx)
        h["attention"] = [f for f in h["findings"] if not f["dismissed"]]
    return households


def needing_attention(conn) -> list[dict]:
    hh = repo.all_households(conn, include_archived=False)
    annotate(conn, hh, build_context(conn, repo.all_households(conn)))
    return [h for h in hh if h["attention"]]


# ----------------------------------------------------------------- actions
def dismiss(conn, batch: int, h: dict, finding: dict) -> None:
    """Record that a warning is fine, or drop a one-off import note."""
    if finding["key"].startswith(IMPORT_PREFIX):
        notes = [n for n in import_notes(h) if IMPORT_PREFIX + fingerprint(n) != finding["key"]]
        audit.update(conn, batch, "households", h["id"], {"import_notes": json.dumps(notes)})
        h["import_notes"] = json.dumps(notes)  # so several notes can be dismissed in one go
        return
    if finding["ack_id"]:
        audit.update(conn, batch, "quality_acks", finding["ack_id"],
                     {"fingerprint": finding["fingerprint"], "label": finding["message"]})
    else:
        audit.insert(conn, batch, "quality_acks", {
            "household_id": h["id"], "rule_key": finding["key"],
            "fingerprint": finding["fingerprint"], "label": finding["message"]})


def undismiss(conn, batch: int, h: dict, key: str) -> None:
    row = conn.execute("SELECT id FROM quality_acks WHERE household_id=? AND rule_key=? AND deleted_at IS NULL",
                       (h["id"], key)).fetchone()
    if row:
        audit.soft_delete(conn, batch, "quality_acks", row["id"])
