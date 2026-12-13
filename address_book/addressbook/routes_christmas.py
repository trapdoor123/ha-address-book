"""Christmas seasons and birthdays."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from . import audit, birthdays, christmas, relationships, repo
from .db import get_settings, transaction
from .routes_contacts import _join_running_christmas, season_year
from .textutil import validate_date_parts
from .web import current_user, get_db, redirect, render, safe_redirect_path

router = APIRouter()
TOGGLE_FIELDS = {"written", "sent", "received", "label_printed", "sending"}
SHOW_FILTERS = {"todo", "hand", "post", "all", "received", "gifts"}


def _int(v, default: int, lo: int | None = None, hi: int | None = None) -> int:
    try:
        val = int(v)
    except (TypeError, ValueError):
        return default
    if lo is not None:
        val = max(lo, val)
    if hi is not None:
        val = min(hi, val)
    return val


def _int_in(v, lo: int, hi: int) -> int | None:
    """A whole number from a form field, or None if it's missing or outside lo..hi."""
    try:
        val = int(str(v).strip())
    except (TypeError, ValueError):
        return None
    return val if lo <= val <= hi else None


def _valid_year(year: int) -> int:
    if not (1900 <= year <= 2100):
        raise HTTPException(400, "Invalid year")
    return year


@router.get("/christmas")
def christmas_index(request: Request):
    return redirect(request, f"/christmas/{season_year(date.today())}")


@router.get("/christmas/{year}")
def season_view(request: Request, year: int, conn=Depends(get_db)):
    _valid_year(year)
    settings = get_settings(conn)
    season = christmas.get_season(conn, year)
    all_seasons = christmas.seasons(conn)
    if season is None:
        on_list = conn.execute("SELECT COUNT(*) FROM households WHERE deleted_at IS NULL AND archived=0"
                               " AND xmas_on_list=1").fetchone()[0]
        return render(request, "christmas_start.html", year=year, on_list=on_list, seasons=all_seasons)
    recips = christmas.recipients(conn, season, settings)
    default_show = "todo" if year >= date.today().year else "all"
    show = request.query_params.get("show", default_show)
    if show not in SHOW_FILTERS:
        show = default_show
    sending = [r for r in recips if r["sending"]]
    filters = {
        "todo": [r for r in sending if not r["sent"]],
        "hand": [r for r in sending if r["method"] == "hand"],
        "post": [r for r in sending if r["method"] == "post"],
        "all": sending,
        "received": [r for r in recips if r["received"]],
        "gifts": [r for r in sending if r["gifts"]],
    }
    shown = filters[show]
    find = (request.query_params.get("find") or "").strip()[:100]
    if find:
        # Finding someone looks through everyone in this year's list, whichever filter is chosen.
        words = find.lower().split()
        shown = [r for r in recips if all(w in _find_text(r) for w in words)]
    groups = [
        ("Overseas post", sorted([r for r in shown if r["method"] == "post" and r["region"] != "uk"],
                                 key=lambda r: (r["deadline"] or {}).get("date", "9"))),
        ("UK post", [r for r in shown if r["method"] == "post" and r["region"] == "uk"]),
        ("By hand", [r for r in shown if r["method"] != "post"]),
    ]
    if show == "received" and not find:
        groups = [("Cards received", shown)]
    on_list_ids = {r["household_id"] for r in recips}
    others = [h for h in repo.all_households(conn, include_archived=False) if h["id"] not in on_list_ids]
    # For the "Add to this year" picker: what's shown, and what typing can match.
    pick = [{"id": int(h["id"]), "name": h["label_name"] or h["display_name"],
             "where": ", ".join(x for x in ((h["address"] or {}).get("town"), (h["address"] or {}).get("postcode")) if x),
             "find": " ".join([h["label_name"] or "", h["display_name"] or "", h["surname"] or "",
                               (h["address"] or {}).get("town") or "", (h["address"] or {}).get("postcode") or "",
                               *[(m["first_name"] or "") + " " + (m["surname"] or "") for m in h["members"]]]).lower()}
            for h in others]
    return render(request, "christmas.html", year=year, season=season, summary=christmas.summary(recips),
                  deadlines=christmas.deadline_banner(recips, date.today()),
                  missing=christmas.missing_deadlines(recips), groups=groups, show=show, find=find,
                  counts={k: len(v) for k, v in filters.items()}, others=others, pick=pick, seasons=all_seasons,
                  is_current=year >= date.today().year - (1 if date.today().month == 1 else 0))


@router.post("/christmas/{year}/start")
def season_start(request: Request, year: int, conn=Depends(get_db)):
    _valid_year(year)
    with transaction(conn):
        batch = audit.start_batch(conn, current_user(request), f"Started Christmas {year}")
        christmas.start_season(conn, batch, year)
        audit.discard_if_empty(conn, batch)
    return redirect(request, f"/christmas/{year}", f"Christmas {year} started from your card list")


@router.post("/christmas/r/{rid}/toggle/{field}")
async def toggle(request: Request, rid: int, field: str, conn=Depends(get_db)):
    if field not in TOGGLE_FIELDS:
        raise HTTPException(400)
    r = conn.execute("SELECT r.*, m.year FROM mailing_recipients r JOIN mailings m ON m.id=r.mailing_id"
                     " WHERE r.id=? AND r.deleted_at IS NULL AND m.deleted_at IS NULL", (rid,)).fetchone()
    if r is None:
        raise HTTPException(404)
    new = 0 if r[field] else 1
    changes = {field: new}
    if field == "sent" and new:
        changes["written"] = 1
    with transaction(conn):
        batch = audit.start_batch(conn, current_user(request), f"Christmas {r['year']}: {field} {'on' if new else 'off'}")
        audit.update(conn, batch, "mailing_recipients", rid, changes)
        audit.discard_if_empty(conn, batch)
    if "application/json" in request.headers.get("accept", ""):
        return JSONResponse({"field": field, "value": new, "written": changes.get("written")})
    if request.query_params.get("next"):
        return redirect(request, safe_redirect_path(request.query_params.get("next"), f"/christmas/{r['year']}"))
    return redirect(request, f"/christmas/{r['year']}" + _keep(request))


@router.post("/members/{mid}/birthday")
async def member_birthday(request: Request, mid: int, conn=Depends(get_db)):
    """Add a birthday from the "No birthday" list, without the full person form."""
    m = repo.get_member(conn, mid)
    if m is None or m["deleted_at"]:
        raise HTTPException(404)
    form = await request.form()
    back = f"/birthdays?view=missing#h{int(m['household_id'])}"
    year_text = (form.get("year") or "").strip()
    year = _int_in(year_text, 1850, date.today().year)
    day, month, year = validate_date_parts(_int_in(form.get("day"), 1, 31), _int_in(form.get("month"), 1, 12), year)
    if day is None or (year_text and year is None):
        return redirect(request, back, f"That isn't a date: {m['first_name']}'s birthday wasn't saved")
    changes = {"bday_day": day, "bday_month": month}
    if year is not None:
        changes["bday_year"] = year
    with transaction(conn):
        batch = audit.start_batch(conn, current_user(request), f"Birthday for {repo.member_name(m)}")
        audit.update(conn, batch, "members", mid, changes)
        audit.discard_if_empty(conn, batch)
    return redirect(request, back, f"Saved {m['first_name']}'s birthday")


@router.post("/birthdays/{mid}/{year}/sent")
async def birthday_card_sent(request: Request, mid: int, year: int, conn=Depends(get_db)):
    """Tick (or untick) a birthday card as sent for that year's birthday."""
    _valid_year(year)
    m = repo.get_member(conn, mid)
    if m is None or m["deleted_at"]:
        raise HTTPException(404)
    with transaction(conn):
        batch = audit.start_batch(conn, current_user(request), f"Birthday card for {m['first_name']} ({year})")
        new = birthdays.toggle_card_sent(conn, batch, mid, year)
    if "application/json" in request.headers.get("accept", ""):
        return JSONResponse({"value": int(new)})
    back = safe_redirect_path(request.query_params.get("next"), "/birthdays")
    return redirect(request, back)


def _find_text(r: dict) -> str:
    """Everything a search on the Christmas list can match for one card: names, people, town, postcode."""
    h = r["household"]
    a = h.get("address") or {}
    people = [f"{m.get('first_name') or ''} {m.get('surname') or ''}" for m in h.get("members") or []]
    return " ".join([h.get("label_name") or "", h.get("display_name") or "", h.get("surname") or "",
                     a.get("town") or "", a.get("postcode") or "", r.get("greeting") or "", *people]).lower()


def _keep(request: Request) -> str:
    show = request.query_params.get("show")
    return f"?show={show}" if show in SHOW_FILTERS else ""


@router.post("/christmas/r/{rid}/method")
async def set_method(request: Request, rid: int, conn=Depends(get_db)):
    form = await request.form()
    method = form.get("method")
    r = conn.execute("SELECT r.*, m.year FROM mailing_recipients r JOIN mailings m ON m.id=r.mailing_id"
                     " WHERE r.id=? AND r.deleted_at IS NULL AND m.deleted_at IS NULL", (rid,)).fetchone()
    if r is None or method not in ("hand", "post"):
        raise HTTPException(400)
    changes = {"method": method}
    if method != r["method"] and r["label_printed"]:
        changes["label_printed"] = 0  # a hand-delivered label has no address, and a posted one isn't needed
    with transaction(conn):
        batch = audit.start_batch(conn, current_user(request), f"Christmas {r['year']}: delivery {method}")
        audit.update(conn, batch, "mailing_recipients", rid, changes)
        if form.get("remember"):
            audit.update(conn, batch, "households", r["household_id"], {"xmas_method": method})
        audit.discard_if_empty(conn, batch)
    h = conn.execute("SELECT label_name, display_name FROM households WHERE id=?", (r["household_id"],)).fetchone()
    msg = None
    if method != r["method"]:
        msg = f"{h['label_name'] or h['display_name']}: {'posting' if method == 'post' else 'delivering by hand'} this year"
    return redirect(request, f"/christmas/{r['year']}" + _keep(request) + f"#r{rid}", msg)


@router.post("/christmas/{year}/add")
async def season_add(request: Request, year: int, conn=Depends(get_db)):
    _valid_year(year)
    form = await request.form()
    hid = _int(form.get("household_id"), 0)
    received_only = form.get("mode") == "received"
    season = christmas.get_season(conn, year)
    if season is None:
        raise HTTPException(404)
    h = repo.get_household(conn, hid) if hid else None
    if h is None or h.get("deleted_at"):
        return redirect(request, f"/christmas/{year}#add", "Choose a household to add")
    with transaction(conn):
        label = f"Christmas {year}: {'card received from' if received_only else 'added'} {h['display_name']}"
        batch = audit.start_batch(conn, current_user(request), label)
        rid = christmas.add_recipient(conn, batch, season["id"], hid, sending=not received_only, received=received_only)
        if not received_only and form.get("remember"):
            audit.update(conn, batch, "households", hid, {"xmas_on_list": 1})
        audit.discard_if_empty(conn, batch)
    if form.get("next"):
        msg = (f"Card from {h['display_name']} marked as received" if received_only
               else f"Added to Christmas {year}")
        return redirect(request, safe_redirect_path(form.get("next"), f"/christmas/{year}"), msg)
    name = h["label_name"] or h["display_name"]
    if received_only:
        return redirect(request, f"/christmas/{year}?show=received#r{rid}", f"Card from {name} marked as received")
    return redirect(request, f"/christmas/{year}#r{rid}", f"Added {name} to Christmas {year}")


@router.get("/christmas/{year}/review")
def season_review(request: Request, year: int, conn=Depends(get_db)):
    _valid_year(year)
    season = christmas.get_season(conn, year)
    if season is None:
        raise HTTPException(404)
    recips = christmas.recipients(conn, season, get_settings(conn))
    sent_not_received, received_not_sent = christmas.review(recips)
    return render(request, "christmas_review.html", year=year, season=season,
                  sent_not_received=sent_not_received, received_not_sent=received_not_sent)


@router.post("/christmas/list/{hid}")
async def set_on_list(request: Request, hid: int, conn=Depends(get_db)):
    form = await request.form()
    on = 1 if form.get("on") == "1" else 0
    h = repo.get_household(conn, hid)
    if h is None:
        raise HTTPException(404)
    with transaction(conn):
        batch = audit.start_batch(conn, current_user(request),
                                  f"{'Added' if on else 'Removed'} {h['display_name']} {'to' if on else 'from'} the card list")
        audit.update(conn, batch, "households", hid, {"xmas_on_list": on})
        joined = _join_running_christmas(conn, batch, hid) if on else None
        audit.discard_if_empty(conn, batch)
    back = safe_redirect_path(form.get("back"), f"/households/{hid}")
    return redirect(request, back, "Card list updated" + (f". Added to Christmas {joined}" if joined else ""))


@router.post("/christmas/{year}/labels")
async def season_labels(request: Request, year: int, conn=Depends(get_db)):
    _valid_year(year)
    season = christmas.get_season(conn, year)
    if season is None:
        raise HTTPException(404)
    form = await request.form()
    method = form.get("method") if form.get("method") in ("post", "hand", "overseas") else "post"
    recips = christmas.recipients(conn, season, get_settings(conn))
    if method == "hand":
        # Hand-delivered cards don't need an address, so by default their labels carry just the name.
        todo = [r for r in recips if christmas.needs_label(r, "hand")]
        todo.sort(key=lambda r: (r["household"]["surname"] or "").lower())
        if not todo:
            return redirect(request, f"/christmas/{year}", "Every hand-delivered card still to give has a label")
        items = ",".join(f"r:{r['id']}" for r in todo)
        return redirect(request, "/labels/prepare", items=items, title=f"Christmas {year}, by hand", names="1")
    todo = [r for r in recips if christmas.needs_label(r, "post") and (method == "post" or r["region"] != "uk")]
    todo.sort(key=lambda r: (r["region"] == "uk", (r["household"]["surname"] or "").lower()))
    if not todo:
        return redirect(request, f"/christmas/{year}", "Every card still to post has a label")
    items = ",".join(f"r:{r['id']}" for r in todo)
    return redirect(request, "/labels/prepare", items=items,
                    title=f"Christmas {year}, {'overseas' if method == 'overseas' else 'by post'}")


RESET_CHOICES = {"post": ("post",), "hand": ("hand",), "all": ("post", "hand")}


@router.post("/christmas/{year}/labels/reset")
async def season_labels_reset(request: Request, year: int, conn=Depends(get_db)):
    """Mark this season's printed labels as not printed, so they can be printed again.
    Only the label marks change: written, sent and received ticks stay as they are."""
    _valid_year(year)
    season = christmas.get_season(conn, year)
    if season is None:
        raise HTTPException(404)
    form = await request.form()
    methods = RESET_CHOICES.get(form.get("which") or "")
    if methods is None:
        return redirect(request, f"/christmas/{year}", "Choose which labels to print again")
    rows = [r["id"] for r in conn.execute(
        "SELECT id, method FROM mailing_recipients WHERE mailing_id=? AND deleted_at IS NULL AND label_printed=1",
        (season["id"],)) if r["method"] in methods]
    if not rows:
        return redirect(request, f"/christmas/{year}", "No printed labels to reset")
    what = {"post": "posted", "hand": "hand-delivered", "all": "all"}[form.get("which")]
    with transaction(conn):
        batch = audit.start_batch(conn, current_user(request), f"Christmas {year}: print {what} labels again")
        for rid in rows:
            audit.update(conn, batch, "mailing_recipients", rid, {"label_printed": 0})
    n = len(rows)
    return redirect(request, f"/christmas/{year}",
                    f"{n} label{'s' if n != 1 else ''} ready to print again. Undo it in History if that was a mistake")


# --------------------------------------------------------------- birthdays
@router.get("/birthdays")
def birthdays_view(request: Request, conn=Depends(get_db)):
    settings = get_settings(conn)
    view = request.query_params.get("view", "upcoming")
    days = _int(request.query_params.get("days"), 60, 1, 366)
    missing = birthdays.missing_count(conn)
    if view == "missing":
        return render(request, "birthdays.html", view=view, days=days, missing=missing,
                      groups=birthdays.missing(conn))
    if view == "months":
        return render(request, "birthdays.html", view=view, months=birthdays.by_month(conn), days=days,
                      missing=missing)
    items = birthdays.upcoming(conn, date.today(), days, settings)
    anniversaries = relationships.upcoming_anniversaries(conn, date.today(), days)
    return render(request, "birthdays.html", view=view, items=items, days=days, missing=missing,
                  anniversaries=anniversaries)
