"""Shared web helpers: templates, database dependency, ingress paths and the HA user."""
from __future__ import annotations

import os
from datetime import date, datetime, timezone
from urllib.parse import urlencode

from fastapi import Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates

from . import addresses, relationships, repo
from .audit import User
from .birthdays import ordinal
from .db import connect

BASE_DIR = os.path.dirname(__file__)
templates = Jinja2Templates(directory=os.path.join(BASE_DIR, "templates"))

MONTH_NAMES = ["", "January", "February", "March", "April", "May", "June", "July", "August",
               "September", "October", "November", "December"]


def get_db():
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


def ingress_base(request: Request) -> str:
    return (request.headers.get("x-ingress-path") or "").rstrip("/")


def current_user(request: Request) -> User:
    h = request.headers
    uid = h.get("x-remote-user-id", "")
    name = h.get("x-remote-user-name", "")
    display = h.get("x-remote-user-display-name") or name or ("Local user" if not uid else "HA user")
    return User(uid, name, display)


def redirect(request: Request, path: str, msg: str | None = None, **params) -> RedirectResponse:
    if msg:
        params["msg"] = msg
    query = ("&" if "?" in path else "?") + urlencode(params) if params else ""
    return RedirectResponse(ingress_base(request) + path + query, status_code=303)


def render(request: Request, template: str, **ctx):
    ctx.setdefault("msg", request.query_params.get("msg"))
    ctx.update(base=ingress_base(request), user=current_user(request), today=date.today())
    return templates.TemplateResponse(request, template, ctx)


# ------------------------------------------------------------------ filters
def _to_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str) and value:
        return date.fromisoformat(value[:10])
    return None


def nice_date(value, fmt: str = "%a %-d %b") -> str:
    d = _to_date(value)
    return d.strftime(fmt) if d else ""


def when(value) -> str:
    """Timestamp from the audit log, shown in local time."""
    if not value:
        return ""
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    local = dt.astimezone()
    today = date.today()
    if local.date() == today:
        return local.strftime("Today %H:%M")
    if (today - local.date()).days == 1:
        return local.strftime("Yesterday %H:%M")
    return local.strftime("%-d %b %Y %H:%M")


def birthday_text(m: dict) -> str:
    if not m.get("bday_day") or not m.get("bday_month"):
        return ""
    text = f"{m['bday_day']} {MONTH_NAMES[m['bday_month']]}"
    if m.get("bday_year"):
        text += f" {m['bday_year']}"
    return text


def age_text(m: dict, today: date | None = None) -> str:
    """'30', or 'about 19' when only an estimated birth year is known; '' if unknown."""
    year = m.get("bday_year")
    if not year or m.get("status") == "deceased":
        return ""
    today = today or date.today()
    if m.get("bday_day") and m.get("bday_month"):
        age = today.year - year - ((m["bday_month"], m["bday_day"]) > (today.month, today.day))
        estimated = False
    else:
        age, estimated = today.year - year, True
    estimated = estimated or f"born about {year}" in (m.get("notes") or "")
    if age < 0:
        return ""
    return f"about {age}" if estimated else str(age)


def days_text(n: int) -> str:
    if n == 0:
        return "today"
    if n == 1:
        return "tomorrow"
    if n < 0:
        return f"{-n} days ago"
    return f"in {n} days"


def short_places(label: str, keep: int = 2) -> str:
    """'Belgium, France, Germany, Ireland' -> 'Belgium, France +2'."""
    parts = [x.strip() for x in (label or "").split(",") if x.strip()]
    if len(parts) <= keep + 1:
        return label
    return f"{', '.join(parts[:keep])} +{len(parts) - keep}"


templates.env.filters.update(
    short_places=short_places, nice_date=nice_date, when=when, birthday_text=birthday_text, days_text=days_text, age_text=age_text,
    ordinal=ordinal, address_lines=repo.address_lines, one_line=repo.one_line_address,
    member_name=repo.member_name,
)
templates.env.globals.update(
    GREETINGS=repo.GREETINGS, STATUSES=repo.STATUSES, MONTH_NAMES=MONTH_NAMES,
    has_address=repo.has_address, COUNTRIES=addresses.COUNTRIES, END_WORDS=relationships.END_WORD, maps_url=addresses.maps_url,
)
