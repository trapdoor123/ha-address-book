"""One-off: turn recurring Todoist birthday tasks into the add-on's birthdays CSV.

Input: a TSV of `due_date<TAB>task content` (one task per line), e.g.
    2027-05-08	Send birthday card to Jane Example (12 May 1980)
Output: CSV with name, day, month, year, lead_days, greeting, note, source_text.

Usage: python todoist_birthdays_to_csv.py tasks.tsv birthdays.csv
"""
from __future__ import annotations

import csv
import re
import sys
from datetime import date

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
DATE_RE = re.compile(r"(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]+)\s*(\d{4}|\d{2}xx)?\s*(\?)?")


def parse_task(content: str, due: date) -> dict:
    note = []
    text = content.strip()
    m = re.search(r"\(([^)]*)\)\s*$", text)
    when = m.group(1) if m else ""
    head = text[: m.start()].strip() if m else text
    # "Send gift card to Pat for Chris's birthday"
    gift = re.match(r"^(.*?)\s+to\s+(\w+)\s+for\s+(.+?)'s birthday$", head, re.I)
    if gift:
        name, greeting = gift.group(3), "gift"
        note.append(f"{gift.group(1)} via {gift.group(2)}")
    else:
        parts = re.match(r"^(.*?)\s+(?:to|for)\s+(.+)$", head, re.I)
        verb, name = (parts.group(1), parts.group(2)) if parts else (head, "")
        v = verb.lower()
        if "wish" in v or "message" in v:
            greeting = "message"
        elif v.startswith("give"):
            greeting = "hand"
        elif v.startswith(("buy", "write")):
            greeting = "post"
            note.append(f"Task said '{verb}': assumed card by post")
        else:
            greeting = "post"
    day = month = year = None
    dm = DATE_RE.search(when)
    if dm and dm.group(2)[:3].lower() in MONTHS:
        day, month = int(dm.group(1)), MONTHS[dm.group(2)[:3].lower()]
        if dm.group(3) and dm.group(3).isdigit() and not dm.group(4):
            year = int(dm.group(3))
        elif dm.group(3):
            note.append(f"Year uncertain ({dm.group(3)}{dm.group(4) or ''})")
    else:
        note.append("No birthday date in the task")
    lead = None
    if day and month:
        try:
            bd = date(due.year, month, day)
        except ValueError:
            bd = date(due.year, 2, 28) if (month == 2 and day == 29) else None
        if bd is not None:
            if bd < due:
                try:
                    bd = date(due.year + 1, month, day)
                except ValueError:
                    bd = date(due.year + 1, 2, 28)
            lead = (bd - due).days
        else:
            day = month = None
            note.append("Invalid birthday date in the task")
    if name.lower() in ("mum", "dad", "mom"):
        note.append("Relationship word: pick the right person")
    return {"name": name.strip(), "day": day or "", "month": month or "", "year": year or "",
            "lead_days": "" if lead is None else lead, "greeting": greeting,
            "note": "; ".join(note), "source_text": content.strip()}


def main(src: str, dst: str) -> None:
    rows = []
    with open(src, encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            due_s, content = line.rstrip("\n").split("\t", 1)
            rows.append(parse_task(content, date.fromisoformat(due_s)))
    rows.sort(key=lambda r: (r["month"] or 99, r["day"] or 99))
    fieldnames = ["name", "day", "month", "year", "lead_days", "greeting", "note", "source_text"]
    with open(dst, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)
    print(f"Wrote {len(rows)} birthdays to {dst}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
