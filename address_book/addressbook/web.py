"""Shared web helpers: templates, database dependency, ingress paths and the HA user."""
from __future__ import annotations

import os
import re
from datetime import date, datetime, timezone
from urllib.parse import quote, urlencode, urlsplit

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
MAX_UPLOAD = 10 * 1024 * 1024
_INGRESS_RE = re.compile(r"^/(?!/)([A-Za-z0-9._~/@-]*)$")


def get_db():
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


def ingress_base(request: Request) -> str:
    raw = (request.headers.get("x-ingress-path") or "").rstrip("/")
    if not raw or not _INGRESS_RE.fullmatch(raw) or ".." in raw.split("/"):
        return ""
    return raw


def safe_redirect_path(path: str | None, default: str = "/") -> str:
    """Allow only local relative paths starting with a single '/'."""
    p = (path or "").strip()
    if not p or not p.startswith("/") or p.startswith("//") or "\\" in p:
        return default
    if any(ord(c) < 32 or ord(c) == 127 for c in p):
        return default
    parts = urlsplit(p)
    if parts.scheme or parts.netloc:
        return default
    return p


async def read_upload(upload, max_bytes: int | None = None) -> bytes | None:
    """Read an uploaded file up to max_bytes; return None if it exceeds the limit."""
    limit = MAX_UPLOAD if max_bytes is None else max_bytes
    data = await upload.read(limit + 1)
    if len(data) > limit:
        return None
    return data


def current_user(request: Request) -> User:
    h = request.headers
    uid = h.get("x-remote-user-id", "")
    name = h.get("x-remote-user-name", "")
    display = h.get("x-remote-user-display-name") or name or ("Local user" if not uid else "HA user")
    return User(uid, name, display)


def redirect(request: Request, path: str, msg: str | None = None, **params) -> RedirectResponse:
    path = safe_redirect_path(path, "/")
    if msg:
        params["msg"] = msg
    path, _, fragment = path.partition("#")
    query = ("&" if "?" in path else "?") + urlencode(params) if params else ""
    return RedirectResponse(ingress_base(request) + path + query + (f"#{quote(fragment)}" if fragment else ""),
                            status_code=303)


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
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def nice_date(value, fmt: str = "%a %-d %b") -> str:
    d = _to_date(value)
    return d.strftime(fmt) if d else ""


def when(value) -> str:
    """Timestamp from the audit log, shown in local time."""
    if not value:
        return ""
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return ""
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
    month = m.get("bday_month")
    if not m.get("bday_day") or not isinstance(month, int) or not (1 <= month <= 12):
        return ""
    text = f"{m['bday_day']} {MONTH_NAMES[month]}"
    if m.get("bday_year"):
        text += f" {m['bday_year']}"
    return text


def status_text(m: dict) -> str:
    """'Moved out', 'Passed away', or 'Passed away 3 March 2026' when the date is known."""
    text = repo.STATUSES.get(m.get("status"), m.get("status") or "")
    if m.get("status") == "deceased":
        from .relationships import date_text
        when = date_text(m.get("died_day"), m.get("died_month"), m.get("died_year"))
        if when:
            text += f" {when}"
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
    label = label or ""
    parts = [x.strip() for x in label.split(",") if x.strip()]
    if len(parts) <= keep + 1:
        return label
    return f"{', '.join(parts[:keep])} +{len(parts) - keep}"


templates.env.filters.update(
    relation_text=repo.relation_text, short_places=short_places, nice_date=nice_date, when=when, birthday_text=birthday_text, days_text=days_text, age_text=age_text, status_text=status_text,
    ordinal=ordinal, address_lines=repo.address_lines, one_line=repo.one_line_address,
    member_name=repo.member_name,
)
templates.env.globals.update(
    GREETINGS=repo.GREETINGS, STATUSES=repo.STATUSES, MONTH_NAMES=MONTH_NAMES, RELATIONS=repo.RELATIONS,
    has_address=repo.has_address, COUNTRIES=addresses.COUNTRIES, END_WORDS=relationships.END_WORD, maps_url=addresses.maps_url,
)
