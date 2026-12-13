"""Queries and changes for households, addresses and members."""
from __future__ import annotations

import sqlite3
from datetime import date

from . import addresses, audit
from .textutil import canonical_country, is_uk, normalise_postcode, is_uk_postcode

ADDRESS_FIELDS = ["line1", "line2", "line3", "line4", "town", "county", "postcode", "country"]
HOUSEHOLD_FIELDS = ["display_name", "label_name", "surname", "phone", "email", "tags", "notes",
                    "xmas_on_list", "xmas_method", "archived", "import_notes"]
MEMBER_FIELDS = ["kind", "title", "first_name", "surname", "species", "status", "bday_day",
                 "bday_month", "bday_year", "greeting", "remind", "lead_days", "notes", "xmas_gift",
                 "bday_gift", "relation", "relation_of", "relation_of_id", "died_day", "died_month", "died_year"]

XMAS_GIFT_MAX = 60
RELATION_OF_MAX = 40

# How a person is related to us, beyond being in the address book. "relation_of" says whose (a first name).
RELATIONS = {"godchild": "Godchild", "godparent": "Godparent"}


def relation_text(m: dict) -> str:
    """'Sam's godchild', 'My godparent', 'Godchild', or '' when there's no relationship."""
    rel = RELATIONS.get(m.get("relation") or "")
    if not rel:
        return ""
    whose = (m.get("relation_of") or "").strip()
    if not whose:
        return rel
    if whose.lower() in ("me", "mine", "my", "us", "ours", "our"):
        return f"{'Our' if whose.lower() in ('us', 'ours', 'our') else 'My'} {rel.lower()}"
    return f"{whose}'s {rel.lower()}"


def people_to_pick(conn, exclude: int | None = None) -> list[dict]:
    """Everyone in the address book (people, not pets), for "whose godchild" type-ahead boxes."""
    out = []
    for r in conn.execute(
            "SELECT m.id, m.first_name, m.surname, m.title, h.display_name, h.label_name FROM members m"
            " JOIN households h ON h.id=m.household_id WHERE m.deleted_at IS NULL AND h.deleted_at IS NULL"
            " AND m.kind='person' AND m.status<>'deceased' ORDER BY lower(m.first_name), lower(m.surname)"):
        if r["id"] == exclude:
            continue
        name = " ".join(p for p in (r["first_name"], r["surname"]) if p) or r["title"] or "?"
        where = r["display_name"] or r["label_name"] or ""
        out.append({"id": int(r["id"]), "name": name, "where": where,
                    "find": " ".join([name, r["title"] or "", where, r["label_name"] or ""]).lower()})
    return out


def relation_person(conn, person_id, member_id: int | None) -> dict | None:
    """The person someone is a godchild or godparent of, if it's a real, different person."""
    try:
        pid = int(person_id)
    except (TypeError, ValueError):
        return None
    if pid == member_id:
        return None
    row = conn.execute("SELECT * FROM members WHERE id=? AND deleted_at IS NULL AND kind='person'",
                       (pid,)).fetchone()
    return dict(row) if row else None


def related_to(conn, member_id: int) -> list[dict]:
    """People who are someone's godchildren or godparents ("whose" points at this person)."""
    return [dict(r) for r in conn.execute(
        "SELECT m.*, h.display_name AS h_display_name FROM members m JOIN households h ON h.id=m.household_id"
        " WHERE m.relation_of_id=? AND m.relation<>'' AND m.deleted_at IS NULL AND h.deleted_at IS NULL"
        " ORDER BY m.relation, lower(m.first_name)", (member_id,))]

GREETINGS = {
    "post": "Card by post",
    "hand": "Card by hand",
    "message": "Message only",
    "gift": "Gift",
    "none": "Nothing",
}
STATUSES = {"current": "Lives here", "moved_out": "Moved out", "deceased": "Passed away"}


# ---------------------------------------------------------------- helpers
def tags_list(text: str) -> list[str]:
    return [t.strip() for t in (text or "").split(",") if t.strip()]


def tags_text(tags: list[str]) -> str:
    seen, out = set(), []
    for t in tags:
        t = t.strip()
        if t and t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    return ", ".join(out)


def clean_address(values: dict) -> dict:
    out = {f: (values.get(f) or "").strip() for f in ADDRESS_FIELDS}
    if out["postcode"] and is_uk_postcode(out["postcode"]):
        out["postcode"] = normalise_postcode(out["postcode"])
    out["country"] = addresses.country_name(out["country"])  # "usa" -> "United States", UK -> ""
    return out


def has_address(addr: dict | None) -> bool:
    return bool(addr and (addr.get("line1") or addr.get("postcode")))


def address_lines(addr: dict | None, include_county: bool = True) -> list[str]:
    """Lines for an envelope (without the name). Country in capitals if not UK."""
    if not addr:
        return []
    lines = [addr.get(f, "") for f in ("line1", "line2", "line3", "line4")]
    lines += addresses.last_lines(addr, include_county)
    if addr.get("country") and not is_uk(addr["country"]):
        lines.append(addr["country"].upper())
    return [line.strip() for line in lines if line and line.strip()]


def one_line_address(addr: dict | None) -> str:
    return ", ".join(address_lines(addr, include_county=False))


def member_name(m: dict, title: bool = False) -> str:
    parts = [m.get("title") if title else "", m.get("first_name"),
             m.get("surname") if m.get("kind") == "person" else ""]
    return " ".join(p for p in parts if p).strip()


# ---------------------------------------------------------------- queries
def current_address(conn: sqlite3.Connection, household_id: int) -> dict | None:
    row = conn.execute(
        "SELECT * FROM addresses WHERE household_id=? AND valid_to IS NULL AND deleted_at IS NULL"
        " ORDER BY id DESC LIMIT 1", (household_id,)).fetchone()
    return dict(row) if row else None


def previous_addresses(conn, household_id: int) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT * FROM addresses WHERE household_id=? AND valid_to IS NOT NULL AND deleted_at IS NULL"
        " ORDER BY valid_to DESC, id DESC", (household_id,))]


def members_of(conn, household_id: int, include_deleted: bool = False) -> list[dict]:
    sql = "SELECT * FROM members WHERE household_id=?"
    if not include_deleted:
        sql += " AND deleted_at IS NULL"
    sql += " ORDER BY kind='pet', status!='current', sort_order, id"
    return [dict(r) for r in conn.execute(sql, (household_id,))]


def get_household(conn, household_id: int, include_deleted: bool = False) -> dict | None:
    row = conn.execute("SELECT * FROM households WHERE id=?", (household_id,)).fetchone()
    if row is None or (row["deleted_at"] and not include_deleted):
        return None
    h = dict(row)
    h["address"] = current_address(conn, household_id)
    h["previous_addresses"] = previous_addresses(conn, household_id)
    h["members"] = members_of(conn, household_id)
    h["tag_list"] = tags_list(h["tags"])
    return h


def get_member(conn, member_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM members WHERE id=?", (member_id,)).fetchone()
    return dict(row) if row else None


def all_households(conn, include_archived: bool = True) -> list[dict]:
    """All live households with current address and members (few queries)."""
    hh = [dict(r) for r in conn.execute("SELECT * FROM households WHERE deleted_at IS NULL")]
    if not include_archived:
        hh = [h for h in hh if not h["archived"]]
    addrs = {}
    for r in conn.execute("SELECT * FROM addresses WHERE valid_to IS NULL AND deleted_at IS NULL ORDER BY id"):
        addrs[r["household_id"]] = dict(r)
    mems: dict[int, list] = {}
    for r in conn.execute("SELECT * FROM members WHERE deleted_at IS NULL"
                          " ORDER BY kind='pet', status!='current', sort_order, id"):
        mems.setdefault(r["household_id"], []).append(dict(r))
    for h in hh:
        h["address"] = addrs.get(h["id"])
        h["members"] = mems.get(h["id"], [])
        h["tag_list"] = tags_list(h["tags"])
    hh.sort(key=lambda h: ((h["surname"] or h["display_name"]).lower(), h["display_name"].lower()))
    return hh


def search_households(conn, q: str = "", tag: str = "", xmas: str = "", method: str = "",
                      region: str = "", archived: bool = False) -> list[dict]:
    from .textutil import country_region
    out = []
    ql = (q or "").strip().lower()
    earlier = {}
    if ql:
        for r in conn.execute("SELECT member_id, surname FROM name_history WHERE deleted_at IS NULL"):
            earlier.setdefault(r["member_id"], []).append(r["surname"])
    for h in all_households(conn):
        if bool(h["archived"]) != archived:
            continue
        if tag and tag.lower() not in [t.lower() for t in h["tag_list"]]:
            continue
        if xmas == "yes" and not h["xmas_on_list"]:
            continue
        if xmas == "no" and h["xmas_on_list"]:
            continue
        if method and (h["xmas_method"] or "") != method:
            continue
        addr = h["address"] or {}
        if region == "overseas" and country_region(addr.get("country", "")) == "uk":
            continue
        if region == "noaddress" and has_address(addr):
            continue
        if ql:
            hay = " ".join([h["display_name"], h["label_name"], h["surname"], h["notes"], h["tags"],
                            *(addr.get(f, "") for f in ADDRESS_FIELDS),
                            *(member_name(m) for m in h["members"]),
                            *(n for m in h["members"] for n in earlier.get(m["id"], []))]).lower()
            if not all(word in hay for word in ql.split()):
                continue
        out.append(h)
    return out


def all_tags(conn) -> list[str]:
    tags = set()
    for r in conn.execute("SELECT tags FROM households WHERE deleted_at IS NULL"):
        tags.update(tags_list(r["tags"]))
    return sorted(tags, key=str.lower)


# ---------------------------------------------------------------- changes
def create_household(conn, batch: int, fields: dict, address: dict | None,
                     members: list[dict] | None = None) -> int:
    values = {k: fields.get(k) for k in HOUSEHOLD_FIELDS if k in fields}
    values.setdefault("display_name", values.get("label_name") or "Unnamed household")
    hid = audit.insert(conn, batch, "households", values)
    if address and any((address.get(f) or "").strip() for f in ADDRESS_FIELDS):
        audit.insert(conn, batch, "addresses", {"household_id": hid, **clean_address(address),
                                                 "valid_from": None})
    for i, m in enumerate(members or []):
        create_member(conn, batch, hid, m, sort_order=i)
    return hid


def split_off(conn, batch: int, member_ids: list[int], fields: dict, address: dict | None,
              keep_note: bool = True, on: str | None = None) -> int:
    """Move one or more people out of their household into a new one of their own.

    The members themselves move (birthdays, notes and history go with them).
    Returns the new household's id.
    """
    from datetime import date as _date
    from .textutil import join_names
    on = on or _date.today().isoformat()
    movers = [get_member(conn, mid) for mid in member_ids]
    movers = [m for m in movers if m and not m["deleted_at"]]
    if not movers:
        raise ValueError("Nobody to move")
    old = conn.execute("SELECT * FROM households WHERE id=?", (movers[0]["household_id"],)).fetchone()
    names = join_names([m["first_name"] for m in movers])
    hid = create_household(conn, batch, fields, address)
    for i, m in enumerate(movers):
        changes = {"household_id": hid, "sort_order": i}
        if i == 0 and fields.get("person_surname") is not None:
            changes["surname"] = fields["person_surname"]
        audit.update(conn, batch, "members", m["id"], changes)
    if keep_note and old is not None:
        old_name = old["label_name"] or old["display_name"]
        new_name = fields.get("label_name") or fields.get("display_name") or names
        audit.update(conn, batch, "households", old["id"],
                     {"notes": _append_note(old["notes"], f"{on}: {names} moved to their own household ({new_name}).")})
        audit.update(conn, batch, "households", hid,
                     {"notes": _append_note(fields.get("notes", ""), f"{on}: moved out of {old_name}'s household.")})
    return hid


def _append_note(existing: str, line: str) -> str:
    existing = (existing or "").rstrip()
    return f"{existing}\n{line}" if existing else line


def update_household(conn, batch: int, hid: int, fields: dict) -> dict:
    values = {k: fields[k] for k in HOUSEHOLD_FIELDS if k in fields}
    return audit.update(conn, batch, "households", hid, values)


def correct_address(conn, batch: int, hid: int, address: dict) -> dict:
    """Fix the current address in place (still logged, so it can be undone)."""
    new = clean_address(address)
    cur = current_address(conn, hid)
    if cur is None:
        if any(new.values()):
            audit.insert(conn, batch, "addresses", {"household_id": hid, **new})
            return new
        return {}
    return audit.update(conn, batch, "addresses", cur["id"], new)


def move_household(conn, batch: int, hid: int, address: dict, moved_on: str | None = None) -> None:
    """They moved: the old address becomes history and the new one is current."""
    moved_on = moved_on or date.today().isoformat()
    cur = current_address(conn, hid)
    if cur is not None:
        audit.update(conn, batch, "addresses", cur["id"], {"valid_to": moved_on})
    audit.insert(conn, batch, "addresses", {"household_id": hid, **clean_address(address),
                                             "valid_from": moved_on})


def create_member(conn, batch: int, hid: int, m: dict, sort_order: int | None = None) -> int:
    values = {k: m.get(k) for k in MEMBER_FIELDS if k in m}
    values["household_id"] = hid
    if values.get("kind") == "pet":
        values.setdefault("greeting", "none")
        values.setdefault("remind", 0)
    if sort_order is None:
        row = conn.execute("SELECT COALESCE(MAX(sort_order), -1) + 1 FROM members WHERE household_id=?",
                           (hid,)).fetchone()
        sort_order = row[0]
    values["sort_order"] = sort_order
    return audit.insert(conn, batch, "members", values)


def update_member(conn, batch: int, member_id: int, m: dict) -> dict:
    return audit.update(conn, batch, "members", member_id, {k: m[k] for k in MEMBER_FIELDS if k in m})


BIRTHDAY_FIELDS = ["bday_day", "bday_month", "bday_year", "greeting", "remind", "lead_days"]


def birthdays_differ(a: dict, b: dict) -> bool:
    """Both records have a birthday and they disagree (day, month, or a known year)."""
    if not (a["bday_day"] and b["bday_day"]):
        return False
    if (a["bday_day"], a["bday_month"]) != (b["bday_day"], b["bday_month"]):
        return True
    return bool(a["bday_year"] and b["bday_year"] and a["bday_year"] != b["bday_year"])


def move_member(conn, batch: int, member_id: int, to_household: int) -> None:
    """Move someone's record (birthday, notes, history) to another household where they live."""
    row = conn.execute("SELECT COALESCE(MAX(sort_order), -1) + 1 FROM members WHERE household_id=?",
                       (to_household,)).fetchone()
    audit.update(conn, batch, "members", member_id,
                 {"household_id": to_household, "status": "current", "sort_order": row[0]})


def merge_members(conn, batch: int, keep_id: int, drop_id: int, birthday_from: str = "") -> None:
    """Combine two records for the same person into one; the other goes to the Bin.

    The kept record fills its gaps from the other one. Birthday settings travel
    together: from whichever record has a birthday, or as chosen when both do
    and they disagree (birthday_from = "keep" or "drop").
    """
    if keep_id == drop_id:
        return
    keep, drop = get_member(conn, keep_id), get_member(conn, drop_id)
    if keep is None or drop is None or keep["deleted_at"] or drop["deleted_at"]:
        return
    changes: dict = {}
    if drop["bday_day"] and (not keep["bday_day"] or birthday_from == "drop"):
        changes.update({f: drop[f] for f in BIRTHDAY_FIELDS})
    elif (keep["bday_day"] and not keep["bday_year"] and drop["bday_year"]
          and (keep["bday_day"], keep["bday_month"]) == (drop["bday_day"], drop["bday_month"])):
        changes["bday_year"] = drop["bday_year"]
    if not keep["title"] and drop["title"]:
        changes["title"] = drop["title"]
    for f in ("xmas_gift", "bday_gift"):
        if not (keep.get(f) or "").strip() and (drop.get(f) or "").strip():
            changes[f] = drop[f]
    if not keep.get("relation") and drop.get("relation"):
        changes.update({"relation": drop["relation"], "relation_of": drop.get("relation_of") or "",
                        "relation_of_id": drop.get("relation_of_id")})
    if drop["notes"].strip() and drop["notes"].strip() not in keep["notes"]:
        changes["notes"] = _append_note(keep["notes"], drop["notes"].strip())
    if changes:
        audit.update(conn, batch, "members", keep_id, changes)

    # Carry across partnerships, name history, birthday card logs and member mailings.
    existing_partners = {
        (r["member_b"] if r["member_a"] == keep_id else r["member_a"]): r["id"]
        for r in conn.execute(
            "SELECT id, member_a, member_b FROM partnerships WHERE deleted_at IS NULL AND (member_a=? OR member_b=?)",
            (keep_id, keep_id),
        )
    }
    for p in conn.execute(
        "SELECT id, member_a, member_b FROM partnerships WHERE deleted_at IS NULL AND (member_a=? OR member_b=?)",
        (drop_id, drop_id),
    ).fetchall():
        other = p["member_b"] if p["member_a"] == drop_id else p["member_a"]
        if other == keep_id or other in existing_partners:
            # Same couple recorded twice: name changes linked to the duplicate follow the one we keep.
            kept_pid = existing_partners.get(other)
            if kept_pid:
                for nh in conn.execute("SELECT id FROM name_history WHERE partnership_id=? AND deleted_at IS NULL",
                                       (p["id"],)).fetchall():
                    audit.update(conn, batch, "name_history", nh["id"], {"partnership_id": kept_pid})
            audit.soft_delete(conn, batch, "partnerships", p["id"])
        else:
            col = "member_a" if p["member_a"] == drop_id else "member_b"
            audit.update(conn, batch, "partnerships", p["id"], {col: keep_id})
            existing_partners[other] = p["id"]
    for row in conn.execute(
        "SELECT id FROM name_history WHERE member_id=? AND deleted_at IS NULL", (drop_id,)
    ).fetchall():
        audit.update(conn, batch, "name_history", row["id"], {"member_id": keep_id})
    kept_years = {
        r["year"]
        for r in conn.execute(
            "SELECT year FROM birthday_cards WHERE member_id=? AND deleted_at IS NULL", (keep_id,)
        )
    }
    for row in conn.execute(
        "SELECT id, year FROM birthday_cards WHERE member_id=? AND deleted_at IS NULL", (drop_id,)
    ).fetchall():
        if row["year"] in kept_years:
            audit.soft_delete(conn, batch, "birthday_cards", row["id"])
        else:
            audit.update(conn, batch, "birthday_cards", row["id"], {"member_id": keep_id})
            kept_years.add(row["year"])
    for row in conn.execute(
        "SELECT id FROM mailing_recipients WHERE member_id=? AND deleted_at IS NULL", (drop_id,)
    ).fetchall():
        audit.update(conn, batch, "mailing_recipients", row["id"], {"member_id": keep_id})

    audit.soft_delete(conn, batch, "members", drop_id)


def add_tag(conn, batch: int, hid: int, tag: str) -> None:
    h = conn.execute("SELECT tags FROM households WHERE id=?", (hid,)).fetchone()
    if h is None:
        return
    audit.update(conn, batch, "households", hid, {"tags": tags_text(tags_list(h["tags"]) + [tag])})


def remove_tag(conn, batch: int, hid: int, tag: str) -> None:
    h = conn.execute("SELECT tags FROM households WHERE id=?", (hid,)).fetchone()
    if h is None:
        return
    keep = [t for t in tags_list(h["tags"]) if t.lower() != tag.lower()]
    audit.update(conn, batch, "households", hid, {"tags": tags_text(keep)})


def country_label(addr: dict | None) -> str:
    if not addr or is_uk(addr.get("country", "")):
        return "United Kingdom"
    return canonical_country(addr["country"])
