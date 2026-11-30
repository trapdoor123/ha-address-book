"""Import households from an Excel (or CSV) address list."""
from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime

import openpyxl

from .. import audit, christmas, repo
from ..textutil import (canonical_country, display_name_for, find_postcode, format_members,
                        is_county, is_known_country, is_uk, country_from_postcode_prefix, is_uk_postcode, normalise_postcode,
                        parse_members, titles_known, _norm)

FIELDS = [
    ("ignore", "Ignore"),
    ("title", "Title (Mr, Mrs…)"),
    ("initial", "Initial or first name"),
    ("last_name", "Surname"),
    ("add1", "Address line 1"),
    ("add2", "Address line 2"),
    ("add3", "Address line 3"),
    ("add4", "Address line 4"),
    ("town", "Town"),
    ("county", "County"),
    ("postcode", "Postcode"),
    ("country", "Country"),
    ("xmas_send", "Send Christmas card? (yes/no)"),
    ("xmas_method", "Christmas card: hand or post"),
    ("sent_year", "Christmas card sent (year in heading)"),
    ("received_year", "Christmas card received (year in heading)"),
    ("notes", "Family members / notes"),
    ("phone", "Phone"),
    ("email", "Email"),
]
FIELD_KEYS = {k for k, _ in FIELDS}

TRUE = {"y", "yes", "true", "x", "✓", "✔", "1", "t"}
US_ZIP_RE = re.compile(r"\b[A-Z]{2}\s+\d{5}(?:-\d{4})?$")


def _text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "TRUE" if v else ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    if isinstance(v, (datetime, date)):
        return v.strftime("%d/%m/%Y")
    return str(v).strip()


def _truthy(v) -> bool | None:
    if v is None or v == "":
        return None
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return v != 0
    return str(v).strip().lower() in TRUE


def year_of(header: str) -> int | None:
    m = re.search(r"(19|20)\d{2}", header or "")
    return int(m.group(0)) if m else None


def suggest_field(header: str) -> str:
    h = (header or "").strip().lower()
    if not h:
        return "ignore"
    if re.match(r"^sent\b", h) and year_of(h):
        return "sent_year"
    if re.match(r"^(re?c(ei)?v?e?d|rcvd|recvd|received)\b", h) and year_of(h):
        return "received_year"
    rules = [
        (r"^title$", "title"),
        (r"initial|first ?name|forename", "initial"),
        (r"last ?name|surname|family ?name", "last_name"),
        (r"post ?code|postal ?code|zip", "postcode"),
        (r"^add(ress)?[ _]?(line)?[ _]?1$|line ?1", "add1"),
        (r"^add(ress)?[ _]?(line)?[ _]?2$|line ?2", "add2"),
        (r"^add(ress)?[ _]?(line)?[ _]?3$|line ?3", "add3"),
        (r"^add(ress)?[ _]?(line)?[ _]?4$|line ?4", "add4"),
        (r"^town|^city|post ?town", "town"),
        (r"^county", "county"),
        (r"^country", "country"),
        (r"(xmas|christmas).*(transport|method|deliver|how)", "xmas_method"),
        (r"(send|sendxmas).*(xmas|christmas|card)|(xmas|christmas).*(list|send|\?)", "xmas_send"),
        (r"note|member|names|family|people", "notes"),
        (r"phone|tel|mobile", "phone"),
        (r"e-?mail", "email"),
    ]
    for pattern, field in rules:
        if re.search(pattern, h):
            return field
    return "ignore"


# ------------------------------------------------------------- reading
def read_file(filename: str, data: bytes) -> tuple[dict[str, list[list]], dict[str, list[int]]]:
    """Return ({sheet name: rows}, {sheet name: hidden row numbers}).

    Row numbers are 1-based, as Excel shows them. Rows are hidden by a filter or
    by hand; either way they're imported separately (archived, for review).
    """
    if filename.lower().endswith(".csv"):
        text = data.decode("utf-8-sig", errors="replace")
        return {"CSV": [list(r) for r in csv.reader(io.StringIO(text))]}, {"CSV": []}
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    sheets, hidden = {}, {}
    for ws in wb.worksheets:
        if ws.sheet_state != "visible" and len(wb.worksheets) > 1:
            continue
        rows = []
        for r in ws.iter_rows(values_only=True):
            rows.append(list(r))
            if len(rows) > 5000:
                break
        while rows and not any(v not in (None, "") for v in rows[-1]):
            rows.pop()
        sheets[ws.title] = rows
        hidden[ws.title] = sorted(n for n, d in ws.row_dimensions.items() if d.hidden and n <= len(rows))
    return sheets, hidden


def default_mapping(headers: list) -> list[str]:
    mapping, used = [], set()
    for h in headers:
        f = suggest_field(_text(h))
        if f in used and f not in ("sent_year", "received_year", "notes"):
            f = "ignore"
        used.add(f)
        mapping.append(f)
    return mapping


# ------------------------------------------------------------- parsing
def _parse_address(lines: list[str], postcode_val: str, town_val: str, county_val: str,
                   country_val: str) -> tuple[dict, list[str]]:
    issues: list[str] = []
    lines = [l for l in (s.strip() for s in lines) if l]
    if postcode_val and is_known_country(postcode_val) and not country_val:
        country_val, postcode_val = postcode_val, ""
    postcode = ""
    if postcode_val and is_uk_postcode(postcode_val):
        postcode = normalise_postcode(postcode_val)
    else:
        for i in range(len(lines) - 1, -1, -1):
            if is_uk_postcode(lines[i]):
                postcode = normalise_postcode(lines.pop(i))
                break
            found = find_postcode(lines[i])
            if found:
                postcode, rest = found
                if rest:
                    lines[i] = rest
                else:
                    lines.pop(i)
                break
        if not postcode:
            # Common typo: the letter O instead of zero at the start of the inward code
            for i in range(len(lines) - 1, -1, -1):
                cand = re.sub(r"\s+", " ", lines[i].upper())
                if len(cand) >= 5 and cand[-3] == "O" and is_uk_postcode(cand[:-3] + "0" + cand[-2:]):
                    postcode = normalise_postcode(cand[:-3] + "0" + cand[-2:])
                    issues.append(f"Postcode corrected from '{lines.pop(i)}'")
                    break
        if not postcode and postcode_val:
            postcode = postcode_val.strip()
    country = country_val.strip()
    if not postcode and not country and any(US_ZIP_RE.search(l) for l in lines):
        country = "United States"
    if not postcode and not country:
        for line in lines:
            found = country_from_postcode_prefix(line)
            if found:
                country = found
                break
    if country and lines and is_known_country(lines[-1]):
        lines.pop()
    if not country and lines:
        last = lines[-1]
        if is_known_country(last):
            country = canonical_country(lines.pop())
        elif _norm(last) in ("uk", "united kingdom", "great britain", "gb"):
            lines.pop()
    town, county = town_val.strip(), county_val.strip()
    if not county and len(lines) >= 3 and is_county(lines[-1]):
        county = lines.pop()
    if not town and len(lines) >= 2:
        town = lines.pop()
    if len(lines) > 4:
        lines = lines[:3] + [", ".join(lines[3:])]
    addr = {"line1": "", "line2": "", "line3": "", "line4": "", "town": town, "county": county,
            "postcode": postcode, "country": "" if is_uk(country) else country}
    for i, line in enumerate(lines):
        addr[f"line{i + 1}"] = line
    if not any(addr.values()):
        issues.append("No address")
    elif addr["country"]:
        pass  # overseas formats vary too much to check
    elif not addr["postcode"]:
        issues.append("No postcode")
    elif not is_uk_postcode(addr["postcode"]):
        issues.append(f"'{addr['postcode']}' doesn't look like a UK postcode")
    return addr, issues


def parse(rows: list[list], header_row: int, mapping: list[str], existing: list[dict],
          hidden_rows: list[int] | None = None) -> dict:
    """Turn sheet rows into import candidates. header_row is 0-based; hidden_rows are 1-based."""
    hidden_set = set(hidden_rows or [])
    headers = [_text(h) for h in rows[header_row]]
    data_rows = [(i + 1, r) for i, r in enumerate(rows) if i > header_row
                 and any(_text(v) for v in r)]
    col = {}
    year_cols: list[tuple[int, str, int]] = []  # (index, kind, year)
    for idx, field in enumerate(mapping):
        if field in ("sent_year", "received_year"):
            y = year_of(headers[idx] if idx < len(headers) else "")
            if y:
                year_cols.append((idx, "sent" if field == "sent_year" else "received", y))
        elif field != "ignore" and field not in col:
            col[field] = idx

    years: dict[int, dict] = {}
    for idx, kind, y in year_cols:
        tracked = any(_text(r[idx] if idx < len(r) else None) for _, r in data_rows)
        years.setdefault(y, {"sent": False, "received": False})
        years[y][kind] = years[y][kind] or tracked

    existing_keys = {}
    for h in existing:
        addr = h.get("address") or {}
        if addr.get("postcode"):
            existing_keys[(h["surname"].lower(), addr["postcode"].upper())] = h["id"]
        if h["label_name"]:
            existing_keys[("label", h["label_name"].lower())] = h["id"]

    out, seen = [], {}
    for excel_row, r in data_rows:
        def get(field):
            i = col.get(field)
            return r[i] if i is not None and i < len(r) else None

        issues: list[str] = []
        title, initial, last = _text(get("title")), _text(get("initial")), _text(get("last_name"))
        surname = re.sub(r"^(?:[A-Z]\.?\s+)+", "", last).strip()
        label = re.sub(r"\s+", " ", " ".join(p for p in (title, initial, last) if p)).strip()
        label = re.sub(r"\s*&\s*$", "", label)
        if not label:
            issues.append("No name")
        elif (title and not titles_known(title)) or label.startswith("&") or not last:
            issues.append("Unusual name layout: check the envelope name")

        addr, addr_issues = _parse_address(
            [_text(get(f)) for f in ("add1", "add2", "add3", "add4")],
            _text(get("postcode")), _text(get("town")), _text(get("county")), _text(get("country")))
        issues += addr_issues

        notes = _text(get("notes"))
        members, member_issues = parse_members(notes, surname)

        send = _truthy(get("xmas_send"))
        method_raw = _text(get("xmas_method")).lower()
        method = ("hand" if method_raw.startswith("h") else "post" if method_raw.startswith("p") else None)
        if send and not method:
            issues.append("On the Christmas list but no hand/post given: set to post")
            method = "post"
        if method == "post" and send and not repo.has_address(addr):
            issues.append("Posted Christmas card but no address")

        history: dict[int, dict] = {}
        for idx, kind, y in year_cols:
            v = r[idx] if idx < len(r) else None
            history.setdefault(y, {"sent": None, "received": None})
            if years[y][kind]:
                history[y][kind] = bool(_truthy(v))

        dup = None
        key = (surname.lower(), addr["postcode"].upper()) if addr["postcode"] and surname else None
        if key and key in existing_keys:
            dup = existing_keys[key]
        elif label and ("label", label.lower()) in existing_keys:
            dup = existing_keys[("label", label.lower())]
        if key:
            if key in seen:
                issues.append(f"Same surname and postcode as row {seen[key]}")
            else:
                seen[key] = excel_row

        out.append({
            "row": excel_row,
            "include": dup is None,
            "hidden": excel_row in hidden_set,
            "duplicate_of": dup,
            "label_name": label,
            "surname": surname,
            "display_name": display_name_for(surname, members, label),
            "address": addr,
            "phone": _text(get("phone")),
            "email": _text(get("email")),
            "notes": notes,
            "members": members,
            "members_text": format_members(members, surname),
            "xmas_on_list": bool(send),
            "xmas_method": method,
            "history": {str(k): v for k, v in history.items()},
            "issues": issues + member_issues,
            "member_issues": member_issues,
        })
    return {"rows": out, "years": {str(k): v for k, v in sorted(years.items())}}


def apply_edits(row: dict, label_name: str | None, members_text: str | None) -> dict:
    row = dict(row)
    if label_name is not None and label_name.strip() != row["label_name"]:
        row["label_name"] = label_name.strip()
    if members_text is not None and members_text.strip() != row["members_text"]:
        members, new_issues = parse_members(members_text, row["surname"])
        old = row.get("member_issues", [])
        row["issues"] = [i for i in row["issues"] if i not in old] + new_issues
        row["member_issues"] = new_issues
        row["members"] = members
        row["members_text"] = members_text.strip()
        row["display_name"] = display_name_for(row["surname"], members, row["label_name"])
    return row


def commit(conn, user: audit.User, parsed: dict, filename: str, edits: dict[int, dict]) -> tuple[int, int, int]:
    """Create households. Returns (batch id, imported count, flagged count)."""
    rows = []
    for r in parsed["rows"]:
        e = edits.get(r["row"], {})
        if not e.get("include", r["include"]):
            continue
        rows.append(apply_edits(r, e.get("label_name"), e.get("members_text")))
    batch = audit.start_batch(conn, user, f"Imported {len(rows)} households from {filename}")
    season_ids: dict[int, int] = {}
    flagged = 0
    for r in rows:
        tags = [repo.CHECK_TAG] if r["issues"] else []
        archive = bool(r.get("hidden")) and edits.get(r["row"], {}).get("archive", True)
        if archive:
            tags.append(repo.HIDDEN_TAG)  # imported out of the way, for a quick review
        else:
            flagged += bool(r["issues"])
        hid = repo.create_household(conn, batch, {
            "display_name": r["display_name"], "label_name": r["label_name"], "surname": r["surname"],
            "phone": r["phone"], "email": r["email"], "tags": repo.tags_text(tags),
            "notes": r["notes"], "xmas_on_list": int(r["xmas_on_list"]), "xmas_method": r["xmas_method"],
            "archived": int(archive),
        }, r["address"], r["members"])
        for y, h in r["history"].items():
            if not (h.get("sent") or h.get("received")):
                continue
            year = int(y)
            if year not in season_ids:
                tr = parsed["years"].get(y, {"sent": True, "received": True})
                season_ids[year] = christmas.ensure_season(conn, batch, year, tr["sent"], tr["received"])
            sent = bool(h.get("sent"))
            audit.insert(conn, batch, "mailing_recipients", {
                "mailing_id": season_ids[year], "household_id": hid, "sending": int(sent),
                "method": r["xmas_method"] or "post", "written": int(sent), "sent": int(sent),
                "received": int(bool(h.get("received")))})
    return batch, len(rows), flagged
