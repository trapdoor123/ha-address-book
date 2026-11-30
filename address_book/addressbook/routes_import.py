"""Importing the Excel address list and birthday CSVs."""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Request

from . import repo
from .db import get_settings, now_iso, transaction
from .importers import birthdays as bimport
from .importers import excel
from .web import current_user, get_db, redirect, render

router = APIRouter()
MAX_UPLOAD = 10 * 1024 * 1024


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
    data = await upload.read()
    if len(data) > MAX_UPLOAD:
        return redirect(request, "/import", "That file is too big")
    try:
        sheets, hidden = excel.read_file(upload.filename, data)
    except Exception as exc:
        return redirect(request, "/import", f"Couldn't read that file: {exc}")
    sheets = {name: [[excel._text(v) if not isinstance(v, bool) else v for v in row] for row in rows]
              for name, rows in sheets.items() if rows}
    if not sheets:
        return redirect(request, "/import", "That file looks empty")
    sheet = next(iter(sheets))
    payload = {"sheets": sheets, "hidden": hidden, "sheet": sheet, "header_row": 0,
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
    line = request.query_params.get("header_line")
    header_row = int(line) - 1 if line and line.isdigit() else s["header_row"]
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
    header_row = int(form.get("header_row") or 0)
    rows = s["sheets"][sheet]
    mapping = [form.get(f"col_{i}") or "ignore" for i in range(len(rows[header_row]))]
    mapping = [m if m in excel.FIELD_KEYS else "ignore" for m in mapping]
    parsed = excel.parse(rows, header_row, mapping, repo.all_households(conn),
                         s.get("hidden", {}).get(sheet, []))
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
    visible = [r for r in rows if not r.get("hidden")]
    hidden = [r for r in rows if r.get("hidden")]
    if flt == "issues":
        visible, hidden = [r for r in visible if r["issues"]], []
    elif flt == "hidden":
        visible = []
    return render(request, "import_preview.html", s=s, visible=visible, hidden=hidden, total=len(rows),
                  flagged=sum(1 for r in rows if r["issues"] and not r.get("hidden")),
                  hidden_count=sum(1 for r in rows if r.get("hidden")),
                  dupes=sum(1 for r in rows if r["duplicate_of"]), years=s["parsed"]["years"], show=flt)


@router.post("/import/excel/{sid}/commit")
async def excel_commit(request: Request, sid: int, conn=Depends(get_db)):
    s = _session(conn, sid, "excel")
    form = await request.form()
    edits = {}
    for r in s["parsed"]["rows"]:
        n = r["row"]
        if f"present_{n}" not in form:
            continue  # row wasn't on screen (filtered view): keep defaults
        edits[n] = {"include": bool(form.get(f"include_{n}")), "archive": bool(form.get(f"archive_{n}")),
                    "label_name": form.get(f"label_{n}"), "members_text": form.get(f"members_{n}")}
    with transaction(conn):
        batch, imported, flagged = excel.commit(conn, current_user(request), s["parsed"], s["filename"], edits)
        conn.execute("DELETE FROM import_sessions WHERE id=?", (sid,))
    archived = conn.execute("SELECT COUNT(*) FROM households WHERE deleted_at IS NULL AND archived=1"
                            " AND tags LIKE ?", (f"%{repo.HIDDEN_TAG}%",)).fetchone()[0]
    msg = f"Imported {imported} households."
    if flagged:
        msg += f" {flagged} are tagged '{repo.CHECK_TAG}' for you to look over."
    if archived:
        msg += f" {archived} that were hidden in the spreadsheet are archived for a quick review."
    target = "/review/hidden" if archived else ("/households?check=1" if flagged else "/households")
    return redirect(request, target, msg)


# --------------------------------------------------------------- birthdays
@router.post("/import/birthdays")
async def birthdays_upload(request: Request, conn=Depends(get_db)):
    form = await request.form()
    upload = form.get("file")
    if upload is None or not getattr(upload, "filename", ""):
        return redirect(request, "/import", "Choose a file first")
    text = (await upload.read()).decode("utf-8-sig", errors="replace")
    rows = bimport.parse_csv(text)
    if not rows:
        return redirect(request, "/import", "No birthdays found. The CSV needs a 'name' column.")
    with transaction(conn):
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
    with transaction(conn):
        batch, updated, created = bimport.commit(conn, current_user(request), rows, choices,
                                                 settings["default_lead_days"])
        conn.execute("DELETE FROM import_sessions WHERE id=?", (sid,))
    return redirect(request, "/birthdays", f"Birthdays saved: {updated} matched, {created} people added.")
