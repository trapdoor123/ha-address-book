"""Regression tests for the code-review items not already covered in test_security_and_bugs.py."""
from __future__ import annotations

import csv
import importlib.util
import json
import os
import re
from datetime import date

import pytest

from addressbook import audit, backup, christmas, repo
from addressbook.db import get_setting, transaction

TEMPLATES = os.path.join(os.path.dirname(__file__), "..", "address_book", "addressbook", "templates")
TOOL = os.path.join(os.path.dirname(__file__), "..", "tools", "todoist_birthdays_to_csv.py")


def _household(client, conn, surname: str, **extra) -> int:
    client.post("/households/new", data={"label_name": f"Mr A {surname}", "surname": surname, **extra})
    return conn.execute("SELECT id FROM households WHERE surname=? ORDER BY id DESC", (surname,)).fetchone()[0]


def _member(client, conn, hid: int, first: str, **extra) -> int:
    client.post(f"/households/{hid}/members/new", data={"kind": "person", "first_name": first, **extra})
    return conn.execute("SELECT id FROM members WHERE household_id=? AND first_name=? ORDER BY id DESC",
                        (hid, first)).fetchone()[0]


# --------------------------------------------------------------- Bin empty
def test_bin_empty_with_every_kind_of_child_row(client, conn):
    """Every table that points at a binned household or person is cleared before the household goes."""
    live = _household(client, conn, "Live", line1="1 Live St", postcode="AB1 2DE")
    dead = _household(client, conn, "Dead", line1="2 Dead St", postcode="AB1 2DE")
    alex = _member(client, conn, live, "Alex", bday_day="1", bday_month="6")
    bo = _member(client, conn, dead, "Bo", bday_day="2", bday_month="7")
    with transaction(conn):
        b = audit.start_batch(conn, audit.SYSTEM, "setup")
        pid = audit.insert(conn, b, "partnerships", {"member_a": alex, "member_b": bo, "kind": "married"})
        # Alex (who stays) took Bo's surname at the wedding: this row survives and points at the partnership
        nh = audit.insert(conn, b, "name_history", {"member_id": alex, "first_name": "Alex", "surname": "Live",
                                                    "partnership_id": pid})
        audit.insert(conn, b, "name_history", {"member_id": bo, "first_name": "Bo", "surname": "Old"})
        audit.insert(conn, b, "birthday_cards", {"member_id": bo, "year": 2026})
        audit.insert(conn, b, "quality_acks", {"household_id": dead, "rule_key": "x", "fingerprint": "y"})
        sid = christmas.ensure_season(conn, b, 2026)
        christmas.add_recipient(conn, b, sid, dead)
        christmas.add_recipient(conn, b, sid, live)
    client.post(f"/households/{dead}/delete")

    r = client.post("/bin/empty")
    assert r.status_code == 200 and "1 households removed for good" in r.text
    assert conn.execute("SELECT COUNT(*) FROM households WHERE id=?", (dead,)).fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM partnerships WHERE id=?", (pid,)).fetchone()[0] == 0
    # The surviving partner keeps their name history, just without the link to the removed partnership
    assert conn.execute("SELECT partnership_id FROM name_history WHERE id=?", (nh,)).fetchone()[0] is None
    # The live household and the season itself are untouched
    assert conn.execute("SELECT COUNT(*) FROM mailing_recipients WHERE household_id=?", (live,)).fetchone()[0] == 1
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_bin_restore_twice_leaves_no_empty_batch(client, conn):
    hid = _household(client, conn, "Twice")
    client.post(f"/households/{hid}/delete")
    client.post(f"/bin/restore/households/{hid}")
    before = conn.execute("SELECT COUNT(*) FROM batches").fetchone()[0]
    r = client.post(f"/bin/restore/households/{hid}")
    assert "Nothing to restore" in r.text
    assert conn.execute("SELECT COUNT(*) FROM batches").fetchone()[0] == before


# -------------------------------------------------------------- merging
def test_merge_duplicate_partnership_keeps_name_change_link(client, conn):
    """If both records were partnered with the same person, the kept partnership inherits linked name changes."""
    h = _household(client, conn, "Dup")
    keep, drop, sam = (_member(client, conn, h, n) for n in ("Gerry", "Gerald", "Sam"))
    with transaction(conn):
        b = audit.start_batch(conn, audit.SYSTEM, "setup")
        p_keep = audit.insert(conn, b, "partnerships", {"member_a": keep, "member_b": sam, "kind": "married"})
        p_drop = audit.insert(conn, b, "partnerships", {"member_a": sam, "member_b": drop, "kind": "married"})
        nh = audit.insert(conn, b, "name_history", {"member_id": sam, "first_name": "Sam", "surname": "Was",
                                                    "partnership_id": p_drop})
        audit.insert(conn, b, "birthday_cards", {"member_id": keep, "year": 2026})
        audit.insert(conn, b, "birthday_cards", {"member_id": drop, "year": 2026})
    with transaction(conn):
        b = audit.start_batch(conn, audit.SYSTEM, "merge")
        repo.merge_members(conn, b, keep, drop)
    assert conn.execute("SELECT deleted_at FROM partnerships WHERE id=?", (p_drop,)).fetchone()[0]
    assert conn.execute("SELECT deleted_at FROM partnerships WHERE id=?", (p_keep,)).fetchone()[0] is None
    assert conn.execute("SELECT partnership_id FROM name_history WHERE id=?", (nh,)).fetchone()[0] == p_keep
    # One card log per year, not two
    assert conn.execute("SELECT COUNT(*) FROM birthday_cards WHERE member_id=? AND deleted_at IS NULL",
                        (keep,)).fetchone()[0] == 1

    # The whole merge undoes cleanly
    r = client.post(f"/undo/batch/{b}")
    assert "changed again" not in r.text
    assert conn.execute("SELECT deleted_at FROM members WHERE id=?", (drop,)).fetchone()[0] is None
    assert conn.execute("SELECT partnership_id FROM name_history WHERE id=?", (nh,)).fetchone()[0] == p_drop


def test_merge_with_missing_or_deleted_member_is_a_no_op(client, conn):
    h = _household(client, conn, "Gone")
    a, b_ = _member(client, conn, h, "A"), _member(client, conn, h, "B")
    client.post(f"/members/{b_}/delete")
    with transaction(conn):
        batch = audit.start_batch(conn, audit.SYSTEM, "merge")
        repo.merge_members(conn, batch, a, b_)
        repo.merge_members(conn, batch, a, 999999)
        assert audit.discard_if_empty(conn, batch)


# ------------------------------------------------------------------ undo
def test_undo_batch_that_creates_then_edits(client, conn):
    """Two people moving out of one household in one go: create + several edits of the same rows."""
    h = _household(client, conn, "Move")
    a, b_ = _member(client, conn, h, "A"), _member(client, conn, h, "B")
    with transaction(conn):
        batch = audit.start_batch(conn, audit.SYSTEM, "both moved out")
        new_h = audit.insert(conn, batch, "households", {"display_name": "New", "surname": "Move"})
        audit.update(conn, batch, "members", a, {"household_id": new_h})
        audit.update(conn, batch, "households", h, {"label_name": "Mr B Move"})
        audit.update(conn, batch, "members", b_, {"household_id": new_h})
        audit.update(conn, batch, "households", h, {"label_name": "Nobody"})
        audit.update(conn, batch, "households", new_h, {"label_name": "A and B"})
    r = client.post(f"/undo/batch/{batch}")
    assert r.status_code == 200 and "changed again" not in r.text
    assert conn.execute("SELECT label_name FROM households WHERE id=?", (h,)).fetchone()[0] == "Mr A Move"
    assert {r[0] for r in conn.execute("SELECT household_id FROM members WHERE id IN (?,?)", (a, b_))} == {h}
    assert conn.execute("SELECT deleted_at FROM households WHERE id=?", (new_h,)).fetchone()[0]


def test_undo_batch_already_undone_piecemeal_makes_no_empty_batch(client, conn):
    h = _household(client, conn, "Piece")
    with transaction(conn):
        batch = audit.start_batch(conn, audit.SYSTEM, "two edits")
        audit.update(conn, batch, "households", h, {"notes": "one"})
        audit.update(conn, batch, "households", h, {"phone": "0123"})
    for (rid,) in conn.execute("SELECT id FROM revisions WHERE batch_id=? ORDER BY id DESC", (batch,)).fetchall():
        client.post(f"/undo/revision/{rid}")
    before = conn.execute("SELECT COUNT(*) FROM batches").fetchone()[0]
    r = client.post(f"/undo/batch/{batch}")
    assert "already been undone" in r.text
    assert conn.execute("SELECT COUNT(*) FROM batches").fetchone()[0] == before


def test_audit_rejects_bad_columns_and_id_updates(client, conn):
    h = _household(client, conn, "Cols")
    with transaction(conn):
        b = audit.start_batch(conn, audit.SYSTEM, "x")
        with pytest.raises(ValueError):
            audit.update(conn, b, "households", h, {"id": 999})
        with pytest.raises(ValueError):
            audit.update(conn, b, "households", h, {"notes=notes, display_name": "x"})
        with pytest.raises(ValueError):
            audit.update(conn, b, "sqlite_master", 1, {"name": "x"})


def test_restore_clears_import_sessions_and_rejects_malformed_tables(client, conn):
    _household(client, conn, "Keep")
    good = backup.to_json(conn)
    with transaction(conn):
        conn.execute("INSERT INTO import_sessions(kind, filename, created_at, data) VALUES('excel','x','2026',"
                     "'{\"parsed\": {\"rows\": [{\"household_id\": 999}]}}')")
    backup.restore_json(conn, good)
    assert conn.execute("SELECT COUNT(*) FROM import_sessions").fetchone()[0] == 0

    bad = json.loads(good)
    bad["tables"]["households"] = "not a list"
    with pytest.raises(ValueError):
        backup.restore_json(conn, json.dumps(bad))
    bad["tables"]["households"] = [1, 2]
    with pytest.raises(ValueError):
        backup.restore_json(conn, json.dumps(bad))


# -------------------------------------------------------- web boundaries
@pytest.mark.parametrize("raw,expected", [
    ("/api/hassio_ingress/abc123", "/api/hassio_ingress/abc123"),
    ("/api/hassio_ingress/abc123/", "/api/hassio_ingress/abc123"),
    ("//evil.example", ""), ("/a/../b", ""), ('/a"onmouseover=x', ""), ("/a b", ""),
    ("/a<b>", ""), ("https://evil.example", ""), ("relative", ""),
])
def test_ingress_base_only_accepts_safe_paths(raw, expected):
    from starlette.requests import Request
    from addressbook.web import ingress_base
    req = Request({"type": "http", "headers": [(b"x-ingress-path", raw.encode())]})
    assert ingress_base(req) == expected


@pytest.mark.parametrize("raw,ok", [
    ("/households/1", True), ("/birthdays?view=months", True), ("//evil.example", False),
    ("/\\evil.example", False), ("https://evil.example", False), ("javascript:alert(1)", False),
    ("/x\r\nLocation: https://evil.example", False), ("", False), (None, False),
])
def test_safe_redirect_path(raw, ok):
    from addressbook.web import safe_redirect_path
    assert safe_redirect_path(raw, "/default") == (raw if ok else "/default")


def test_christmas_show_filter_is_allowlisted(client, conn):
    h = _household(client, conn, "Show", xmas_on_list="1")
    client.post("/christmas/2026/start")
    rid = conn.execute("SELECT id FROM mailing_recipients WHERE household_id=?", (h,)).fetchone()[0]
    r = client.get("/christmas/2026?show=%3Cscript%3E")
    assert r.status_code == 200 and "<script>" not in r.text
    r = client.post(f"/christmas/r/{rid}/method?show=evil%26x%3D1", data={"method": "hand"}, follow_redirects=False)
    # The unknown filter isn't carried over (only a message and the card's anchor are added).
    loc = r.headers["location"]
    assert loc.split("?")[0].split("#")[0] == "/christmas/2026" and "evil" not in loc and "show=" not in loc
    assert "x=1" not in loc and "&x" not in loc
    r = client.post(f"/christmas/r/{rid}/method?show=all", data={"method": "post"}, follow_redirects=False)
    # An allowed filter is kept, ahead of the message, and the page goes back to the card.
    assert r.headers["location"].startswith("/christmas/2026?show=all&msg=") and r.headers["location"].endswith(f"#r{rid}")
    assert client.get("/christmas/99999").status_code == 400


def test_christmas_toggle_on_deleted_recipient_is_404(client, conn):
    h = _household(client, conn, "Tog", xmas_on_list="1")
    client.post("/christmas/2026/start")
    rid = conn.execute("SELECT id FROM mailing_recipients WHERE household_id=?", (h,)).fetchone()[0]
    with transaction(conn):
        b = audit.start_batch(conn, audit.SYSTEM, "x")
        audit.soft_delete(conn, b, "mailing_recipients", rid)
    assert client.post(f"/christmas/r/{rid}/sent").status_code == 404


def test_history_user_filter_is_url_encoded(client, conn):
    with transaction(conn):
        for i in range(35):
            b = audit.start_batch(conn, audit.User("a&b c", "a&b c", "a&b c"), f"change {i}")
            audit.insert(conn, b, "households", {"display_name": f"H{i}"})
    r = client.get("/history?user=a%26b%20c")
    assert r.status_code == 200
    assert "user=a%26b%20c" in r.text and "user=a&b c" not in r.text


def test_no_data_confirm_on_buttons_and_no_safe_filters():
    for name in os.listdir(TEMPLATES):
        text = open(os.path.join(TEMPLATES, name), encoding="utf-8").read()
        assert not re.search(r"<button[^>]*data-confirm", text), name
        assert not re.search(r"\|\s*safe\b", text), name


# ---------------------------------------------------------- route inputs
def test_self_partnership_is_refused(client, conn):
    h = _household(client, conn, "Self")
    a = _member(client, conn, h, "Ann", surname="Self")
    client.post(f"/members/{a}/partner", data={"partner": str(a), "kind": "married"})
    assert conn.execute("SELECT COUNT(*) FROM partnerships").fetchone()[0] == 0


def test_partnership_impossible_start_date_is_dropped(client, conn):
    h = _household(client, conn, "Wed")
    a, b_ = _member(client, conn, h, "Ann", surname="Wed"), _member(client, conn, h, "Bob", surname="Wed")
    client.post(f"/members/{a}/partner", data={"partner": str(b_), "kind": "married", "living": "stay",
                                               "start_day": "31", "start_month": "4", "start_year": "2010"})
    row = conn.execute("SELECT start_day, start_month, start_year FROM partnerships").fetchone()
    assert (row[0], row[1]) == (None, None) and row[2] == 2010
    assert client.get("/").status_code == 200


def test_move_needs_an_address_and_a_real_date(client, conn):
    h = _household(client, conn, "Mover", line1="1 Old Rd", postcode="AB1 2DE")
    r = client.post(f"/households/{h}/move", data={"moved_on": "2026-01-01"})
    assert "Enter the new address first" in r.text
    assert conn.execute("SELECT COUNT(*) FROM addresses WHERE household_id=?", (h,)).fetchone()[0] == 1
    r = client.post(f"/households/{h}/move", data={"line1": "2 New Rd", "postcode": "AB1 2DF",
                                                    "moved_on": "2026-02-31"})
    assert r.status_code == 200
    assert client.get("/").status_code == 200 and client.get(f"/households/{h}").status_code == 200


def test_deleted_member_edit_and_delete_are_404(client, conn):
    h = _household(client, conn, "Del")
    m = _member(client, conn, h, "Dee")
    client.post(f"/members/{m}/delete")
    batches = conn.execute("SELECT COUNT(*) FROM batches").fetchone()[0]
    assert client.post(f"/members/{m}/delete").status_code == 404
    assert client.post(f"/members/{m}/edit", data={"first_name": "X"}).status_code == 404
    assert conn.execute("SELECT COUNT(*) FROM batches").fetchone()[0] == batches


def test_labels_skip_deleted_people(client, conn):
    h = _household(client, conn, "Lab", line1="1 Label Rd", postcode="AB1 2DE")
    m = _member(client, conn, h, "Lou")
    client.post(f"/members/{m}/delete")
    r = client.get(f"/labels/prepare?items=m:{m}")
    assert "Pick at least one household" in r.text


def test_posting_dates_reject_bad_existing_dates_and_years(client, conn):
    client.post("/settings/posting-dates", data={"year": "2026", "new_destination": "Mars", "new_date": "2026-12-01"})
    pid = conn.execute("SELECT id FROM posting_dates WHERE key='Mars'").fetchone()[0]
    client.post("/settings/posting-dates", data={"year": "2026", f"date_{pid}": "2026-13-45"})
    assert conn.execute("SELECT date FROM posting_dates WHERE id=?", (pid,)).fetchone()[0] == "2026-12-01"
    assert client.post("/settings/posting-dates", data={"year": "abc"}).status_code == 200
    assert client.get("/christmas/2026").status_code == 200


def test_settings_bounds_and_import_header_line(client, conn):
    client.post("/settings", data={"section": "posting", "delivery_days_uk": "-5", "delivery_days_overseas": "x",
                                   "default_lead_days": "100000"})
    assert get_setting(conn, "delivery_days_uk") == 1
    assert get_setting(conn, "default_lead_days") == 60
    from conftest import sample_xlsx
    r = client.post("/import/excel", files={"file": ("list.xlsx", sample_xlsx())})
    sid = re.search(r"/import/excel/(\d+)/map", str(r.url)).group(1)
    for line in ("0", "999", "abc", "-1"):
        assert client.get(f"/import/excel/{sid}/map?header_line={line}").status_code == 200
    assert client.post(f"/import/excel/{sid}/map", data={"header_row": "zz"}).status_code == 200


def test_birthday_import_rejects_impossible_dates(client, conn):
    from addressbook.importers import birthdays as bimport
    rows = bimport.parse_csv("name,day,month,year\nA,31,2,\nB,29,2,2001\nC,29,2,2000\nD,29,2,\nE,1,13,\n")
    got = {r["name"]: (r["day"], r["month"]) for r in rows}
    assert got == {"A": (None, None), "B": (None, None), "C": (29, 2), "D": (29, 2), "E": (None, None)}


# ------------------------------------------------------------ Todoist tool
def _tool():
    spec = importlib.util.spec_from_file_location("todoist_tool", TOOL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_todoist_tool_invalid_and_leap_dates():
    tool = _tool()
    bad = tool.parse_task("Send birthday card to Jane Example (31 Feb 1980)", date(2027, 2, 20))
    assert bad["day"] == "" and bad["month"] == "" and "Invalid birthday date" in bad["note"]
    leap = tool.parse_task("Send birthday card to Lee Example (29 Feb 2000)", date(2027, 2, 20))
    assert (leap["day"], leap["month"]) == (29, 2) and leap["lead_days"] == 8


def test_todoist_tool_empty_input(tmp_path):
    tool = _tool()
    src, dst = tmp_path / "in.tsv", tmp_path / "out.csv"
    src.write_text("\n", encoding="utf-8")
    tool.main(str(src), str(dst))
    with open(dst, encoding="utf-8") as f:
        assert next(csv.reader(f))[:3] == ["name", "day", "month"]
