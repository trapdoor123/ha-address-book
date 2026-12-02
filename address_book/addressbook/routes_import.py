"""Importing the Excel address list and birthday CSVs."""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Request

from . import quality, repo
from .db import get_settings, now_iso, transaction
from .importers import birthdays as bimport
from .importers import excel
from .web import MAX_UPLOAD, current_user, get_db, read_upload, redirect, render

router = APIRouter()


def _session(conn, sid: int, kind: str) -> dict:
    row = conn.execute("SELECT * FROM import_sessions WHERE id=? AND kind=?", (sid, kind)).fetchone()
    if row is None:
        raise HTTPException(404, "Import not found; please upload the file again")
    return {"id": row["id"], "filename": row["filename"], **json.loads(row["data"])}


def _save(conn, sid: int, data: dict) -> None:
    data = {k: v for k, v in data.items() if k not in ("id", "filename")}
    conn.execute("UPDATE import_sessions SET data=? WHERE id=?", (json.dumps(data, default=str), sid))


@router.get("/import")
def import_index(request: Request):
    return render(request, "import.html")


# ------------------------------------------------------------------ Excel
@router.post("/import/excel")
async def excel_upload(request: Request, conn=Depends(get_db)):
    form = await request.form()
    upload = form.get("file")
    if upload is None or not getattr(upload, "filename", ""):
        return redirect(request, "/import", "Choose a file first")
    data = await read_upload(upload, MAX_UPLOAD)
    if data is None:
        return redirect(request, "/import", "That file is too big")
    try:
        sheets = excel.read_file(upload.filename, data)
    except Exception as exc:
        return redirect(request, "/import", f"Couldn't read that file: {exc}")
    sheets = {name: [[excel._text(v) if not isinstance(v, bool) else v for v in row] for row in rows]
              for name, rows in sheets.items() if rows}
    if not sheets:
        return redirect(request, "/import", "That file looks empty")
    sheet = next(iter(sheets))
    payload = {"sheets": sheets, "sheet": sheet, "header_row": 0,
               "mapping": excel.default_mapping(sheets[sheet][0])}
    with transaction(conn):
        conn.execute("DELETE FROM import_sessions WHERE created_at < datetime('now', '-2 days')")
        cur = conn.execute("INSERT INTO import_sessions(kind, filename, created_at, data) VALUES('excel',?,?,?)",
                           (upload.filename, now_iso(), json.dumps(payload, default=str)))
    return redirect(request, f"/import/excel/{cur.lastrowid}/map")


@router.get("/import/excel/{sid}/map")
def excel_map(request: Request, sid: int, conn=Depends(get_db)):
    s = _session(conn, sid, "excel")
    sheet = request.query_params.get("sheet") or s["sheet"]
    if sheet not in s["sheets"]:
        sheet = s["sheet"]
    line = request.query_params.get("header_line")
    header_row = int(line) - 1 if line and line.isdigit() and int(line) >= 1 else s["header_row"]
    rows = s["sheets"].get(sheet) or next(iter(s["sheets"].values()))
    header_row = max(0, min(header_row, len(rows) - 1))
    mapping = s["mapping"] if (sheet == s["sheet"] and header_row == s["header_row"]) \
        else excel.default_mapping(rows[header_row])
    headers = rows[header_row]
    samples = [[(r[i] if i < len(r) else "") for r in rows[header_row + 1: header_row + 4]]
               for i in range(len(headers))]
    return render(request, "import_map.html", s=s, sheet=sheet, header_row=header_row, headers=headers,
                  mapping=mapping, samples=samples, fields=excel.FIELDS, sheet_names=list(s["sheets"]))


@router.post("/import/excel/{sid}/map")
async def excel_map_save(request: Request, sid: int, conn=Depends(get_db)):
    s = _session(conn, sid, "excel")
    form = await request.form()
    sheet = form.get("sheet") or s["sheet"]
    if sheet not in s["sheets"]:
        sheet = s["sheet"]
    rows = s["sheets"][sheet]
    try:
        header_row = int(form.get("header_row") or 0)
    except ValueError:
        header_row = 0
    header_row = max(0, min(header_row, len(rows) - 1))
    mapping = [form.get(f"col_{i}") or "ignore" for i in range(len(rows[header_row]))]
    mapping = [m if m in excel.FIELD_KEYS else "ignore" for m in mapping]
    parsed = excel.parse(rows, header_row, mapping, repo.all_households(conn))
    s.update(sheet=sheet, header_row=header_row, mapping=mapping, parsed=parsed)
    with transaction(conn):
        _save(conn, sid, s)
    return redirect(request, f"/import/excel/{sid}/preview")


@router.get("/import/excel/{sid}/preview")
def excel_preview(request: Request, sid: int, conn=Depends(get_db)):
    s = _session(conn, sid, "excel")
    if "parsed" not in s:
        return redirect(request, f"/import/excel/{sid}/map")
    rows = s["parsed"]["rows"]
    flt = request.query_params.get("show", "all")
    shown = [r for r in rows if r["issues"]] if flt == "issues" else rows
    return render(request, "import_preview.html", s=s, rows=shown, total=len(rows),
                  flagged=sum(1 for r in rows if r["issues"]),
                  dupes=sum(1 for r in rows if r["duplicate_of"]), years=s["parsed"]["years"], show=flt)


@router.post("/import/excel/{sid}/commit")
async def excel_commit(request: Request, sid: int, conn=Depends(get_db)):
    s = _session(conn, sid, "excel")
    if "parsed" not in s:
        return redirect(request, f"/import/excel/{sid}/map")
    form = await request.form()
    edits = {}
    for r in s["parsed"]["rows"]:
        n = r["row"]
        if f"present_{n}" not in form:
            continue  # row wasn't on screen (filtered view): keep defaults
        edits[n] = {"include": bool(form.get(f"include_{n}")),
                    "label_name": form.get(f"label_{n}"), "members_text": form.get(f"members_{n}")}
    with transaction(conn):
        batch, imported, flagged = excel.commit(conn, current_user(request), s["parsed"], s["filename"], edits)
        conn.execute("DELETE FROM import_sessions WHERE id=?", (sid,))
    attention = len(quality.needing_attention(conn))
    msg = f"Imported {imported} households."
    if attention:
        msg += f" {attention} need attention. Fix them, or mark a warning as fine if it's expected."
    return redirect(request, "/households?attention=1" if attention else "/households", msg)


# --------------------------------------------------------------- birthdays
@router.post("/import/birthdays")
async def birthdays_upload(request: Request, conn=Depends(get_db)):
    form = await request.form()
    upload = form.get("file")
    if upload is None or not getattr(upload, "filename", ""):
        return redirect(request, "/import", "Choose a file first")
    raw = await read_upload(upload, MAX_UPLOAD)
    if raw is None:
        return redirect(request, "/import", "That file is too big")
    text = raw.decode("utf-8-sig", errors="replace")
    rows = bimport.parse_csv(text)
    if not rows:
        return redirect(request, "/import", "No birthdays found. The CSV needs a 'name' column.")
    with transaction(conn):
        conn.execute("DELETE FROM import_sessions WHERE created_at < datetime('now', '-2 days')")
        cur = conn.execute("INSERT INTO import_sessions(kind, filename, created_at, data) VALUES('birthdays',?,?,?)",
                           (upload.filename, now_iso(), json.dumps({"rows": rows})))
    return redirect(request, f"/import/birthdays/{cur.lastrowid}")


@router.get("/import/birthdays/{sid}")
def birthdays_preview(request: Request, sid: int, conn=Depends(get_db)):
    s = _session(conn, sid, "birthdays")
    matched = bimport.match(conn, s["rows"])
    households = repo.all_households(conn, include_archived=False)
    return render(request, "import_birthdays.html", s=s, rows=matched, households=households,
                  confident=sum(1 for r in matched if r["confident"]),
                  unmatched=sum(1 for r in matched if r["choice"] == "skip"))


@router.post("/import/birthdays/{sid}/commit")
async def birthdays_commit(request: Request, sid: int, conn=Depends(get_db)):
    s = _session(conn, sid, "birthdays")
    form = await request.form()
    rows = bimport.match(conn, s["rows"])
    choices = {}
    for r in rows:
        c = form.get(f"choice_{r['line']}") or "skip"
        if c == "new":
            hid = form.get(f"newhh_{r['line']}")
            c = f"new:{hid}" if hid else "skip"
        choices[r["line"]] = c
    settings = get_settings(conn)
    summary: dict = {}
    with transaction(conn):
        batch, updated, created = bimport.commit(conn, current_user(request), rows, choices,
                                                 settings["default_lead_days"], summary)
        conn.execute("DELETE FROM import_sessions WHERE id=?", (sid,))
    msg = f"Birthdays saved: {updated} matched, {created} people added."
    n = len(summary.get("households", []))
    if n:
        msg += (f" {n} new household{'s' if n != 1 else ''} made for them: add the address"
                f"{'es' if n != 1 else ''} from Needs attention when you can.")
    return redirect(request, "/birthdays", msg)
