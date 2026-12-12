"""Choosing, previewing and printing address labels."""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool

from . import audit, labels, repo, thermal
from .textutil import greeting_names
from .db import get_setting, get_settings, now_iso, set_setting, transaction
from .web import current_user, get_db, redirect, render

router = APIRouter()


MAX_LABELS = 2000


def _int(v, default: int) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _resolve(conn, item: str) -> dict | None:
    """Turn 'h:12', 'm:5' or 'r:9' into a name and address."""
    try:
        kind, raw = item.split(":", 1)
        ident = int(raw)
    except ValueError:
        return None
    member = recipient = None
    if kind == "r":
        recipient = conn.execute("SELECT * FROM mailing_recipients WHERE id=? AND deleted_at IS NULL",
                                 (ident,)).fetchone()
        if recipient is None:
            return None
        hid = recipient["household_id"]
        if recipient["member_id"]:
            member = repo.get_member(conn, recipient["member_id"])
            if member and member["deleted_at"]:
                member = None
    elif kind == "m":
        member = repo.get_member(conn, ident)
        if member is None or member["deleted_at"]:
            return None
        hid = member["household_id"]
    elif kind == "h":
        hid = ident
    else:
        return None
    h = repo.get_household(conn, hid)
    if h is None:
        return None
    name = repo.member_name(member, title=True) if member else (h["label_name"] or h["display_name"])
    greeting = "" if member else greeting_names(h["members"])
    return {"item": item, "name": name, "household": h, "address": h["address"],
            "ok": repo.has_address(h["address"]), "recipient_id": recipient["id"] if recipient else None,
            "by_hand": bool(recipient and recipient["method"] == "hand"), "greeting": greeting}


@router.get("/labels")
def labels_index(request: Request, conn=Depends(get_db)):
    q = request.query_params.get("q", "")
    rows = repo.search_households(conn, q=q) if q else repo.all_households(conn, include_archived=False)
    jobs = [dict(r) for r in conn.execute("SELECT * FROM label_jobs ORDER BY id DESC LIMIT 10")]
    return render(request, "labels.html", rows=rows, q=q, jobs=jobs)


@router.get("/labels/prepare")
def labels_prepare(request: Request, conn=Depends(get_db)):
    p = request.query_params
    items = [i for i in p.get("items", "").split(",") if i] + p.getlist("item")
    resolved = [r for r in (_resolve(conn, i) for i in items[:MAX_LABELS]) if r]
    if not resolved:
        return redirect(request, "/labels", "Pick at least one household")
    settings = get_settings(conn)
    names_only = p.get("names") == "1"
    for r in resolved:
        r["lines"] = repo.address_lines(r["address"], settings["print_county"])
    start = int(get_setting(conn, "next_label_position") or 1)
    cfg = thermal.config(settings)
    output = "thermal" if cfg["enabled"] and settings.get("label_output") != "sheet" else "sheet"
    any_hand = any(r["by_hand"] for r in resolved)
    any_greeting = any(r["greeting"] for r in resolved)
    return render(request, "labels_prepare.html", items=resolved, title=p.get("title", "")[:100], names_only=names_only,
                  any_hand=any_hand, any_greeting=any_greeting, side_notes_default=bool(settings.get("label_side_notes")), label_font_css=labels.font_choice(settings, "thermal_font" if output == "thermal" else "label_font")["css"],
                  start=start, layouts=labels.LAYOUTS, layout=settings["label_layout"],
                  per_sheet=labels.per_sheet(settings["label_layout"]), thermal=cfg, output=output)


@router.post("/labels/create")
async def labels_create(request: Request, conn=Depends(get_db)):
    form = await request.form()
    settings = get_settings(conn)
    cfg = thermal.config(settings)
    output = "thermal" if form.get("output") == "thermal" and cfg["enabled"] else "sheet"
    layout = form.get("layout") if form.get("layout") in labels.LAYOUTS else settings["label_layout"]
    n = labels.per_sheet(layout)
    start = max(1, min(n, _int(form.get("start"), 1)))
    blocks, corners, notes, recipient_ids = [], [], [], []
    count = max(0, min(MAX_LABELS, _int(form.get("count"), 0)))
    names_only = form.get("content") == "name"
    mark_hand = form.get("mark_hand") == "1"
    side_notes = form.get("side_notes") == "1" and output == "sheet"
    for i in range(count):
        if not form.get(f"include_{i}"):
            continue
        r = _resolve(conn, form.get(f"item_{i}") or "")
        if not r or not (r["ok"] or names_only):
            continue
        name = (form.get(f"name_{i}") or r["name"]).strip()[:200]
        if names_only:
            if not name:
                continue
            blocks.append([name])
        else:
            blocks.append([name] + repo.address_lines(r["address"], settings["print_county"]))
        corners.append("By hand" if mark_hand and r["by_hand"] else "")
        notes.append(r["greeting"] if side_notes else "")
        if r["recipient_id"]:
            recipient_ids.append(r["recipient_id"])
    if not blocks:
        return redirect(request, "/labels", "Nothing to print")
    title = (form.get("title") or "")[:100]
    extra = {"side_notes": labels.clean_side_notes(notes, len(blocks))} if any(notes) else None
    return await _save_job(request, conn, settings, output, layout, start, blocks, corners, recipient_ids, title,
                           extra=extra)


async def _save_job(request: Request, conn, settings: dict, output: str, layout: str, start: int,
                    blocks: list[list[str]], corners: list[str], recipient_ids: list[int], title: str,
                    extra: dict | None = None, send: bool = True):
    """Record a label job, mark any Christmas labels printed, and send it to the label printer if that's
    the output (unless `send` is off, for a preview)."""
    cfg = thermal.config(settings)
    n = labels.per_sheet(layout)
    if output == "thermal":
        spec = {"output": "thermal", "labels": blocks}
    else:
        spec = {"output": "sheet", "layout": layout, "start": start, "offset_x": settings["label_offset_x"],
                "offset_y": settings["label_offset_y"], "labels": blocks}
    if any(corners):
        spec["corners"] = corners
    spec.update(extra or {})
    if output == "thermal" and not send:
        spec["sent"] = False
    where = "Label printer: " if output == "thermal" else ""
    user = current_user(request)
    with transaction(conn):
        cur = conn.execute("INSERT INTO label_jobs(created_at, user_display, description, spec) VALUES(?,?,?,?)",
                           (now_iso(), user.display, f"{where}{title + ': ' if title else ''}{len(blocks)} label{'s' if len(blocks) != 1 else ''}",
                            json.dumps(spec)))
        job_id = cur.lastrowid
        if recipient_ids:
            batch = audit.start_batch(conn, user, f"Printed {len(recipient_ids)} label{'s' if len(recipient_ids) != 1 else ''}")
            for rid in recipient_ids:
                audit.update(conn, batch, "mailing_recipients", rid, {"label_printed": 1})
            audit.discard_if_empty(conn, batch)
        if cfg["enabled"]:
            set_setting(conn, "label_output", output)
        if output == "sheet":
            used = (start - 1 + len(blocks)) % n
            set_setting(conn, "next_label_position", used + 1)
    if output == "thermal" and send:
        return redirect(request, f"/labels/job/{job_id}", await run_in_threadpool(_send, blocks, settings, corners))
    return redirect(request, f"/labels/job/{job_id}")


# ------------------------------------------------------------ write your own label
CUSTOM_MAX_LINES = 8
CUSTOM_MAX_CHARS = 100
CUSTOM_MAX_COPIES = 50


def _custom_lines(text: str) -> list[str]:
    lines = [l.rstrip() for l in (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return lines


@router.get("/labels/custom")
def labels_custom(request: Request, conn=Depends(get_db)):
    settings = get_settings(conn)
    cfg = thermal.config(settings)
    text, copies = "", 1
    from_job = request.query_params.get("job", "")
    if from_job.isdigit():
        row = conn.execute("SELECT spec FROM label_jobs WHERE id=?", (int(from_job),)).fetchone()
        if row:
            spec = json.loads(row["spec"])
            if spec.get("custom") and spec.get("labels"):
                text, copies = "\n".join(spec["labels"][0]), len(spec["labels"])
    output = "thermal" if cfg["enabled"] and settings.get("label_output") != "sheet" else "sheet"
    return render(request, "labels_custom.html", text=text, copies=copies, thermal=cfg, output=output,
                  start=int(get_setting(conn, "next_label_position") or 1),
                  per_sheet=labels.per_sheet(settings["label_layout"]),
                  max_lines=CUSTOM_MAX_LINES, max_chars=CUSTOM_MAX_CHARS, max_copies=CUSTOM_MAX_COPIES)


@router.post("/labels/custom")
async def labels_custom_print(request: Request, conn=Depends(get_db)):
    form = await request.form()
    settings = get_settings(conn)
    cfg = thermal.config(settings)
    lines = _custom_lines(str(form.get("text") or "")[:CUSTOM_MAX_LINES * (CUSTOM_MAX_CHARS + 2) + 200])
    if not any(l.strip() for l in lines):
        return redirect(request, "/labels/custom", "Type what to print on the label")
    if len(lines) > CUSTOM_MAX_LINES:
        return redirect(request, "/labels/custom", f"A label holds up to {CUSTOM_MAX_LINES} lines")
    if any(len(l) > CUSTOM_MAX_CHARS for l in lines):
        return redirect(request, "/labels/custom", f"Keep each line under {CUSTOM_MAX_CHARS} characters")
    copies = max(1, min(CUSTOM_MAX_COPIES, _int(form.get("copies"), 1)))
    output = "thermal" if form.get("output") == "thermal" and cfg["enabled"] else "sheet"
    layout = settings["label_layout"]
    start = max(1, min(labels.per_sheet(layout), _int(form.get("start"), 1)))
    first = next(l.strip() for l in lines if l.strip())
    title = "“" + (first[:30] + "…" if len(first) > 30 else first) + "”"
    return await _save_job(request, conn, settings, output, layout, start, [list(lines) for _ in range(copies)],
                           [], [], title, extra={"custom": True}, send=form.get("action") != "preview")


def _send(blocks: list[list[str]], settings: dict, corners: list[str] | None = None) -> str:
    try:
        n = thermal.print_labels(blocks, settings, labels.clean_corners(corners, len(blocks)))
    except thermal.PrinterError as exc:
        return f"⚠️ Not printed: {exc}"
    return f"Sent {n} label{'s' if n != 1 else ''} to the label printer"


def _job(conn, job_id: int) -> tuple[dict, dict]:
    job = conn.execute("SELECT * FROM label_jobs WHERE id=?", (job_id,)).fetchone()
    if job is None:
        raise HTTPException(404)
    spec = json.loads(job["spec"])
    spec.setdefault("output", "sheet")
    spec["corners"] = labels.clean_corners(spec.get("corners"), len(spec["labels"]))
    spec["side_notes"] = labels.clean_side_notes(spec.get("side_notes"), len(spec["labels"]))
    return dict(job), spec


@router.get("/labels/job/{job_id:int}")
def labels_job(request: Request, job_id: int, conn=Depends(get_db)):
    job, spec = _job(conn, job_id)
    cfg = thermal.config(get_settings(conn))
    if spec["output"] == "thermal":
        return render(request, "labels_job.html", job=job, spec=spec, thermal=cfg,
                      previews=min(len(spec["labels"]), PREVIEWS))
    n = labels.per_sheet(spec["layout"])
    sheets = (spec["start"] - 1 + len(spec["labels"]) + n - 1) // n
    return render(request, "labels_job.html", job=job, spec=spec, sheets=sheets, thermal=cfg,
                  next_pos=get_setting(conn, "next_label_position"))


PREVIEWS = 3


@router.post("/labels/job/{job_id:int}/thermal")
def labels_job_thermal(request: Request, job_id: int, conn=Depends(get_db)):
    """Send (or resend) a job's labels to the label printer."""
    job, spec = _job(conn, job_id)
    settings = get_settings(conn)
    if not thermal.config(settings)["enabled"]:
        return redirect(request, f"/labels/job/{job_id}", "⚠️ Turn on the label printer in Settings first")
    msg = _send(spec["labels"], settings, spec["corners"])
    if spec.get("sent") is False and not msg.startswith("⚠️"):
        stored = json.loads(job["spec"])
        stored.pop("sent", None)
        with transaction(conn):
            conn.execute("UPDATE label_jobs SET spec=? WHERE id=?", (json.dumps(stored), job_id))
    return redirect(request, f"/labels/job/{job_id}", msg)


@router.get("/labels/job/{job_id:int}/preview/{index:int}.png")
def labels_job_preview(job_id: int, index: int, conn=Depends(get_db)):
    """One label as the label printer will print it, with the current settings."""
    _, spec = _job(conn, job_id)
    if not 0 <= index < len(spec["labels"]):
        raise HTTPException(404)
    img = thermal.render(spec["labels"][index], thermal.config(get_settings(conn)), corner=spec["corners"][index])
    return Response(thermal.preview_png(img), media_type="image/png", headers={"Cache-Control": "no-store"})


@router.get("/labels/job/{job_id:int}.pdf")
def labels_pdf(job_id: int, conn=Depends(get_db)):
    _, spec = _job(conn, job_id)
    if spec["output"] != "sheet":
        raise HTTPException(404)
    pdf = labels.render(spec["labels"], spec["layout"], spec["start"], spec["offset_x"], spec["offset_y"],
                        corners=spec["corners"], settings=get_settings(conn), side_notes=spec["side_notes"])
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="labels-{job_id}.pdf"'})


@router.get("/labels/test.pdf")
def labels_test(conn=Depends(get_db)):
    s = get_settings(conn)
    pdf = labels.test_sheet(s["label_layout"], s["label_offset_x"], s["label_offset_y"], settings=s)
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": 'inline; filename="label-test.pdf"'})
