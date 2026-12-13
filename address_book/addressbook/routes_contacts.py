"""Home page, households, addresses and members."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from . import addresses, audit, birthdays, christmas, history, matching, quality, relationships, repo
from .db import get_settings, transaction
from .textutil import (display_name_for, envelope_names_unknown, greeting_names, join_names,
                       missing_titles, suggest_label_names, validate_date_parts, validate_iso_date)
from .web import current_user, get_db, redirect, render

router = APIRouter()


def season_year(today: date) -> int:
    return today.year - 1 if today.month == 1 else today.year


def _int_or_none(v) -> int | None:
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


def _household_fields(form) -> dict:
    fields = {k: (form.get(k) or "").strip() for k in
              ("display_name", "label_name", "surname", "phone", "email", "notes")}
    fields["tags"] = repo.tags_text(repo.tags_list(form.get("tags") or ""))
    fields["xmas_on_list"] = 1 if form.get("xmas_on_list") else 0
    method = form.get("xmas_method")
    fields["xmas_method"] = method if method in ("post", "hand") else None
    if not fields["display_name"]:
        fields["display_name"] = fields["surname"] or fields["label_name"] or "Unnamed household"
    return fields


def _address_fields(form) -> dict:
    return {f: (form.get(f) or "").strip() for f in repo.ADDRESS_FIELDS}


@router.post("/address/split")
async def address_split(request: Request):
    """Split a pasted one-line address into form fields (used by the address forms)."""
    form = await request.form()
    return JSONResponse(addresses.split_one_line(str(form.get("text") or "")[:500]))


def _member_fields(form) -> dict:
    kind = form.get("kind")
    if kind not in ("person", "pet"):
        kind = "person"
    status = form.get("status")
    if status not in repo.STATUSES:
        status = "current"
    greeting = form.get("greeting")
    if greeting not in repo.GREETINGS:
        greeting = "none" if kind == "pet" else "post"
    day, month, year = validate_date_parts(
        _int_or_none(form.get("bday_day")),
        _int_or_none(form.get("bday_month")),
        _int_or_none(form.get("bday_year")),
    )
    relation = form.get("relation") if form.get("relation") in repo.RELATIONS and kind == "person" else ""
    died = (None, None, None)
    if status == "deceased":
        died = validate_date_parts(_int_or_none(form.get("died_day")), _int_or_none(form.get("died_month")),
                                   _int_or_none(form.get("died_year")), allow_month_only=True)
        if died[2] is not None and died[2] > date.today().year:
            died = (None, None, None)  # not a date in the future
        elif died[2] is not None and None not in died and date(died[2], died[1], died[0]) > date.today():
            died = (None, None, None)
    lead = _int_or_none(form.get("lead_days"))
    if lead is not None:
        lead = max(0, min(365, lead))
    return {
        "kind": kind,
        "title": (form.get("title") or "").strip(),
        "first_name": (form.get("first_name") or "").strip(),
        "surname": (form.get("surname") or "").strip(),
        "species": (form.get("species") or "").strip() if kind == "pet" else "",
        "status": status,
        "bday_day": day,
        "bday_month": month,
        "bday_year": year,
        "greeting": greeting,
        "remind": 1 if form.get("remind") else 0,
        "lead_days": lead,
        "notes": (form.get("notes") or "").strip(),
        "xmas_gift": " ".join((form.get("xmas_gift") or "").split())[:repo.XMAS_GIFT_MAX] if kind == "person" else "",
        "bday_gift": " ".join((form.get("bday_gift") or "").split())[:repo.XMAS_GIFT_MAX] if kind == "person" else "",
        "relation": relation,
        "relation_of": " ".join((form.get("relation_of") or "").split())[:repo.RELATION_OF_MAX] if relation else "",
        "relation_of_id": None,
        "died_day": died[0], "died_month": died[1], "died_year": died[2],
    }


def _link_relation(conn, values: dict, member_id: int | None) -> None:
    """Point "whose godchild/godparent" at the person picked; their first name is kept for display."""
    if not values["relation"]:
        return
    person = repo.relation_person(conn, values.pop("_relation_pick", None), member_id)
    if person:
        values["relation_of_id"] = person["id"]
        values["relation_of"] = person["first_name"] or values["relation_of"]


def _household_or_404(conn, hid: int) -> dict:
    h = repo.get_household(conn, hid)
    if h is None:
        raise HTTPException(404, "Household not found")
    return h


# ------------------------------------------------------------------- home
@router.get("/")
def home(request: Request, conn=Depends(get_db)):
    today = date.today()
    settings = get_settings(conn)
    year = season_year(today)
    season = christmas.get_season(conn, year)
    xmas = None
    if season:
        recips = christmas.recipients(conn, season, settings)
        xmas = {"season": season, "summary": christmas.summary(recips),
                "deadlines": [d for d in christmas.deadline_banner(recips, today) if d["days"] >= 0][:2]}
    upcoming = birthdays.upcoming(conn, today, 30, settings)[:6]
    total = conn.execute("SELECT COUNT(*) FROM households WHERE deleted_at IS NULL AND archived=0").fetchone()[0]
    attention = len(quality.needing_attention(conn)) if total else 0
    return render(request, "home.html", year=year, xmas=xmas, upcoming=upcoming,
                  total=total, attention=attention,
                  show_start=today.month in (9, 10, 11, 12))


# ------------------------------------------------------------- households
@router.get("/households")
def households(request: Request, conn=Depends(get_db)):
    p = request.query_params
    rows = repo.search_households(conn, q=p.get("q", ""), tag=p.get("tag", ""), xmas=p.get("xmas", ""),
                                  method=p.get("method", ""), region=p.get("region", ""),
                                  archived=p.get("archived") == "1")
    quality.annotate(conn, rows)
    if p.get("attention") == "1":
        rows = [h for h in rows if h["attention"]]
    for h in rows:
        h["greeting"] = greeting_names(h["members"])
    return render(request, "households.html", rows=rows, tags=repo.all_tags(conn), params=p,
                  attention_count=len(quality.needing_attention(conn)))


SUGGEST_LIMIT = 8


@router.get("/search/suggest")
def search_suggest(request: Request, conn=Depends(get_db)):
    """Households matching what's typed in the header search box, for the drop-down list."""
    q = (request.query_params.get("q") or "").strip()[:100]
    if len(q) < 2:
        return JSONResponse({"q": q, "total": 0, "results": []})
    rows = repo.search_households(conn, q=q)
    results = []
    for h in rows[:SUGGEST_LIMIT]:
        addr = h["address"] or {}
        where = ", ".join(x for x in (addr.get("town"), addr.get("postcode")) if x)
        results.append({"id": int(h["id"]), "name": h["label_name"] or h["display_name"] or "(no name)",
                        "where": where})
    return JSONResponse({"q": q, "total": len(rows), "results": results})


@router.get("/households/new")
def household_new(request: Request):
    return render(request, "household_form.html", h=None, address={})


def _join_running_christmas(conn, batch: int, hid: int) -> int | None:
    """Put a household that's on the card list into this year's Christmas, if one has been started and
    they aren't already being sent a card. Returns the year, or None if nothing changed."""
    season = christmas.get_season(conn, season_year(date.today()))
    h = conn.execute("SELECT archived FROM households WHERE id=?", (hid,)).fetchone()
    if season is None or h is None or h["archived"]:
        return None
    r = christmas.household_recipient(conn, season["id"], hid)
    if r and r["sending"]:
        return None
    christmas.add_recipient(conn, batch, season["id"], hid)
    return season["year"]


@router.post("/households/new")
async def household_create(request: Request, conn=Depends(get_db)):
    form = await request.form()
    fields = _household_fields(form)
    joined = None
    with transaction(conn):
        batch = audit.start_batch(conn, current_user(request), f"Added {fields['display_name']}")
        hid = repo.create_household(conn, batch, fields, _address_fields(form))
        if fields.get("xmas_on_list"):
            joined = _join_running_christmas(conn, batch, hid)
    added = f" Added to Christmas {joined}." if joined else ""
    return redirect(request, f"/households/{hid}",
                    f"Household added.{added} Now add the people (and pets) who live there.")


XMAS_RECENT_YEARS = 2  # earlier years are folded away on the household page


@router.get("/households/{hid}")
def household_detail(request: Request, hid: int, conn=Depends(get_db)):
    h = _household_or_404(conn, hid)
    suggestions, untitled, unknown = [], [], False
    if request.query_params.get("suggest"):
        couple = _couple_here(conn, h)
        suggestions = suggest_label_names(h["surname"], h["members"], h["label_name"], couple)
        untitled = missing_titles(h["members"], h["label_name"], couple)
        unknown = envelope_names_unknown(h["label_name"], h["members"])
    quality.annotate(conn, [h])
    season = christmas.get_season(conn, season_year(date.today()))
    xmas_now = None
    xmas_history = christmas.household_history(conn, hid)
    if season and not h["archived"]:
        xmas_now = {"year": season["year"], "r": christmas.household_recipient(conn, season["id"], hid)}
        xmas_history = [y for y in xmas_history if y["year"] != season["year"]]
    return render(request, "household.html", h=h, greeting=greeting_names(h["members"]),
                  suggestions=suggestions, untitled=untitled, envelope_unknown=unknown,
                  xmas_now=xmas_now, xmas_history=xmas_history, recent_years=XMAS_RECENT_YEARS,
                  revisions=history.household_revisions(conn, hid),
                  extras=relationships.member_extras(conn, h["members"]))


@router.get("/households/{hid}/edit")
def household_edit(request: Request, hid: int, conn=Depends(get_db)):
    h = _household_or_404(conn, hid)
    return render(request, "household_form.html", h=h, address=h["address"] or {})


@router.post("/households/{hid}/edit")
async def household_update(request: Request, hid: int, conn=Depends(get_db)):
    h = _household_or_404(conn, hid)
    form = await request.form()
    fields = _household_fields(form)
    with transaction(conn):
        batch = audit.start_batch(conn, current_user(request), f"Edited {h['display_name']}")
        changed = repo.update_household(conn, batch, hid, fields)
        repo.correct_address(conn, batch, hid, _address_fields(form))
        joined = _join_running_christmas(conn, batch, hid) if "xmas_on_list" in changed and fields.get("xmas_on_list") else None
        empty = audit.discard_if_empty(conn, batch)
    suggest = "surname" in changed
    msg = "No changes" if empty else "Saved" + (f". Added to Christmas {joined}" if joined else "")
    return redirect(request, f"/households/{hid}" + ("?suggest=1" if suggest else ""), msg)


@router.get("/households/{hid}/move")
def household_move_form(request: Request, hid: int, conn=Depends(get_db)):
    h = _household_or_404(conn, hid)
    return render(request, "move_form.html", h=h, moved_on=date.today().isoformat())


@router.post("/households/{hid}/move")
async def household_move(request: Request, hid: int, conn=Depends(get_db)):
    h = _household_or_404(conn, hid)
    form = await request.form()
    addr = _address_fields(form)
    if not any(addr.values()):
        return redirect(request, f"/households/{hid}/move", "Enter the new address first")
    moved_on = validate_iso_date(form.get("moved_on")) or None
    with transaction(conn):
        batch = audit.start_batch(conn, current_user(request), f"{h['display_name']} moved house")
        repo.move_household(conn, batch, hid, addr, moved_on)
    return redirect(request, f"/households/{hid}", "New address saved. The old one is kept under previous addresses.")


@router.post("/households/{hid}/archive")
def household_archive(request: Request, hid: int, conn=Depends(get_db)):
    h = _household_or_404(conn, hid)
    new = 0 if h["archived"] else 1
    with transaction(conn):
        batch = audit.start_batch(conn, current_user(request),
                                  f"{'Archived' if new else 'Unarchived'} {h['display_name']}")
        audit.update(conn, batch, "households", hid, {"archived": new})
    return redirect(request, f"/households/{hid}", "Archived" if new else "Back in the address book")


@router.post("/households/{hid}/delete")
def household_delete(request: Request, hid: int, conn=Depends(get_db)):
    h = _household_or_404(conn, hid)
    with transaction(conn):
        batch = audit.start_batch(conn, current_user(request), f"Deleted {h['display_name']}")
        audit.soft_delete(conn, batch, "households", hid)
    return redirect(request, "/households", f"{h['display_name']} moved to the Bin")


def _couple_here(conn, h: dict) -> set[int] | None:
    """The ids of a recorded couple who both live in this household, if there is one."""
    here = {m["id"] for m in h["members"]}
    for mid, link in relationships.active_partners(conn).items():
        if mid in here and link["partner_id"] in here:
            return {mid, link["partner_id"]}
    return None


@router.post("/households/{hid}/titles")
async def household_titles(request: Request, hid: int, conn=Depends(get_db)):
    """Set titles (Mr, Mrs…) for people on the envelope, then show the suggestions again."""
    h = _household_or_404(conn, hid)
    form = await request.form()
    with transaction(conn):
        batch = audit.start_batch(conn, current_user(request), f"Titles for {h['display_name']}")
        for m in h["members"]:
            t = (form.get(f"title_{m['id']}") or "").strip()
            if t and t != (m["title"] or ""):
                audit.update(conn, batch, "members", m["id"], {"title": t})
        audit.discard_if_empty(conn, batch)
    return redirect(request, f"/households/{hid}?suggest=1")


@router.post("/households/{hid}/label-name")
async def household_label_name(request: Request, hid: int, conn=Depends(get_db)):
    h = _household_or_404(conn, hid)
    form = await request.form()
    label = (form.get("label_name") or "").strip()
    if label:
        with transaction(conn):
            batch = audit.start_batch(conn, current_user(request), f"Envelope name for {h['display_name']}")
            changes = {"label_name": label}
            if form.get("refresh_display"):
                changes["display_name"] = display_name_for(h["surname"], h["members"], label)
            audit.update(conn, batch, "households", hid, changes)
            audit.discard_if_empty(conn, batch)
    return redirect(request, f"/households/{hid}", "Envelope name updated")


@router.post("/households/{hid}/quality/fine")
async def quality_fine(request: Request, hid: int, conn=Depends(get_db)):
    """Mark one warning (form field 'key') or all open warnings (no key) as fine."""
    h = _household_or_404(conn, hid)
    form = await request.form()
    key = form.get("key")
    quality.annotate(conn, [h])
    chosen = [f for f in h["attention"] if not key or f["key"] == key]
    if chosen:
        with transaction(conn):
            what = f"“{chosen[0]['message']}”" if len(chosen) == 1 else f"{len(chosen)} warnings"
            batch = audit.start_batch(conn, current_user(request), f"{h['display_name']}: {what} marked as fine")
            for f in chosen:
                quality.dismiss(conn, batch, h, f)
            audit.discard_if_empty(conn, batch)
    if request.query_params.get("next") == "list":
        return redirect(request, "/households?attention=1", f"{h['label_name'] or h['display_name']}: marked as fine")
    return redirect(request, f"/households/{hid}", "Marked as fine. It'll come back if those details change")


@router.post("/households/{hid}/quality/recheck")
async def quality_recheck(request: Request, hid: int, conn=Depends(get_db)):
    h = _household_or_404(conn, hid)
    form = await request.form()
    with transaction(conn):
        batch = audit.start_batch(conn, current_user(request), f"{h['display_name']}: warning turned back on")
        quality.undismiss(conn, batch, h, form.get("key") or "")
        audit.discard_if_empty(conn, batch)
    return redirect(request, f"/households/{hid}", "Warning turned back on")


# ---------------------------------------------------------------- members
@router.get("/households/{hid}/members/new")
def member_new(request: Request, hid: int, conn=Depends(get_db)):
    h = _household_or_404(conn, hid)
    kind = request.query_params.get("kind", "person")
    return render(request, "member_form.html", h=h, m={"kind": kind, "surname": h["surname"],
                                                       "status": "current", "remind": 1 if kind == "person" else 0,
                                                       "greeting": "post" if kind == "person" else "none"},
                  people=repo.people_to_pick(conn))


@router.post("/households/{hid}/members/new")
async def member_create(request: Request, hid: int, conn=Depends(get_db)):
    h = _household_or_404(conn, hid)
    form = await request.form()
    m = _member_fields(form)
    if not m["first_name"]:
        return redirect(request, f"/households/{hid}/members/new", "Please enter a name")
    m["_relation_pick"] = form.get("relation_of_id")
    _link_relation(conn, m, None)
    with transaction(conn):
        batch = audit.start_batch(conn, current_user(request), f"Added {m['first_name']} to {h['display_name']}")
        repo.create_member(conn, batch, hid, m)
    suggest = "?suggest=1" if m["kind"] == "person" else ""
    return redirect(request, f"/households/{hid}{suggest}", f"Added {m['first_name']}")


@router.get("/members/{mid}/edit")
def member_edit(request: Request, mid: int, conn=Depends(get_db)):
    m = repo.get_member(conn, mid)
    if m is None or m["deleted_at"]:
        raise HTTPException(404)
    h = _household_or_404(conn, m["household_id"])
    whose = repo.relation_person(conn, m.get("relation_of_id"), mid)
    return render(request, "member_form.html", h=h, m=m, people=repo.people_to_pick(conn, exclude=mid),
                  whose=whose, related=repo.related_to(conn, mid),
                  partnerships=relationships.partnerships_of(conn, mid),
                  previous_names=relationships.previous_names(conn, mid))


@router.post("/members/{mid}/edit")
async def member_update(request: Request, mid: int, conn=Depends(get_db)):
    m = repo.get_member(conn, mid)
    if m is None or m["deleted_at"]:
        raise HTTPException(404)
    form = await request.form()
    values = _member_fields(form)
    if not values["first_name"]:
        return redirect(request, f"/members/{mid}/edit", "Please enter a name")
    values["_relation_pick"] = form.get("relation_of_id")
    _link_relation(conn, values, mid)
    with transaction(conn):
        batch = audit.start_batch(conn, current_user(request), f"Edited {repo.member_name(m)}")
        changed = repo.update_member(conn, batch, mid, values)
        if "first_name" in changed:
            # Their godchildren and godparents show their first name.
            for r in repo.related_to(conn, mid):
                audit.update(conn, batch, "members", r["id"], {"relation_of": values["first_name"]})
        audit.discard_if_empty(conn, batch)
    suggest = values["kind"] == "person" and bool({"status", "first_name", "surname", "title"} & set(changed))
    return redirect(request, f"/households/{m['household_id']}" + ("?suggest=1" if suggest else ""),
                    "Saved" if changed else "No changes")


@router.get("/members/{mid}/split")
def member_split_form(request: Request, mid: int, conn=Depends(get_db)):
    m = repo.get_member(conn, mid)
    if m is None or m["deleted_at"] or m["kind"] != "person":
        raise HTTPException(404)
    h = _household_or_404(conn, m["household_id"])
    others = [o for o in h["members"] if o["id"] != mid and o["status"] == "current"]
    options = suggest_label_names(m["surname"], [m]) or [" ".join(p for p in (m["first_name"], m["surname"]) if p)]
    suggested = options[0]
    season = christmas.get_season(conn, season_year(date.today()))
    existing = matching.elsewhere(m, h, repo.all_households(conn))
    return render(request, "split_form.html", h=h, m=m, others=others, suggested=suggested, options=options,
                  season=season,
                  existing=existing, where=quality.where)


@router.post("/members/{mid}/split")
async def member_split(request: Request, mid: int, conn=Depends(get_db)):
    m = repo.get_member(conn, mid)
    if m is None or m["deleted_at"] or m["kind"] != "person":
        raise HTTPException(404)
    h = _household_or_404(conn, m["household_id"])
    form = await request.form()
    also = [int(x) for x in form.getlist("also") if x.isdigit()]
    also = [o["id"] for o in h["members"] if o["id"] in also and o["id"] != mid]
    surname = (form.get("surname") or m["surname"] or "").strip()
    label = (form.get("label_name") or "").strip() or " ".join(
        p for p in (m["title"], m["first_name"], surname) if p)
    movers = [m] + [o for o in h["members"] if o["id"] in also]
    xmas_method = form.get("xmas_method")
    fields = {
        "label_name": label, "surname": surname,
        "display_name": display_name_for(surname, [{**x, "status": "current"} for x in movers], label),
        "xmas_on_list": 1 if form.get("xmas_on_list") else 0,
        "xmas_method": xmas_method if xmas_method in ("post", "hand") else "post",
        "person_surname": surname,
    }
    with transaction(conn):
        batch = audit.start_batch(conn, current_user(request),
                                  f"{m['first_name']} moved out of {h['display_name']} into their own household")
        hid = repo.split_off(conn, batch, [mid] + also, fields, _address_fields(form),
                             keep_note=bool(form.get("keep_note")))
        added = ""
        season = christmas.get_season(conn, season_year(date.today()))
        if season and fields["xmas_on_list"]:
            christmas.add_recipient(conn, batch, season["id"], hid)
            added = f" Added to Christmas {season['year']}."
    return redirect(request, f"/households/{hid}?suggest=1",
                    f"New household for {m['first_name']}.{added} You can undo this from History.")


def _elsewhere_people(conn, h: dict, oid: int) -> tuple[dict, list[dict]]:
    """The other household, and the people here who may also be listed there."""
    hh = repo.all_households(conn)
    other = next((o for o in hh if o["id"] == oid), None)
    if other is None:
        raise HTTPException(404)
    names = {x["id"]: matching.household_names(x) for x in hh}
    people = []
    for m in h["members"]:
        for c in matching.elsewhere(m, h, hh, names):
            if c["household"]["id"] == oid:
                people.append({"member": m, "twin": c["twin"], "how": c["how"],
                               "bday_conflict": bool(c["twin"]) and repo.birthdays_differ(m, c["twin"])})
    return other, people


@router.get("/households/{hid}/elsewhere/{oid}")
def elsewhere_form(request: Request, hid: int, oid: int, conn=Depends(get_db)):
    h = _household_or_404(conn, hid)
    other, people = _elsewhere_people(conn, h, oid)
    if not people:
        return redirect(request, f"/households/{hid}", "Nothing left to sort out there")
    only = _int_or_none(request.query_params.get("m"))
    return render(request, "elsewhere.html", h=h, other=other, people=people, only=only, where=quality.where)


@router.post("/households/{hid}/elsewhere/{oid}")
async def elsewhere_save(request: Request, hid: int, oid: int, conn=Depends(get_db)):
    """Move or combine people listed in two households; anyone left is 'different people'."""
    h = _household_or_404(conn, hid)
    other, people = _elsewhere_people(conn, h, oid)
    form = await request.form()
    done = []
    with transaction(conn):
        batch = audit.start_batch(conn, current_user(request),
                                  f"Sorted out people listed at both {quality.where(h)} and {quality.where(other)}")
        for p in people:
            m, twin = p["member"], p["twin"]
            act = form.get(f"act_{m['id']}") or "stay"
            bday = form.get(f"bday_{m['id']}") or ""
            if act == "move" and twin is None:
                repo.move_member(conn, batch, m["id"], oid)
            elif act == "keep_there" and twin:
                repo.merge_members(conn, batch, twin["id"], m["id"], "drop" if bday == "here" else "keep")
            elif act == "keep_here" and twin:
                repo.merge_members(conn, batch, m["id"], twin["id"], "drop" if bday == "there" else "keep")
            else:
                continue
            done.append((m["first_name"], act))
        # Whoever is left over: the user has said they're different people.
        h_now = repo.get_household(conn, hid)
        quality.annotate(conn, [h_now])
        for f in h_now["attention"]:
            if f["key"] == f"elsewhere:{oid}":
                quality.dismiss(conn, batch, h_now, f)
        audit.discard_if_empty(conn, batch)
    if not done:
        return redirect(request, f"/households/{hid}", "OK, they're different people. Marked as fine")
    moved = [n for n, a in done if a != "keep_here"]
    kept = [n for n, a in done if a == "keep_here"]
    msg = []
    if moved:
        msg.append(f"{join_names(moved)} now only listed at {other['label_name'] or other['display_name']}.")
    if kept:
        msg.append(f"{join_names(kept)} now only listed here.")
    # Someone left this household, so offer to update its envelope name.
    return redirect(request, f"/households/{hid}" + ("?suggest=1" if moved else ""),
                    " ".join(msg) + " You can undo this from History.")


@router.post("/members/{mid}/delete")
def member_delete(request: Request, mid: int, conn=Depends(get_db)):
    m = repo.get_member(conn, mid)
    if m is None or m["deleted_at"]:
        raise HTTPException(404)
    with transaction(conn):
        batch = audit.start_batch(conn, current_user(request), f"Removed {repo.member_name(m)}")
        audit.soft_delete(conn, batch, "members", mid)
        audit.discard_if_empty(conn, batch)
    return redirect(request, f"/households/{m['household_id']}?suggest=1",
                    f"Removed {m['first_name']} (it's in the Bin if that was a mistake)")
