"""Regression tests for bugs and security vulnerabilities found during code review."""
from __future__ import annotations

import json
from datetime import date

import pytest

from addressbook import audit, backup, birthdays, ha, history, labels, posting, repo
from addressbook.db import transaction
from addressbook.textutil import canonical_country


# ------------------------------------------------------------------ security
def test_notify_target_blocks_path_traversal(client, conn, monkeypatch):
    called = []

    class FakeResp:
        def raise_for_status(self):
            return None

    def fake_post(url, **k):
        called.append(url)
        return FakeResp()

    monkeypatch.setenv("SUPERVISOR_TOKEN", "secret")
    monkeypatch.setattr(ha.httpx, "post", fake_post)

    # Direct call_service / notify checks
    assert not ha.call_service("notify", "../homeassistant/restart", {})
    assert not ha.call_service("../core", "restart", {})
    ha.notify(["../shell_command/pwn", "mobile_app_ok?x=1", "mobile_app_good"], "T", "M")
    assert called == [f"{ha.SUPERVISOR_URL}/services/notify/mobile_app_good"]

    # Settings form strips invalid targets
    client.post("/settings", data={"section": "notify",
                                   "notify_targets": "../homeassistant/restart, notify.mobile_app_phone"})
    from addressbook.db import get_setting
    assert get_setting(conn, "notify_targets") == ["mobile_app_phone"]


def test_ingress_path_xss_and_open_redirect_blocked(client, conn):
    client.post("/households/new", data={"label_name": "Mr A Safe", "surname": "Safe"})
    hid = conn.execute("SELECT id FROM households WHERE surname='Safe'").fetchone()[0]

    # Malicious X-Ingress-Path with script injection must not appear unescaped in household_form
    payload = '"><script>alert(1)</script>'
    r = client.get(f"/households/{hid}/edit", headers={"X-Ingress-Path": payload})
    assert r.status_code == 200
    assert "<script>alert(1)</script>" not in r.text

    # Protocol-relative or absolute X-Ingress-Path must be rejected
    r = client.post("/households/new", data={"label_name": "Mr B"}, follow_redirects=False,
                    headers={"X-Ingress-Path": "//evil.example"})
    assert r.headers["location"].startswith("/households/")


def test_open_redirects_blocked(client, conn):
    from urllib.parse import quote
    client.post("/households/new", data={"label_name": "Mr R Redirect", "surname": "Redirect"})
    hid = conn.execute("SELECT id FROM households WHERE surname='Redirect'").fetchone()[0]
    client.post(f"/households/{hid}/members/new", data={"kind": "person", "first_name": "Pat"})
    mid = conn.execute("SELECT id FROM members WHERE household_id=?", (hid,)).fetchone()[0]

    for i, bad in enumerate(("https://evil.example", "//evil.example/path", r"/\evil.example", "javascript:alert(1)")):
        r = client.post(f"/christmas/list/{hid}", data={"on": "1", "back": bad}, follow_redirects=False)
        assert r.headers["location"].startswith(f"/households/{hid}")

        r = client.post(f"/birthdays/{mid}/2026/sent?next={quote(bad, safe='')}", follow_redirects=False)
        assert r.headers["location"] == "/birthdays"

        client.post(f"/households/{hid}/edit", data={"label_name": f"Mr R {i}", "surname": "Redirect"})
        batch = conn.execute("SELECT id FROM batches ORDER BY id DESC LIMIT 1").fetchone()[0]
        r = client.post(f"/undo/batch/{batch}", data={"back": bad}, follow_redirects=False)
        assert r.status_code == 303
        assert r.headers["location"].startswith("/history")


def test_sql_injection_blocked_in_audit_history_and_restore(client, conn):
    with pytest.raises(ValueError):
        audit._row(conn, "households; DROP TABLE households; --", 1)
    with pytest.raises(ValueError):
        with transaction(conn):
            b = audit.start_batch(conn, audit.SYSTEM, "bad")
            audit.insert(conn, b, "households", {"display_name": "x", "1=1; --": "y"})

    # History describer refuses non-audited tables
    d = history.Describer(conn)
    assert d._get("sqlite_master", 1) is None

    # Restore rejects crafted backup containing non-audited revision entity
    crafted = json.dumps({
        "app": "address_book",
        "schema": 4,
        "tables": {
            "revisions": [{"id": 1, "batch_id": 1, "ts": "2026-01-01T00:00:00+00:00",
                           "action": "update", "entity": "households WHERE 1=0 UNION SELECT 1",
                           "entity_id": 1, "before": "{}", "after": "{}"}],
        },
    })
    with pytest.raises(ValueError):
        backup.restore_json(conn, crafted)

    # Restore rejects non-dict JSON cleanly
    with pytest.raises(ValueError):
        backup.restore_json(conn, "[]")


def test_csv_and_xlsx_formula_injection_neutralized(client, conn):
    import io
    import openpyxl

    import zipfile

    client.post("/households/new", data={"label_name": "=CMD|' /C calc'!A0", "surname": "Evil",
                                         "notes": "+SUM(A1:A2)", "phone": "+44 7700 900123"})
    csv_text = client.get("/export/addresses.csv").text
    assert "'=CMD|' /C calc'!A0" in csv_text
    assert "'+SUM(A1:A2)" in csv_text

    # Excel: formula-like text is stored as a plain string cell (never a formula), with no stray apostrophe
    data = client.get("/export/addresses.xlsx").content
    sheet_xml = zipfile.ZipFile(io.BytesIO(data)).read("xl/worksheets/sheet1.xml").decode()
    assert "<f>" not in sheet_xml
    wb = openpyxl.load_workbook(io.BytesIO(data))
    cells = {cell.value: cell.data_type for row in wb.active.iter_rows() for cell in row if cell.value}
    assert cells["=CMD|' /C calc'!A0"] == "s"
    assert cells["+44 7700 900123"] == "s"
    wb.close()


def test_upload_size_limits_and_label_count_cap(client, monkeypatch):
    from addressbook import routes_import, web
    monkeypatch.setattr(web, "MAX_UPLOAD", 64)
    monkeypatch.setattr(routes_import, "MAX_UPLOAD", 64)

    big = b"a" * 100
    r = client.post("/import/birthdays", files={"file": ("b.csv", big)})
    assert "too big" in r.text
    r = client.post("/restore", data={"confirm": "RESTORE"}, files={"file": ("b.json", big)})
    assert "too big" in r.text

    # Huge count does not hang or crash
    r = client.post("/labels/create", data={"count": "999999999", "start": "abc"})
    assert r.status_code == 200
    assert "Nothing to print" in r.text


def test_openapi_disabled(client):
    assert client.get("/openapi.json").status_code == 404


# ---------------------------------------------------------------------- bugs
def test_bin_empty_with_household_members_does_not_crash(client, conn):
    """Emptying the Bin when a deleted household still has members used to crash with FK IntegrityError."""
    client.post("/households/new", data={"label_name": "Mr & Mrs B Bin", "surname": "Bin",
                                         "line1": "1 Bin Lane", "postcode": "AB1 2DE"})
    hid = conn.execute("SELECT id FROM households WHERE surname='Bin'").fetchone()[0]
    client.post(f"/households/{hid}/members/new", data={"kind": "person", "first_name": "Bob", "surname": "Bin",
                                                        "bday_day": "10", "bday_month": "5"})
    mid = conn.execute("SELECT id FROM members WHERE household_id=?", (hid,)).fetchone()[0]
    client.post(f"/birthdays/{mid}/2026/sent", data={"_": "1"})
    client.post(f"/households/{hid}/delete")

    r = client.post("/bin/empty")
    assert r.status_code == 200
    assert "1 households removed for good" in r.text
    assert conn.execute("SELECT COUNT(*) FROM households WHERE id=?", (hid,)).fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM members WHERE id=?", (mid,)).fetchone()[0] == 0


def test_merge_members_preserves_partnerships_history_and_cards(client, conn):
    client.post("/households/new", data={"label_name": "Parents", "surname": "Oak"})
    h1 = conn.execute("SELECT id FROM households WHERE surname='Oak'").fetchone()[0]
    client.post("/households/new", data={"label_name": "Own", "surname": "Elm"})
    h2 = conn.execute("SELECT id FROM households WHERE surname='Elm'").fetchone()[0]

    client.post(f"/households/{h1}/members/new", data={"kind": "person", "first_name": "Alex", "surname": "Oak"})
    client.post(f"/households/{h2}/members/new", data={"kind": "person", "first_name": "Alex", "surname": "Elm"})
    client.post(f"/households/{h2}/members/new", data={"kind": "person", "first_name": "Sam", "surname": "Elm"})
    m_drop = conn.execute("SELECT id FROM members WHERE household_id=? AND first_name='Alex'", (h1,)).fetchone()[0]
    m_keep = conn.execute("SELECT id FROM members WHERE household_id=? AND first_name='Alex'", (h2,)).fetchone()[0]
    m_sam = conn.execute("SELECT id FROM members WHERE household_id=? AND first_name='Sam'", (h2,)).fetchone()[0]

    with transaction(conn):
        b = audit.start_batch(conn, audit.SYSTEM, "setup")
        pid = audit.insert(conn, b, "partnerships", {"member_a": m_drop, "member_b": m_sam, "kind": "married"})
        nhid = audit.insert(conn, b, "name_history", {"member_id": m_drop, "first_name": "Alex", "surname": "Birch"})
        bcid = audit.insert(conn, b, "birthday_cards", {"member_id": m_drop, "year": 2026})

    with transaction(conn):
        b2 = audit.start_batch(conn, audit.SYSTEM, "merge")
        repo.merge_members(conn, b2, m_keep, m_drop)

    assert conn.execute("SELECT member_a FROM partnerships WHERE id=?", (pid,)).fetchone()[0] == m_keep
    assert conn.execute("SELECT member_id FROM name_history WHERE id=?", (nhid,)).fetchone()[0] == m_keep
    assert conn.execute("SELECT member_id FROM birthday_cards WHERE id=?", (bcid,)).fetchone()[0] == m_keep
    assert conn.execute("SELECT deleted_at FROM members WHERE id=?", (m_drop,)).fetchone()[0] is not None

    # Self-merge must be a no-op, not delete the member
    with transaction(conn):
        b3 = audit.start_batch(conn, audit.SYSTEM, "self-merge")
        repo.merge_members(conn, b3, m_keep, m_keep)
    assert conn.execute("SELECT deleted_at FROM members WHERE id=?", (m_keep,)).fetchone()[0] is None


def test_undo_multi_revision_same_field_in_single_batch(client, conn):
    """A single batch updating the same field twice must undo cleanly without a false UndoConflict."""
    client.post("/households/new", data={"label_name": "Mr M Multi", "surname": "Multi"})
    hid = conn.execute("SELECT id FROM households WHERE surname='Multi'").fetchone()[0]

    with transaction(conn):
        batch = audit.start_batch(conn, audit.SYSTEM, "two notes")
        audit.update(conn, batch, "households", hid, {"notes": "first"})
        audit.update(conn, batch, "households", hid, {"notes": "first\nsecond"})

    r = client.post(f"/undo/batch/{batch}")
    assert r.status_code == 200
    assert "changed again" not in r.text
    assert conn.execute("SELECT notes FROM households WHERE id=?", (hid,)).fetchone()[0] == ""


def test_label_fit_truncation_and_ellipsis():
    # Line that fits must NOT be truncated; line that overflows must get an ellipsis
    short = "10 High Street"
    huge = "Very Long House Name Number 1234567890 " * 4
    size, out = labels.fit([short, huge], 60, 20)
    assert out[0] == short
    assert out[1].endswith("…")
    assert len(out[1]) < len(huge)


def test_invalid_dates_and_params_do_not_crash(client, conn):
    client.post("/households/new", data={"label_name": "Mr D Date", "surname": "Date"})
    hid = conn.execute("SELECT id FROM households WHERE surname='Date'").fetchone()[0]

    # Invalid calendar dates (31 Feb, month 13) should be dropped instead of crashing / and /birthdays
    client.post(f"/households/{hid}/members/new", data={"kind": "person", "first_name": "Dan",
                                                        "bday_day": "31", "bday_month": "2",
                                                        "status": "bogus", "greeting": "bogus"})
    client.post(f"/households/{hid}/members/new", data={"kind": "person", "first_name": "Dee",
                                                        "bday_day": "5", "bday_month": "13"})
    assert client.get("/").status_code == 200
    assert client.get("/birthdays").status_code == 200
    assert client.get("/birthdays?view=months").status_code == 200
    assert client.get(f"/households/{hid}").status_code == 200

    # Partial birthday CSV (day without month) must not crash preview
    csv = "name,day,month,year,lead_days,greeting,note\nDan Date,15,,,,post,\n"
    r = client.post("/import/birthdays", files={"file": ("b.csv", csv.encode())})
    assert r.status_code == 200

    # Invalid posting date must not poison Home/Christmas
    client.post("/settings/posting-dates", data={"year": "2026", "new_destination": "Mars", "new_date": "not-a-date"})
    assert conn.execute("SELECT 1 FROM posting_dates WHERE key='Mars'").fetchone() is None

    # Non-numeric query params & missing undo IDs
    assert client.get("/history?page=abc").status_code == 200
    assert client.get("/birthdays?days=abc").status_code == 200
    assert client.post("/undo/batch/999999").status_code == 404
    assert client.post("/undo/revision/999999").status_code == 404

    # Non-finite float offsets ignored
    client.post("/settings", data={"section": "labels", "label_offset_x": "nan", "label_offset_y": "inf"})
    from addressbook.db import get_settings
    s = get_settings(conn)
    assert s["label_offset_x"] == 0.0 and s["label_offset_y"] == 0.0


def test_canonical_country_world_uppercase_and_royal_mail_clean_labels():
    assert canonical_country("AUSTRALIA") == "Australia"
    assert canonical_country("SOUTH AFRICA") == "South Africa"

    html = """<html><body><h1>Christmas 2026</h1>
    <table>
      <tr><td>Friday 18 December</td><td>2nd Class®†</td></tr>
      <tr><td>Monday 21 December</td><td>1st Class™</td></tr>
    </table></body></html>"""
    rows = {(k, key): label for k, key, label, _ in posting.parse_royal_mail(html, 2026)}
    assert rows[("inland", "2nd")] == "2nd Class"
    assert rows[("inland", "1st")] == "1st Class"


def test_next_occurrence_rejects_impossible_dates():
    assert birthdays.next_occurrence(29, 2, date(2026, 2, 1)) == date(2026, 2, 28)
    with pytest.raises(ValueError):
        birthdays.next_occurrence(31, 4, date(2026, 1, 1))
    with pytest.raises(ValueError):
        birthdays.next_occurrence(1, 13, date(2026, 1, 1))


def test_households_query_encoding_and_no_nested_anchors(client, conn):
    client.post("/households/new", data={"label_name": "Smith & Jones", "surname": "Smith"})
    r = client.get("/households?q=Smith+%26+Jones")
    assert "q=Smith%20%26%20Jones" in r.text
    # Ensure attention list does not nest <a> inside <a>
    client.post("/households/new", data={"label_name": "Smith & Jones", "surname": "Other"})
    att = client.get("/households?attention=1").text
    assert '<ul class="issues">' in att
    # outer </a> closes before <ul class="issues">
    idx_ul = att.index('<ul class="issues">')
    assert "</a>" in att[idx_ul - 60:idx_ul]
