"""Royal Mail last posting dates, UK bank holidays and post-by calculations."""
from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta
from html.parser import HTMLParser

import httpx

from . import ha
from .db import get_setting, get_settings, now_iso, set_setting, transaction
from .textutil import canonical_country, country_region, destination_countries, is_uk

log = logging.getLogger(__name__)

ROYAL_MAIL_URL = "https://www.royalmail.com/christmas/last-posting-dates"
# Tried in order: Royal Mail's site blocks requests that don't look like a browser.
ROYAL_MAIL_URLS = [ROYAL_MAIL_URL, "https://www.royalmail.com/last-posting-dates"]
BROWSER_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/131.0.0.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-GB,en;q=0.9",
    "Accept-Encoding": "gzip, deflate",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
}
BANK_HOLIDAYS_URL = "https://www.gov.uk/bank-holidays.json"

# Published by Royal Mail for Christmas 2026; used until the live page is read.
BUNDLED = {
    2026: [
        ("inland", "2nd", "2nd Class, 2nd Class Signed For", "2026-12-18"),
        ("inland", "Tracked 48", "Royal Mail Tracked 48", "2026-12-19"),
        ("inland", "1st", "1st Class, 1st Class Signed For, Tracked 24", "2026-12-21"),
        ("inland", "Special Delivery", "Special Delivery Guaranteed", "2026-12-23"),
        ("international", "Europe", "Europe", "2026-12-11"),
        ("international", "Belgium, France, Germany, Ireland, Netherlands, Spain, Switzerland",
         "Belgium, France, Germany, Ireland, Netherlands, Spain, Switzerland", "2026-12-15"),
        ("international", "USA & Canada", "USA & Canada", "2026-12-12"),
    ]
}

MONTHS = {"nov": 11, "november": 11, "dec": 12, "december": 12}
DATE_RE = re.compile(
    r"(?:(?:mon|tues|wednes|thurs|fri|satur|sun)day\s+)?(\d{1,2})(?:st|nd|rd|th)?\s+(november|december|nov|dec)\b",
    re.IGNORECASE)


# ----------------------------------------------------------- page parsing
class _TableParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows: list[list[str]] = []
        self.text: list[str] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1
        elif tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []
        elif tag == "br" and self._cell is not None:
            self._cell.append(" ")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._skip = max(0, self._skip - 1)
        elif tag in ("td", "th") and self._row is not None and self._cell is not None:
            self._row.append(re.sub(r"\s+", " ", "".join(self._cell)).strip())
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if any(self._row):
                self.rows.append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._skip:
            return
        self.text.append(data)
        if self._cell is not None:
            self._cell.append(data)


def _parse_date(text: str, year: int) -> str | None:
    m = DATE_RE.search(text or "")
    if not m:
        return None
    try:
        return date(year, MONTHS[m.group(2).lower()], int(m.group(1))).isoformat()
    except ValueError:
        return None


def clean_label(text: str) -> str:
    """'Royal Mail Tracked 48®†' -> 'Royal Mail Tracked 48'."""
    text = re.sub(r"[®™†‡*]", "", text or "")
    return re.sub(r"\s+", " ", text).strip()


def _is_parcelforce(text: str) -> bool:
    """Parcelforce rows show only product codes (express48, express10…); not needed for cards."""
    words = (text or "").split()
    return bool(words) and all(re.fullmatch(r"express\w*", w, re.I) for w in words)


def parse_royal_mail(html: str, year: int) -> list[tuple[str, str, str, str]]:
    """Return rows of (kind, key, label, iso_date). Raises ValueError if the page looks wrong."""
    p = _TableParser()
    p.feed(html)
    text = re.sub(r"\s+", " ", " ".join(p.text))
    if f"Christmas {year}" not in text and f"posting dates {year}" not in text.lower():
        raise ValueError(f"The page doesn't mention Christmas {year} yet")
    rows: dict[tuple[str, str], tuple] = {}
    for cells in p.rows:
        cells = [c for c in cells if c is not None]
        if len(cells) != 2:
            continue
        first, second = cells
        d_first, d_second = _parse_date(first, year), _parse_date(second, year)
        if d_first and not d_second:
            services = second
            if re.search(r"\b2nd Class\b", services, re.I):
                rows[("inland", "2nd")] = ("inland", "2nd", services, d_first)
            if re.search(r"\b1st Class\b", services, re.I):
                rows[("inland", "1st")] = ("inland", "1st", services, d_first)
            if not re.search(r"\b(1st|2nd) Class\b", services, re.I) and not _is_parcelforce(services):
                label = clean_label(services)
                rows[("inland", label[:80])] = ("inland", label[:80], label, d_first)
        elif d_second and not d_first:
            if re.search(r"destination|bfpo|last posting", first, re.I):
                continue
            label = clean_label(first)
            rows[("international", label[:120])] = ("international", label[:120], label, d_second)
    out = list(rows.values())
    if not any(r[0] == "inland" and r[1] == "2nd" for r in out):
        raise ValueError("Couldn't find the 2nd Class date on the page")
    return out


# ------------------------------------------------------------ storage
def store_dates(conn, year: int, rows, source: str) -> list[str]:
    """Replace non-manual rows for the year. Returns a list of human-readable changes."""
    existing = {(r["kind"], r["key"]): dict(r) for r in conn.execute(
        "SELECT * FROM posting_dates WHERE year=?", (year,))}
    changes = []
    with transaction(conn):
        for kind, key, label, iso in rows:
            old = existing.get((kind, key))
            if old and old["source"] == "manual":
                continue
            if old and old["date"] != iso and old["source"] != "bundled":
                changes.append(f"{label}: {old['date']} → {iso}")
            conn.execute(
                "INSERT INTO posting_dates(year, kind, key, label, date, source, fetched_at)"
                " VALUES(?,?,?,?,?,?,?) ON CONFLICT(year, kind, key) DO UPDATE SET"
                " label=excluded.label, date=excluded.date, source=excluded.source,"
                " fetched_at=excluded.fetched_at",
                (year, kind, key, label, iso, source, now_iso()))
        if source == "royalmail":
            keys = {(k, key) for k, key, _, _ in rows}
            for (kind, key), old in existing.items():
                # Royal Mail's latest list wins: drop rows it no longer has (yours are kept).
                if old["source"] in ("bundled", "royalmail") and (kind, key) not in keys:
                    conn.execute("DELETE FROM posting_dates WHERE id=?", (old["id"],))
    return changes


def seed_bundled(conn) -> None:
    for year, rows in BUNDLED.items():
        if not conn.execute("SELECT 1 FROM posting_dates WHERE year=?", (year,)).fetchone():
            store_dates(conn, year, rows, "bundled")


def get_dates(conn, year: int) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT * FROM posting_dates WHERE year=? ORDER BY kind, date, label", (year,))]


def set_manual(conn, year: int, kind: str, key: str, label: str, iso: str | None) -> None:
    with transaction(conn):
        if not iso:
            conn.execute("DELETE FROM posting_dates WHERE year=? AND kind=? AND key=?", (year, kind, key))
            return
        conn.execute(
            "INSERT INTO posting_dates(year, kind, key, label, date, source, fetched_at)"
            " VALUES(?,?,?,?,?, 'manual', ?) ON CONFLICT(year, kind, key) DO UPDATE SET"
            " date=excluded.date, source='manual', label=excluded.label",
            (year, kind, key, label, iso, now_iso()))


def deadline_for(dates: list[dict], country: str, uk_class: str = "2nd") -> dict | None:
    """Pick the posting date that applies to an address in `country`.

    Returns {'date', 'label', 'estimate'} or None if nothing applies.
    """
    if is_uk(country):
        for d in dates:
            if d["kind"] == "inland" and d["key"] == uk_class:
                return {"date": d["date"], "label": f"UK {uk_class} Class", "estimate": False}
        return None
    name = canonical_country(country)
    intl = [d for d in dates if d["kind"] == "international"]
    for d in intl:
        if name in destination_countries(d["key"]):
            return {"date": d["date"], "label": d["label"], "estimate": False}
    region = country_region(country)
    for d in intl:
        k = d["key"].strip().lower()
        if (region == "europe" and k == "europe") or (region == "world" and k in ("rest of world", "rest of the world", "worldwide")):
            return {"date": d["date"], "label": d["label"], "estimate": False}
    return None


# --------------------------------------------------------- fetching
def _short_error(exc: Exception) -> str:
    """One short line for the status message (details go to the add-on log)."""
    if isinstance(exc, httpx.HTTPStatusError):
        return f"the site answered {exc.response.status_code}"
    if isinstance(exc, httpx.TimeoutException):
        return "the site didn't answer in time"
    if isinstance(exc, httpx.HTTPError):
        return "couldn't reach the site"
    text = (str(exc).splitlines() or [""])[0].strip() or exc.__class__.__name__
    return text[:120]


def _fetch_royal_mail(year: int) -> list:
    """Try each Royal Mail page, looking like an ordinary browser; the first that reads wins."""
    last: Exception | None = None
    try:
        import h2  # noqa: F401  (HTTP/2 looks more like a browser, when available)
        http2 = True
    except ImportError:
        http2 = False
    with httpx.Client(http2=http2, headers=BROWSER_HEADERS, timeout=30, follow_redirects=True) as client:
        for url in ROYAL_MAIL_URLS:
            try:
                r = client.get(url)
                r.raise_for_status()
                return parse_royal_mail(r.text, year)
            except Exception as exc:  # try the next page
                log.info("Royal Mail page %s: %r", url, exc)
                last = exc
    raise last or ValueError("No Royal Mail page could be read")


def fetch_posting_dates(conn, year: int | None = None, notify: bool = True) -> str:
    year = year or date.today().year
    settings = get_settings(conn)
    set_setting(conn, "posting_dates_last_check", now_iso())
    try:
        rows = _fetch_royal_mail(year)
    except Exception as exc:
        log.warning("Royal Mail posting dates check failed: %r", exc)
        status = f"Couldn't read Royal Mail's page: {_short_error(exc)}. Previous dates kept."
        set_setting(conn, "posting_dates_status", status)
        had_live = conn.execute("SELECT 1 FROM posting_dates WHERE year=? AND source='royalmail'",
                                (year,)).fetchone()
        if notify and had_live:
            ha.notify(settings["notify_targets"], "Address Book: posting dates", status)
        return status
    first_time = not conn.execute("SELECT 1 FROM posting_dates WHERE year=? AND source='royalmail'",
                                  (year,)).fetchone()
    changes = store_dates(conn, year, rows, "royalmail")
    status = f"Read {len(rows)} dates from Royal Mail on {date.today():%d %b %Y}."
    set_setting(conn, "posting_dates_status", status)
    if notify and (first_time or changes):
        msg = (f"Christmas {year} posting dates are out." if first_time
               else "Royal Mail changed some posting dates: " + "; ".join(changes))
        ha.notify(settings["notify_targets"], "Address Book: posting dates", msg)
    return status


def should_fetch(conn, today: date) -> bool:
    """Weekly from 1 September until this year's dates have been read, then not until next year.

    Royal Mail publishes once a year (usually in October) and the dates don't change after that.
    A failed check is retried the next day. "Check Royal Mail now" in Settings always runs.
    """
    if not (date(today.year, 9, 1) <= today <= date(today.year, 12, 24)):
        return False
    if conn.execute("SELECT 1 FROM posting_dates WHERE year=? AND source='royalmail' LIMIT 1",
                    (today.year,)).fetchone():
        return False
    last = get_setting(conn, "posting_dates_last_check") or ""
    if not last:
        return True
    try:
        last_dt = datetime.fromisoformat(last).date()
    except ValueError:
        return True
    failed = (get_setting(conn, "posting_dates_status") or "").startswith("Couldn't")
    return (today - last_dt).days >= (1 if failed else 7)


# --------------------------------------------------------- bank holidays
def fetch_bank_holidays(conn) -> None:
    division = get_setting(conn, "bank_holiday_division") or "england-and-wales"
    try:
        r = httpx.get(BANK_HOLIDAYS_URL, timeout=30)
        r.raise_for_status()
        events = r.json()[division]["events"]
        set_setting(conn, "bank_holidays", sorted(e["date"] for e in events))
        set_setting(conn, "bank_holidays_fetched", now_iso())
    except Exception as exc:  # pragma: no cover - network
        log.warning("Bank holidays fetch failed: %s", exc)


def subtract_delivery_days(target: date, days: int, holidays: set[str]) -> date:
    """Latest posting date for delivery by `target`, counting Mon-Sat non-holiday days."""
    d = target
    remaining = max(0, int(days))
    while remaining > 0:
        d -= timedelta(days=1)
        if d.weekday() != 6 and d.isoformat() not in holidays:
            remaining -= 1
    while d.weekday() == 6 or d.isoformat() in holidays:
        d -= timedelta(days=1)
    return d


def post_by(target: date, country: str, settings: dict) -> date:
    days = settings["delivery_days_uk"] if is_uk(country) else settings["delivery_days_overseas"]
    return subtract_delivery_days(target, days, set(settings.get("bank_holidays") or []))
