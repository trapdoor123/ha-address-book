"""History and undo, the Bin, settings, exports and backups."""
from __future__ import annotations

import math
from datetime import date

from starlette.concurrency import run_in_threadpool
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response

from . import audit, backup, ha, history, labels, posting, thermal
from .db import get_settings, set_setting, transaction
from .textutil import validate_iso_date
from .web import current_user, get_db, read_upload, redirect, render, safe_redirect_path

router = APIRouter()
PAGE = 30


@router.get("/more")
def more(request: Request):
    return render(request, "more.html")


# ------------------------------------------------------------------ history
@router.get("/history")
def history_view(request: Request, conn=Depends(get_db)):
    page = max(1, _int(request.query_params.get("page"), 1))
    who = request.query_params.get("user", "")
    sql, args = "SELECT * FROM batches", []
    if who:
        sql += " WHERE user_display=?"
        args.append(who)
    sql += " ORDER BY id DESC LIMIT ? OFFSET ?"
    args += [PAGE + 1, (page - 1) * PAGE]
    batches = [dict(r) for r in conn.execute(sql, args)]
    more_pages = len(batches) > PAGE
    users = [r[0] for r in conn.execute("SELECT DISTINCT user_display FROM batches ORDER BY 1")]
    return render(request, "history.html", batches=history.batch_rows(conn, batches[:PAGE]), page=page,
                  more_pages=more_pages, users=users, who=who)


def _back(request: Request, form) -> str:
    return safe_redirect_path(form.get("back"), "/history")


@router.post("/undo/batch/{batch_id}")
async def undo_batch(request: Request, batch_id: int, conn=Depends(get_db)):
    form = await request.form()
    force = bool(form.get("force"))
    try:
        with transaction(conn):
            audit.undo_batch(conn, current_user(request), batch_id, force)
    except KeyError:
        raise HTTPException(404, "Change not found")
    except audit.UndoConflict as exc:
        return render(request, "undo_conflict.html", conflicts=exc.conflicts,
                      action=f"/undo/batch/{batch_id}", back=_back(request, form))
    return redirect(request, _back(request, form), "Undone")


@router.post("/undo/revision/{rev_id}")
async def undo_revision(request: Request, rev_id: int, conn=Depends(get_db)):
    form = await request.form()
    force = bool(form.get("force"))
    try:
        with transaction(conn):
            audit.undo_revision(conn, current_user(request), rev_id, force)
    except KeyError:
        raise HTTPException(404, "Change not found")
    except audit.UndoConflict as exc:
        return render(request, "undo_conflict.html", conflicts=exc.conflicts,
                      action=f"/undo/revision/{rev_id}", back=_back(request, form))
    return redirect(request, _back(request, form), "Undone")


# --------------------------------------------------------------------- bin
@router.get("/bin")
def bin_view(request: Request, conn=Depends(get_db)):
    households = [dict(r) for r in conn.execute(
        "SELECT * FROM households WHERE deleted_at IS NOT NULL ORDER BY deleted_at DESC")]
    members = [dict(r) for r in conn.execute(
        "SELECT m.*, h.display_name AS household_name FROM members m JOIN households h ON h.id=m.household_id"
        " WHERE m.deleted_at IS NOT NULL AND h.deleted_at IS NULL ORDER BY m.deleted_at DESC")]
    return render(request, "bin.html", households=households, members=members)


@router.post("/bin/restore/{table}/{entity_id}")
def bin_restore(request: Request, table: str, entity_id: int, conn=Depends(get_db)):
    if table not in ("households", "members"):
        raise HTTPException(400)
    with transaction(conn):
        batch = audit.start_batch(conn, current_user(request), "Restored from the Bin")
        restored = audit.restore(conn, batch, table, entity_id)
        audit.discard_if_empty(conn, batch)
    return redirect(request, "/bin", "Restored" if restored else "Nothing to restore")


@router.post("/bin/empty")
def bin_empty(request: Request, conn=Depends(get_db)):
    with transaction(conn):
        dead = [r[0] for r in conn.execute("SELECT id FROM households WHERE deleted_at IS NOT NULL")]
        for hid in dead:
            conn.execute("DELETE FROM quality_acks WHERE household_id=?", (hid,))
            conn.execute("DELETE FROM mailing_recipients WHERE household_id=?", (hid,))
            conn.execute("UPDATE members SET deleted_at=COALESCE(deleted_at, ?) WHERE household_id=?",
                         (audit.now_iso(), hid))
            conn.execute("DELETE FROM addresses WHERE household_id=?", (hid,))
        conn.execute("DELETE FROM quality_acks WHERE deleted_at IS NOT NULL")
        conn.execute("DELETE FROM mailing_recipients WHERE deleted_at IS NOT NULL"
                     " OR mailing_id IN (SELECT id FROM mailings WHERE deleted_at IS NOT NULL)")
        conn.execute("DELETE FROM mailings WHERE deleted_at IS NOT NULL")
        conn.execute("UPDATE mailing_recipients SET member_id=NULL WHERE member_id IN"
                     " (SELECT id FROM members WHERE deleted_at IS NOT NULL)")
        gone = "(SELECT id FROM members WHERE deleted_at IS NOT NULL)"
        conn.execute(f"DELETE FROM name_history WHERE deleted_at IS NOT NULL OR member_id IN {gone}")
        conn.execute(f"DELETE FROM birthday_cards WHERE deleted_at IS NOT NULL OR member_id IN {gone}")
        dead_partnerships = (f"(SELECT id FROM partnerships WHERE deleted_at IS NOT NULL"
                             f" OR member_a IN {gone} OR member_b IN {gone})")
        # A living partner's name change can still point at the partnership being removed.
        conn.execute(f"UPDATE name_history SET partnership_id=NULL WHERE partnership_id IN {dead_partnerships}")
        conn.execute(f"DELETE FROM partnerships WHERE id IN {dead_partnerships}")
        conn.execute("UPDATE members SET relation_of_id=NULL"
                     " WHERE relation_of_id IN (SELECT id FROM members WHERE deleted_at IS NOT NULL)")
        conn.execute("DELETE FROM members WHERE deleted_at IS NOT NULL")
        conn.execute("DELETE FROM addresses WHERE deleted_at IS NOT NULL")
        for hid in dead:
            conn.execute("DELETE FROM households WHERE id=?", (hid,))
    return redirect(request, "/bin", f"Bin emptied ({len(dead)} households removed for good)")


# ---------------------------------------------------------------- settings
@router.get("/settings")
def settings_view(request: Request, conn=Depends(get_db)):
    year = date.today().year
    s = get_settings(conn)
    return render(request, "settings.html", s=s, year=year,
                  dates=posting.get_dates(conn, year), layouts=labels.LAYOUTS, ha_available=ha.available(),
                  fonts=labels.FONTS, sizes=labels.SIZES,
                  t=thermal.config(s), usb_printers=thermal.usb_devices(), languages=thermal.LANGUAGES,
                  dpis=thermal.DPIS)


def _float(v, default=0.0, lo: float = -50.0, hi: float = 50.0) -> float:
    try:
        val = float(v)
        if not math.isfinite(val):
            return default
        return round(max(lo, min(hi, val)), 1)
    except (TypeError, ValueError):
        return default


def _int(v, default, lo: int | None = None, hi: int | None = None) -> int:
    try:
        val = int(v)
    except (TypeError, ValueError):
        return default
    if lo is not None:
        val = max(lo, val)
    if hi is not None:
        val = min(hi, val)
    return val


@router.post("/settings")
async def settings_save(request: Request, conn=Depends(get_db)):
    form = await request.form()
    s = get_settings(conn)
    section = form.get("section")
    invalid_targets: list[str] = []
    with transaction(conn):
        if section == "labels":
            set_setting(conn, "label_offset_x", _float(form.get("label_offset_x"), s["label_offset_x"]))
            set_setting(conn, "label_offset_y", _float(form.get("label_offset_y"), s["label_offset_y"]))
            set_setting(conn, "print_county", bool(form.get("print_county")))
            set_setting(conn, "label_side_notes", bool(form.get("label_side_notes")))
            if form.get("label_layout") in labels.LAYOUTS:
                set_setting(conn, "label_layout", form.get("label_layout"))
            if form.get("label_font") in labels.FONTS:
                set_setting(conn, "label_font", form.get("label_font"))
            if form.get("label_text_size") in labels.SIZES:
                set_setting(conn, "label_text_size", form.get("label_text_size"))
            set_setting(conn, "our_address", (form.get("our_address") or "").strip())
        elif section == "posting":
            set_setting(conn, "uk_class", "1st" if form.get("uk_class") == "1st" else "2nd")
            set_setting(conn, "delivery_days_uk", _int(form.get("delivery_days_uk"), s["delivery_days_uk"], 1, 30))
            set_setting(conn, "delivery_days_overseas",
                        _int(form.get("delivery_days_overseas"), s["delivery_days_overseas"], 1, 60))
            set_setting(conn, "default_lead_days", _int(form.get("default_lead_days"), s["default_lead_days"], 0, 60))
            div = form.get("bank_holiday_division")
            if div in ("england-and-wales", "scotland", "northern-ireland"):
                set_setting(conn, "bank_holiday_division", div)
        elif section == "thermal":
            _save_thermal(conn, form, s)
        elif section == "notify":
            valid = []
            for raw in (form.get("notify_targets") or "").split(","):
                t = raw.strip().removeprefix("notify.")
                if not t:
                    continue
                if ha.valid_service_name(t):
                    valid.append(t)
                else:
                    invalid_targets.append(t)
            set_setting(conn, "notify_targets", valid)
    if invalid_targets:
        return redirect(request, "/settings",
                        "Settings saved (ignored invalid notify service name(s); use lowercase letters, digits and underscores)")
    return redirect(request, "/settings", "Settings saved")


def _save_thermal(conn, form, s: dict) -> None:
    set_setting(conn, "thermal_enabled", bool(form.get("thermal_enabled")))
    if form.get("thermal_transport") in thermal.TRANSPORTS:
        set_setting(conn, "thermal_transport", form.get("thermal_transport"))
    device = (form.get("thermal_device") or "").strip()
    if thermal.DEVICE_RE.match(device):
        set_setting(conn, "thermal_device", device)
    host = (form.get("thermal_host") or "").strip()
    if not host or thermal.valid_host(host):
        set_setting(conn, "thermal_host", host)
    set_setting(conn, "thermal_port", _int(form.get("thermal_port"), s["thermal_port"], 1, 65535))
    if form.get("thermal_language") in thermal.LANGUAGES:
        set_setting(conn, "thermal_language", form.get("thermal_language"))
    set_setting(conn, "thermal_width_mm", _float(form.get("thermal_width_mm"), s["thermal_width_mm"], 20, 120))
    set_setting(conn, "thermal_height_mm", _float(form.get("thermal_height_mm"), s["thermal_height_mm"], 10, 300))
    set_setting(conn, "thermal_gap_mm", _float(form.get("thermal_gap_mm"), s["thermal_gap_mm"], 0, 10))
    dpi = _int(form.get("thermal_dpi"), s["thermal_dpi"])
    if dpi in thermal.DPIS:
        set_setting(conn, "thermal_dpi", dpi)
    set_setting(conn, "thermal_offset_x", _float(form.get("thermal_offset_x"), s["thermal_offset_x"], -20, 20))
    set_setting(conn, "thermal_offset_y", _float(form.get("thermal_offset_y"), s["thermal_offset_y"], -20, 20))
    set_setting(conn, "thermal_density", _int(form.get("thermal_density"), s["thermal_density"], 0, 15))
    set_setting(conn, "thermal_upside_down", bool(form.get("thermal_upside_down")))
    if form.get("thermal_font") in labels.FONTS:
        set_setting(conn, "thermal_font", form.get("thermal_font"))
    if form.get("thermal_text_size") in labels.SIZES:
        set_setting(conn, "thermal_text_size", form.get("thermal_text_size"))


@router.post("/settings/thermal-test")
async def thermal_test(request: Request, conn=Depends(get_db)):
    """Save the label printer settings, then print a test label with them."""
    form = await request.form()
    with transaction(conn):
        _save_thermal(conn, form, get_settings(conn))
    s = get_settings(conn)
    if not s["thermal_enabled"]:
        return redirect(request, "/settings#thermal", "Settings saved. Tick “Use a label printer” to print a test label")
    try:
        await run_in_threadpool(thermal.print_test, s)
    except thermal.PrinterError as exc:
        return redirect(request, "/settings#thermal", f"⚠️ Settings saved, but the test label wasn't printed: {exc}")
    return redirect(request, "/settings#thermal", "Settings saved and a test label sent. The box should sit evenly inside the label")


@router.post("/settings/notify-test")
def notify_test(request: Request, conn=Depends(get_db)):
    ha.notify(get_settings(conn)["notify_targets"], "Address Book", "Test notification from the Address Book add-on")
    return redirect(request, "/settings", "Test notification sent" if ha.available() else
                    "Not running inside Home Assistant, so nothing was sent")


@router.post("/settings/posting-dates/fetch")
def posting_fetch(request: Request, conn=Depends(get_db)):
    status = posting.fetch_posting_dates(conn, notify=False)
    posting.fetch_bank_holidays(conn)
    return redirect(request, "/settings", status)


@router.post("/settings/posting-dates/check")
def posting_check(request: Request, conn=Depends(get_db)):
    """The same check, run by the page in the background (no form submit or redirect)."""
    status = posting.fetch_posting_dates(conn, notify=False)
    posting.fetch_bank_holidays(conn)
    return JSONResponse({"status": status})


@router.post("/settings/posting-dates")
async def posting_save(request: Request, conn=Depends(get_db)):
    form = await request.form()
    year = _int(form.get("year"), date.today().year, 1900, 2100)
    bad = 0
    for d in posting.get_dates(conn, year):
        new = form.get(f"date_{d['id']}")
        if new is not None and new != d["date"]:
            if not new.strip():
                posting.set_manual(conn, year, d["kind"], d["key"], d["label"], None)
            else:
                iso = validate_iso_date(new)
                if iso:
                    posting.set_manual(conn, year, d["kind"], d["key"], d["label"], iso)
                else:
                    bad += 1
    dest, new_date = (form.get("new_destination") or "").strip(), form.get("new_date")
    if dest and new_date:
        iso = validate_iso_date(new_date)
        if iso:
            kind = "inland" if dest.lower() in ("2nd", "1st") else "international"
            posting.set_manual(conn, year, kind, dest, dest, iso)
        else:
            bad += 1
    msg = "Posting dates saved (ignored invalid date)" if bad else "Posting dates saved"
    return redirect(request, "/settings", msg)


# ----------------------------------------------------------------- exports
@router.get("/export/addresses.csv")
def export_csv(conn=Depends(get_db)):
    return Response(backup.to_csv(conn), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="addresses.csv"'})


@router.get("/export/people.csv")
def export_people_csv(conn=Depends(get_db)):
    return Response(backup.people_csv(conn), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="people.csv"'})


@router.get("/export/birthdays.csv")
def export_birthdays_csv(conn=Depends(get_db)):
    return Response(backup.birthdays_csv(conn), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="birthdays.csv"'})


@router.get("/export/addresses.xlsx")
def export_xlsx(conn=Depends(get_db)):
    return Response(backup.to_xlsx(conn),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="addresses.xlsx"'})


@router.get("/export/backup.json")
def export_json(conn=Depends(get_db)):
    return Response(backup.to_json(conn), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="address-book-{date.today()}.json"'})


@router.post("/restore")
async def restore(request: Request, conn=Depends(get_db)):
    form = await request.form()
    if (form.get("confirm") or "").strip().upper() != "RESTORE":
        return redirect(request, "/settings", "Type RESTORE to confirm")
    upload = form.get("file")
    if upload is None or not getattr(upload, "filename", ""):
        return redirect(request, "/settings", "Choose a backup file")
    raw = await read_upload(upload)
    if raw is None:
        return redirect(request, "/settings", "That backup file is too big")
    try:
        n = backup.restore_json(conn, raw.decode("utf-8"))
    except Exception as exc:
        return redirect(request, "/settings", f"Restore failed, nothing changed: {exc}")
    return redirect(request, "/", f"Restored {n} records from the backup")
