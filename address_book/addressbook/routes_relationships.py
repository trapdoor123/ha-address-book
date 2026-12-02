"""Marriages, civil partnerships, couples, and separations."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request

from . import audit, christmas, relationships, repo
from .db import transaction
from .textutil import display_name_for, join_names, validate_date_parts
from .web import current_user, get_db, redirect, render

router = APIRouter()


def _int(v) -> int | None:
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


def _when(form, prefix: str) -> tuple:
    return validate_date_parts(
        _int(form.get(f"{prefix}_day")),
        _int(form.get(f"{prefix}_month")),
        _int(form.get(f"{prefix}_year")),
        allow_month_only=True,
    )


def _person_or_404(conn, mid: int) -> dict:
    m = repo.get_member(conn, mid)
    if m is None or m["deleted_at"] or m["kind"] != "person":
        raise HTTPException(404)
    return m


def _people_to_pick(conn, me: dict) -> tuple[list, list]:
    """People who could be the partner: this household first, then everyone else."""
    taken = relationships.active_partners(conn)
    here, others = [], []
    for h in repo.all_households(conn):
        for m in h["members"]:
            if m["kind"] != "person" or m["id"] == me["id"] or m["status"] == "deceased" or m["id"] in taken:
                continue
            item = {"id": m["id"], "name": repo.member_name(m), "household": h["label_name"] or h["display_name"]}
            (here if h["id"] == me["household_id"] else others).append(item)
    others.sort(key=lambda i: i["name"].split()[-1:] + [i["name"]])
    return here, others


@router.get("/members/{mid}/partner")
def partner_form(request: Request, mid: int, conn=Depends(get_db)):
    m = _person_or_404(conn, mid)
    h = repo.get_household(conn, m["household_id"])
    here, others = _people_to_pick(conn, m)
    season = christmas.get_season(conn, _season_year(date.today()))
    return render(request, "partner_form.html", m=m, h=h, here=here, others=others, season=season,
                  KINDS=relationships.KINDS)


def _season_year(today: date) -> int:
    return today.year - 1 if today.month == 1 else today.year


@router.post("/members/{mid}/partner")
async def partner_save(request: Request, mid: int, conn=Depends(get_db)):
    a = _person_or_404(conn, mid)
    form = await request.form()
    pick = form.get("partner") or ""
    if pick == "new":
        first = (form.get("new_first_name") or "").strip()
        if not first:
            return redirect(request, f"/members/{mid}/partner", "Give the new person's first name")
        partner = {"first_name": first, "surname": (form.get("new_surname") or "").strip(),
                   "title": (form.get("new_title") or "").strip()}
        b_surname = partner["surname"]
    elif _int(pick):
        b = _person_or_404(conn, _int(pick))
        if b["id"] == a["id"]:
            return redirect(request, f"/members/{mid}/partner", "Choose someone else")
        partner = {"id": b["id"]}
        b_surname = b["surname"]
    else:
        return redirect(request, f"/members/{mid}/partner", "Choose who they're with")
    kind = form.get("kind") if form.get("kind") in relationships.KINDS else "married"
    names = {
        "a": {"title": form.get("a_title"),
              "surname": relationships.surname_choice(form.get("a_surname") or "keep", a["surname"], b_surname,
                                                      form.get("a_surname_custom") or "")},
        "b": {"title": form.get("b_title") if pick != "new" else None,
              "surname": relationships.surname_choice(form.get("b_surname") or "keep", b_surname, a["surname"],
                                                      form.get("b_surname_custom") or "") if pick != "new" else None},
    }
    living = form.get("living")
    if living not in ("stay", "with_a", "with_b", "new"):
        living = "stay"
    new_fields = address = None
    if living == "new":
        surname = names["a"]["surname"] or a["surname"]
        label = (form.get("label_name") or "").strip()
        xmas_method = form.get("xmas_method")
        new_fields = {"label_name": label, "surname": surname,
                      "display_name": label or surname or a["first_name"],
                      "xmas_on_list": 1 if form.get("xmas_on_list") else 0,
                      "xmas_method": xmas_method if xmas_method in ("post", "hand") else "post"}
        address = {f: (form.get(f) or "").strip() for f in repo.ADDRESS_FIELDS}
    word = {"married": "got married", "civil": "became civil partners", "partners": "got together"}[kind]
    with transaction(conn):
        b_name = partner.get("first_name") or repo.get_member(conn, partner["id"])["first_name"]
        batch = audit.start_batch(conn, current_user(request), f"{a['first_name']} and {b_name} {word}")
        result = relationships.record(conn, batch, mid, partner, kind, _when(form, "start"),
                                      bool(form.get("anniversary")), names, living, new_fields, address,
                                      archive_empty=bool(form.get("archive_empty")))
        if living == "new":
            hid = result["household_id"]
            h = repo.get_household(conn, hid)
            if not new_fields["label_name"]:
                audit.update(conn, batch, "households", hid,
                             {"display_name": display_name_for(h["surname"], h["members"], h["display_name"])})
            season = christmas.get_season(conn, _season_year(date.today()))
            if season and new_fields["xmas_on_list"]:
                christmas.add_recipient(conn, batch, season["id"], hid)
    msg = f"Recorded: {a['first_name']} and {b_name} {word}."
    if result["archived"]:
        gone = [repo.get_household(conn, x, include_deleted=True) for x in result["archived"]]
        msg += f" {join_names([g['label_name'] or g['display_name'] for g in gone if g])} archived, as nobody lives there now."
    return redirect(request, f"/households/{result['household_id']}?suggest=1", msg + " You can undo this from History.")


def _partnership_or_404(conn, pid: int) -> dict:
    p = conn.execute("SELECT * FROM partnerships WHERE id=? AND deleted_at IS NULL", (pid,)).fetchone()
    if p is None:
        raise HTTPException(404)
    p = dict(p)
    p["a"], p["b"] = repo.get_member(conn, p["member_a"]), repo.get_member(conn, p["member_b"])
    return p


@router.get("/partnerships/{pid}/end")
def end_form(request: Request, pid: int, conn=Depends(get_db)):
    p = _partnership_or_404(conn, pid)
    people = []
    for m in (p["a"], p["b"]):
        people.append({"m": m, "before": relationships.name_before(conn, m["id"], pid)})
    together = p["a"]["household_id"] == p["b"]["household_id"]
    return render(request, "partner_end.html", pa=p, people=people, together=together,
                  reasons=relationships.END_REASONS[p["kind"]], back=_int(request.query_params.get("from")))


@router.post("/partnerships/{pid}/end")
async def end_save(request: Request, pid: int, conn=Depends(get_db)):
    p = _partnership_or_404(conn, pid)
    form = await request.form()
    reasons = relationships.END_REASONS[p["kind"]]
    reason = form.get("reason") if form.get("reason") in reasons else next(iter(reasons))
    names = {}
    for m in (p["a"], p["b"]):
        choice = form.get(f"surname_{m['id']}") or "keep"
        before = relationships.name_before(conn, m["id"], pid)
        surname = m["surname"]
        if choice == "back" and before:
            surname = before["surname"]
        elif choice == "custom" and (form.get(f"surname_custom_{m['id']}") or "").strip():
            surname = form.get(f"surname_custom_{m['id']}").strip()
        names[m["id"]] = {"title": form.get(f"title_{m['id']}"), "surname": surname}
    with transaction(conn):
        batch = audit.start_batch(conn, current_user(request),
                                  f"{p['a']['first_name']} and {p['b']['first_name']}: {reasons[reason].lower()}")
        relationships.end(conn, batch, pid, reason, _when(form, "end"), names)
    leaver = _int(form.get("leaver"))
    if leaver in (p["a"]["id"], p["b"]["id"]):
        who = p["a"] if leaver == p["a"]["id"] else p["b"]
        return redirect(request, f"/members/{leaver}/split",
                        f"Recorded. Now set up {who['first_name']}'s own household (or go back if not yet).")
    return redirect(request, f"/households/{p['a']['household_id']}?suggest=1",
                    "Recorded. You can undo this from History.")


@router.get("/partnerships/{pid}/edit")
def edit_form(request: Request, pid: int, conn=Depends(get_db)):
    p = _partnership_or_404(conn, pid)
    return render(request, "partner_edit.html", pa=p, KINDS=relationships.KINDS,
                  reasons=relationships.END_REASONS[p["kind"]], back=_int(request.query_params.get("from")))


@router.post("/partnerships/{pid}/edit")
async def edit_save(request: Request, pid: int, conn=Depends(get_db)):
    p = _partnership_or_404(conn, pid)
    form = await request.form()
    back = _int(form.get("back")) or p["a"]["id"]
    with transaction(conn):
        batch = audit.start_batch(conn, current_user(request),
                                  f"{p['a']['first_name']} and {p['b']['first_name']}: details changed")
        if form.get("remove"):
            audit.soft_delete(conn, batch, "partnerships", pid)
        else:
            kind = form.get("kind") if form.get("kind") in relationships.KINDS else p["kind"]
            values = dict(zip(("start_day", "start_month", "start_year"), _when(form, "start")))
            values.update(kind=kind, anniversary=1 if form.get("anniversary") else 0,
                          notes=(form.get("notes") or "").strip())
            if p["end_reason"]:
                values.update(zip(("end_day", "end_month", "end_year"), _when(form, "end")))
                if form.get("reason") in relationships.END_REASONS[kind]:
                    values["end_reason"] = form.get("reason")
                if form.get("reopen"):
                    values.update(end_reason="", end_day=None, end_month=None, end_year=None)
            audit.update(conn, batch, "partnerships", pid, values)
        audit.discard_if_empty(conn, batch)
    return redirect(request, f"/members/{back}/edit", "Removed" if form.get("remove") else "Saved")
