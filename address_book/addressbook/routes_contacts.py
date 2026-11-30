"""Home page, households, addresses and members."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request

from . import audit, birthdays, christmas, history, repo
from .db import get_settings, transaction
from .textutil import display_name_for, greeting_names, suggest_label_names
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
    fields["xmas_method"] = form.get("xmas_method") or None
    if not fields["display_name"]:
        fields["display_name"] = fields["surname"] or fields["label_name"] or "Unnamed household"
    return fields


def _address_fields(form) -> dict:
    return {f: (form.get(f) or "").strip() for f in repo.ADDRESS_FIELDS}


def _member_fields(form) -> dict:
    kind = form.get("kind") or "person"
    m = {
        "kind": kind,
        "title": (form.get("title") or "").strip(),
        "first_name": (form.get("first_name") or "").strip(),
        "surname": (form.get("surname") or "").strip(),
        "species": (form.get("species") or "").strip() if kind == "pet" else "",
        "status": form.get("status") or "current",
        "bday_day": _int_or_none(form.get("bday_day")),
        "bday_month": _int_or_none(form.get("bday_month")),
        "bday_year": _int_or_none(form.get("bday_year")),
        "greeting": form.get("greeting") or ("none" if kind == "pet" else "post"),
        "remind": 1 if form.get("remind") else 0,
        "lead_days": _int_or_none(form.get("lead_days")),
        "notes": (form.get("notes") or "").strip(),
    }
    if not (m["bday_day"] and m["bday_month"]):
        m["bday_day"] = m["bday_month"] = None
    return m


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
    counts = conn.execute(
        "SELECT COUNT(*) AS total, SUM(CASE WHEN tags LIKE ? THEN 1 ELSE 0 END) AS checks"
        " FROM households WHERE deleted_at IS NULL AND archived=0", (f"%{repo.CHECK_TAG}%",)).fetchone()
    hidden_count = conn.execute("SELECT COUNT(*) FROM households WHERE deleted_at IS NULL AND tags LIKE ?",
                                (f"%{repo.HIDDEN_TAG}%",)).fetchone()[0]
    return render(request, "home.html", year=year, xmas=xmas, upcoming=upcoming,
                  total=counts["total"] or 0, checks=counts["checks"] or 0, hidden_count=hidden_count,
                  show_start=today.month in (9, 10, 11, 12))


# ------------------------------------------------------------- households
@router.get("/households")
def households(request: Request, conn=Depends(get_db)):
    p = request.query_params
    rows = repo.search_households(conn, q=p.get("q", ""), tag=p.get("tag", ""), xmas=p.get("xmas", ""),
                                  method=p.get("method", ""), region=p.get("region", ""),
                                  archived=p.get("archived") == "1", check=p.get("check") == "1")
    for h in rows:
        h["greeting"] = greeting_names(h["members"])
    return render(request, "households.html", rows=rows, tags=repo.all_tags(conn), params=p)


@router.get("/households/new")
def household_new(request: Request):
    return render(request, "household_form.html", h=None, address={})


@router.post("/households/new")
async def household_create(request: Request, conn=Depends(get_db)):
    form = await request.form()
    fields = _household_fields(form)
    with transaction(conn):
        batch = audit.start_batch(conn, current_user(request), f"Added {fields['display_name']}")
        hid = repo.create_household(conn, batch, fields, _address_fields(form))
    return redirect(request, f"/households/{hid}", "Household added. Now add the people (and pets) who live there.")


@router.get("/households/{hid}")
def household_detail(request: Request, hid: int, conn=Depends(get_db)):
    h = _household_or_404(conn, hid)
    suggestions = []
    if request.query_params.get("suggest"):
        suggestions = suggest_label_names(h["surname"], h["members"], h["label_name"])
    return render(request, "household.html", h=h, greeting=greeting_names(h["members"]),
                  suggestions=suggestions, xmas_history=christmas.household_history(conn, hid),
                  revisions=history.household_revisions(conn, hid))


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
        empty = audit.discard_if_empty(conn, batch)
    suggest = "surname" in changed
    return redirect(request, f"/households/{hid}" + ("?suggest=1" if suggest else ""),
                    "No changes" if empty else "Saved")


@router.get("/households/{hid}/move")
def household_move_form(request: Request, hid: int, conn=Depends(get_db)):
    h = _household_or_404(conn, hid)
    return render(request, "move_form.html", h=h, moved_on=date.today().isoformat())


@router.post("/households/{hid}/move")
async def household_move(request: Request, hid: int, conn=Depends(get_db)):
    h = _household_or_404(conn, hid)
    form = await request.form()
    with transaction(conn):
        batch = audit.start_batch(conn, current_user(request), f"{h['display_name']} moved house")
        repo.move_household(conn, batch, hid, _address_fields(form), form.get("moved_on") or None)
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


@router.post("/households/{hid}/checked")
def household_checked(request: Request, hid: int, conn=Depends(get_db)):
    h = _household_or_404(conn, hid)
    with transaction(conn):
        batch = audit.start_batch(conn, current_user(request), f"Checked {h['display_name']}")
        repo.remove_tag(conn, batch, hid, repo.CHECK_TAG)
        audit.discard_if_empty(conn, batch)
    nxt = request.query_params.get("next")
    if nxt == "list":
        return redirect(request, "/households?check=1", f"{h['display_name']} marked as checked")
    return redirect(request, f"/households/{hid}", "Marked as checked")


# ---------------------------------------------------------------- members
@router.get("/households/{hid}/members/new")
def member_new(request: Request, hid: int, conn=Depends(get_db)):
    h = _household_or_404(conn, hid)
    kind = request.query_params.get("kind", "person")
    return render(request, "member_form.html", h=h, m={"kind": kind, "surname": h["surname"],
                                                       "status": "current", "remind": 1 if kind == "person" else 0,
                                                       "greeting": "post" if kind == "person" else "none"})


@router.post("/households/{hid}/members/new")
async def member_create(request: Request, hid: int, conn=Depends(get_db)):
    h = _household_or_404(conn, hid)
    form = await request.form()
    m = _member_fields(form)
    if not m["first_name"]:
        return redirect(request, f"/households/{hid}/members/new", "Please enter a name")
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
    return render(request, "member_form.html", h=h, m=m)


@router.post("/members/{mid}/edit")
async def member_update(request: Request, mid: int, conn=Depends(get_db)):
    m = repo.get_member(conn, mid)
    if m is None:
        raise HTTPException(404)
    form = await request.form()
    values = _member_fields(form)
    with transaction(conn):
        batch = audit.start_batch(conn, current_user(request), f"Edited {repo.member_name(m)}")
        changed = repo.update_member(conn, batch, mid, values)
        audit.discard_if_empty(conn, batch)
    suggest = values["kind"] == "person" and bool({"status", "first_name", "surname", "title"} & set(changed))
    return redirect(request, f"/households/{m['household_id']}" + ("?suggest=1" if suggest else ""),
                    "Saved" if changed else "No changes")


@router.post("/members/{mid}/delete")
def member_delete(request: Request, mid: int, conn=Depends(get_db)):
    m = repo.get_member(conn, mid)
    if m is None:
        raise HTTPException(404)
    with transaction(conn):
        batch = audit.start_batch(conn, current_user(request), f"Removed {repo.member_name(m)}")
        audit.soft_delete(conn, batch, "members", mid)
    return redirect(request, f"/households/{m['household_id']}?suggest=1",
                    f"Removed {m['first_name']} (it's in the Bin if that was a mistake)")


# ------------------------------------------------- review hidden import rows
def _hidden_households(conn) -> list[dict]:
    rows = [h for h in repo.all_households(conn)
            if repo.HIDDEN_TAG.lower() in [t.lower() for t in h["tag_list"]]]
    for h in rows:
        h["greeting"] = greeting_names(h["members"])
        hist = christmas.household_history(conn, h["id"])
        h["last_sent"] = next((y["year"] for y in hist if y["sent"]), None)
        h["last_received"] = next((y["year"] for y in hist if y["received"]), None)
    return rows


@router.get("/review/hidden")
def review_hidden(request: Request, conn=Depends(get_db)):
    return render(request, "review_hidden.html", rows=_hidden_households(conn))


@router.post("/households/{hid}/hidden-review")
async def hidden_review_action(request: Request, hid: int, conn=Depends(get_db)):
    h = _household_or_404(conn, hid)
    form = await request.form()
    action = form.get("action")
    labels = {"keep": "Kept", "archive": "Left archived", "delete": "Deleted"}
    if action not in labels:
        raise HTTPException(400)
    with transaction(conn):
        batch = audit.start_batch(conn, current_user(request), f"{labels[action]} {h['display_name']} (hidden row review)")
        repo.remove_tag(conn, batch, hid, repo.HIDDEN_TAG)
        if action == "keep":
            audit.update(conn, batch, "households", hid, {"archived": 0})
        elif action == "delete":
            audit.soft_delete(conn, batch, "households", hid)
    return redirect(request, "/review/hidden", f"{labels[action]}: {h['label_name'] or h['display_name']}")


@router.post("/review/hidden/archive-rest")
def hidden_review_rest(request: Request, conn=Depends(get_db)):
    rows = _hidden_households(conn)
    with transaction(conn):
        batch = audit.start_batch(conn, current_user(request), f"Left {len(rows)} hidden rows archived")
        for h in rows:
            repo.remove_tag(conn, batch, h["id"], repo.HIDDEN_TAG)
        audit.discard_if_empty(conn, batch)
    return redirect(request, "/", f"Done. {len(rows)} left archived; you'll find them under More → Archived households.")
