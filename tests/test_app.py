import io
import re
from datetime import date, timedelta

from conftest import import_sample


def household_id(conn, surname):
    return conn.execute("SELECT id FROM households WHERE surname=? AND deleted_at IS NULL",
                        (surname,)).fetchone()[0]


def test_pages_render_empty(client):
    for path in ["/", "/households", "/christmas", "/birthdays", "/more", "/labels", "/import",
                 "/history", "/bin", "/settings", "/households/new"]:
        r = client.get(path)
        assert r.status_code == 200, path


def test_ingress_only(monkeypatch, client):
    monkeypatch.delenv("ADDRESSBOOK_ALLOW_ALL")
    assert client.get("/").status_code == 403


def test_ingress_base_path(client):
    r = client.get("/households", headers={"X-Ingress-Path": "/api/hassio_ingress/TOKEN"})
    assert 'href="/api/hassio_ingress/TOKEN/christmas"' in r.text
    r = client.post("/households/new", data={"label_name": "Mr X"}, follow_redirects=False,
                    headers={"X-Ingress-Path": "/api/hassio_ingress/TOKEN"})
    assert r.headers["location"].startswith("/api/hassio_ingress/TOKEN/households/")


def test_excel_import(client, conn):
    r = import_sample(client)
    assert "Imported 5 households" in r.text
    bloggs = household_id(conn, "Bloggs")
    members = {m["first_name"]: dict(m) for m in conn.execute("SELECT * FROM members WHERE household_id=?", (bloggs,))}
    assert members["Bert"]["status"] == "deceased"
    assert members["Rex2"]["kind"] == "pet" and members["Rex2"]["species"] == "dog"
    addr = conn.execute("SELECT * FROM addresses WHERE household_id=?", (bloggs,)).fetchone()
    assert addr["postcode"] == "AB1 2DE" and addr["town"] == "Testville"
    # double space in postcode and county detection
    doe = conn.execute("SELECT a.* FROM addresses a JOIN households h ON h.id=a.household_id WHERE h.surname='Doe'").fetchone()
    assert doe["postcode"] == "BN1 1AA" and doe["county"] == "East Sussex" and doe["town"] == "Brighton"
    # US address
    yank = conn.execute("SELECT a.* FROM addresses a JOIN households h ON h.id=a.household_id WHERE h.surname='Yank'").fetchone()
    assert yank["country"] == "United States"
    # Christmas history: 2021 tracked both, 2016 only sent ("Recvd 2016" is empty)
    seasons = {r["year"]: dict(r) for r in conn.execute("SELECT * FROM mailings")}
    assert seasons[2021]["track_received"] == 1 and seasons[2016]["track_received"] == 0
    jones = household_id(conn, "Jones")
    rec = conn.execute("SELECT * FROM mailing_recipients WHERE household_id=? AND mailing_id=?",
                       (jones, seasons[2021]["id"])).fetchone()
    assert rec["sending"] == 0 and rec["received"] == 1
    # data-quality warnings are worked out live
    from addressbook import quality
    attention = {h["surname"]: [f["key"] for f in h["attention"]] for h in quality.needing_attention(conn)}
    assert "no_address" in attention["Jones"]
    assert "bad_postcode" in attention["Smith"]
    assert "Bloggs" not in attention
    # "Paul + wife" can't be re-checked later, so it's kept as a one-off note from the import
    assert any(k.startswith("import:") for k in attention["Yank"])


def test_import_undo_in_one_step(client, conn):
    import_sample(client)
    batch = conn.execute("SELECT id FROM batches WHERE label LIKE 'Imported%'").fetchone()[0]
    r = client.post(f"/undo/batch/{batch}")
    assert r.status_code == 200
    assert conn.execute("SELECT COUNT(*) FROM households WHERE deleted_at IS NULL").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM mailings WHERE deleted_at IS NULL").fetchone()[0] == 0


def test_birthday_import_matching(client, conn):
    import_sample(client)
    csv = ("name,day,month,year,lead_days,greeting,note\n"
           "Joe Bloggs,12,5,1970,7,post,\n"
           "Samantha Doe,3,2,,10,hand,\n"
           "Nobody Here,1,1,,,post,\n")
    r = client.post("/import/birthdays", files={"file": ("b.csv", csv.encode())})
    sid = re.search(r"/import/birthdays/(\d+)/commit", r.text).group(1)
    choices = dict(re.findall(r'name="(choice_\d+)"[^>]*>.*?<option value="([^"]+)" selected', r.text, re.S))
    assert choices["choice_4"] == "skip"
    r = client.post(f"/import/birthdays/{sid}/commit", data=choices)
    assert "2 matched" in r.text
    joe = conn.execute("SELECT * FROM members WHERE first_name='Joe'").fetchone()
    assert (joe["bday_day"], joe["bday_month"], joe["bday_year"]) == (12, 5, 1970)
    sam = conn.execute("SELECT * FROM members WHERE first_name='Sam'").fetchone()
    assert sam["greeting"] == "hand" and sam["lead_days"] == 10


def test_birthday_import_new_household(client, conn):
    import_sample(client)
    csv = "name,day,month,year,lead_days,greeting,note\nRory Finch,4,7,1999,,post,\nIvo Lark,5,8,,,post,\n"
    r = client.post("/import/birthdays", files={"file": ("b.csv", csv.encode())})
    assert "New household for Rory Finch" in r.text
    sid = re.search(r"/import/birthdays/(\d+)/commit", r.text).group(1)
    r = client.post(f"/import/birthdays/{sid}/commit", data={"choice_2": "newhh", "choice_3": "skip"})
    assert "1 new household made for them" in r.text
    h = conn.execute("SELECT * FROM households WHERE label_name='Rory Finch'").fetchone()
    assert h["surname"] == "Finch" and not h["xmas_on_list"]
    m = conn.execute("SELECT * FROM members WHERE household_id=?", (h["id"],)).fetchone()
    assert (m["first_name"], m["bday_day"], m["bday_month"], m["bday_year"]) == ("Rory", 4, 7, 1999)
    assert "No address" in client.get(f"/households/{h['id']}").text or "no address" in client.get(f"/households/{h['id']}").text.lower()
    assert "Rory Finch" in client.get("/households?attention=1").text
    batch = conn.execute("SELECT id FROM batches WHERE label LIKE 'Imported 2 birthdays'").fetchone()[0]
    client.post(f"/undo/batch/{batch}")
    assert conn.execute("SELECT deleted_at FROM households WHERE id=?", (h["id"],)).fetchone()[0] is not None


def test_household_crud_history_and_move(client, conn):
    r = client.post("/households/new", data={"label_name": "Mr & Mrs T Test", "surname": "Test",
                                             "line1": "5 Old Lane", "town": "Oldtown", "postcode": "ab12de",
                                             "xmas_on_list": "1", "xmas_method": "post"})
    hid = household_id(conn, "Test")
    assert conn.execute("SELECT postcode FROM addresses WHERE household_id=?", (hid,)).fetchone()[0] == "AB1 2DE"
    client.post(f"/households/{hid}/members/new", data={"kind": "person", "first_name": "Theo", "title": "Mr"})
    client.post(f"/households/{hid}/members/new", data={"kind": "person", "first_name": "Tina", "title": "Mrs"})
    tina = conn.execute("SELECT id FROM members WHERE first_name='Tina'").fetchone()[0]
    r = client.post(f"/members/{tina}/edit", data={"kind": "person", "first_name": "Tina", "title": "Mrs",
                                                    "surname": "Test", "status": "deceased"})
    assert "Update the envelope name?" in r.text and "Mr T Test" in r.text
    # move house keeps the old address
    client.post(f"/households/{hid}/move", data={"line1": "9 New Road", "town": "Newtown", "postcode": "CD3 4EF"})
    rows = conn.execute("SELECT line1, valid_to FROM addresses WHERE household_id=? ORDER BY id", (hid,)).fetchall()
    assert rows[0]["line1"] == "5 Old Lane" and rows[0]["valid_to"] is not None
    assert rows[1]["line1"] == "9 New Road" and rows[1]["valid_to"] is None
    page = client.get(f"/households/{hid}").text
    assert "Previous addresses (1)" in page and "Sam" in page  # change history shows the HA user
    # undo the move
    batch = conn.execute("SELECT id FROM batches WHERE label LIKE '%moved house'").fetchone()[0]
    client.post(f"/undo/batch/{batch}")
    cur = conn.execute("SELECT line1 FROM addresses WHERE household_id=? AND valid_to IS NULL AND deleted_at IS NULL",
                       (hid,)).fetchone()
    assert cur["line1"] == "5 Old Lane"
    # delete and restore from the bin
    client.post(f"/households/{hid}/delete")
    assert "Mr &amp; Mrs T Test" in client.get("/bin").text
    client.post(f"/bin/restore/households/{hid}")
    assert conn.execute("SELECT deleted_at FROM households WHERE id=?", (hid,)).fetchone()[0] is None


def test_undo_conflict(client, conn):
    client.post("/households/new", data={"label_name": "A", "surname": "Conflict"})
    hid = household_id(conn, "Conflict")
    client.post(f"/households/{hid}/edit", data={"label_name": "B", "surname": "Conflict"})
    first_edit = conn.execute("SELECT id FROM batches ORDER BY id DESC LIMIT 1").fetchone()[0]
    client.post(f"/households/{hid}/edit", data={"label_name": "C", "surname": "Conflict"})
    r = client.post(f"/undo/batch/{first_edit}")
    assert "changed again" in r.text
    client.post(f"/undo/batch/{first_edit}", data={"force": "1"})
    assert conn.execute("SELECT label_name FROM households WHERE id=?", (hid,)).fetchone()[0] == "A"


def test_christmas_season_labels_and_pdf(client, conn):
    import_sample(client)
    year = date.today().year
    client.post(f"/christmas/{year}/start")
    page = client.get(f"/christmas/{year}?show=all").text
    assert "UK post" in page and "By hand" in page
    rid = conn.execute("SELECT r.id FROM mailing_recipients r JOIN mailings m ON m.id=r.mailing_id"
                       " JOIN households h ON h.id=r.household_id WHERE m.year=? AND h.surname='Bloggs'",
                       (year,)).fetchone()[0]
    r = client.post(f"/christmas/r/{rid}/toggle/sent", headers={"Accept": "application/json"})
    assert r.json() == {"field": "sent", "value": 1, "written": 1}
    r = client.post(f"/christmas/{year}/labels", follow_redirects=False)
    loc = r.headers["location"]
    assert "/labels/prepare" in loc and "r%3A" in loc
    page = client.get(loc).text
    count = int(re.search(r'name="count" value="(\d+)"', page).group(1))
    data = {"count": str(count), "start": "3", "layout": "avery_j8163", "title": "Xmas"}
    for i in range(count):
        data[f"item_{i}"] = re.search(rf'name="item_{i}" value="([^"]+)"', page).group(1)
        data[f"include_{i}"] = "1"
    r = client.post("/labels/create", data=data)
    job = re.search(r"/labels/job/(\d+)\.pdf", r.text).group(1)
    pdf = client.get(f"/labels/job/{job}.pdf")
    assert pdf.headers["content-type"] == "application/pdf" and pdf.content.startswith(b"%PDF")
    printed = conn.execute("SELECT COUNT(*) FROM mailing_recipients WHERE label_printed=1").fetchone()[0]
    assert printed == count
    # next sheet continues where this one stopped
    from addressbook.db import get_setting
    assert get_setting(conn, "next_label_position") == 3 + count
    assert client.get("/labels/test.pdf").content.startswith(b"%PDF")


def test_exports_and_restore(client, conn):
    import_sample(client)
    assert "Bloggs" in client.get("/export/addresses.csv").text
    assert client.get("/export/addresses.xlsx").content[:2] == b"PK"
    backup = client.get("/export/backup.json").content
    client.post(f"/households/{household_id(conn, 'Bloggs')}/delete")
    r = client.post("/restore", data={"confirm": "RESTORE"}, files={"file": ("b.json", backup)})
    assert "Restored" in r.text
    assert conn.execute("SELECT deleted_at FROM households WHERE surname='Bloggs'").fetchone()[0] is None


def test_settings_and_posting_override(client, conn):
    client.post("/settings", data={"section": "labels", "label_offset_x": "1.5", "label_offset_y": "-0.5",
                                   "label_layout": "avery_j8163"})
    from addressbook.db import get_settings
    s = get_settings(conn)
    assert s["label_offset_x"] == 1.5 and s["label_offset_y"] == -0.5
    client.post("/settings/posting-dates", data={"year": "2026", "new_destination": "Australia",
                                                 "new_date": "2026-12-02"})
    row = conn.execute("SELECT * FROM posting_dates WHERE key='Australia'").fetchone()
    assert row["source"] == "manual" and row["date"] == "2026-12-02"


def test_quality_warnings_its_fine_until_details_change(client, conn):
    from addressbook import quality
    client.post("/households/new", data={"label_name": "Mr Q Test", "surname": "Test", "line1": "1 Road",
                                         "town": "Town"})
    hid = household_id(conn, "Test")
    page = client.get(f"/households/{hid}").text
    assert "Needs attention" in page and "No postcode" in page
    client.post(f"/households/{hid}/quality/fine", data={"key": "no_postcode"})
    assert "No postcode" not in client.get(f"/households/{hid}").text.split("Warnings marked as fine")[0]
    assert all(h["id"] != hid for h in quality.needing_attention(conn))
    # editing something unrelated doesn't bring it back
    client.post(f"/households/{hid}/edit", data={"label_name": "Mr Q Test", "surname": "Test", "line1": "1 Road",
                                                 "town": "Town", "phone": "0123"})
    assert all(h["id"] != hid for h in quality.needing_attention(conn))
    # changing the address does
    client.post(f"/households/{hid}/edit", data={"label_name": "Mr Q Test", "surname": "Test", "line1": "2 Road",
                                                 "town": "Town"})
    assert any(h["id"] == hid for h in quality.needing_attention(conn))
    # fixing it clears it for good
    client.post(f"/households/{hid}/edit", data={"label_name": "Mr Q Test", "surname": "Test", "line1": "2 Road",
                                                 "town": "Town", "postcode": "AB1 2DE"})
    assert all(h["id"] != hid for h in quality.needing_attention(conn))
    # the "fine" is in History and can be undone
    assert "marked as fine" in client.get("/history").text


def test_quality_bracketed_and_envelope_rules(client, conn):
    from addressbook import quality
    client.post("/households/new", data={"label_name": "Hal & Iris Smith", "surname": "Smith", "line1": "1 Road",
                                         "town": "Town", "postcode": "AB1 2DE"})
    hid = household_id(conn, "Smith")
    client.post(f"/households/{hid}/members/new", data={"kind": "person", "first_name": "Iris"})
    client.post(f"/households/{hid}/members/new", data={"kind": "person", "first_name": "Hal", "status": "deceased"})
    client.post(f"/households/{hid}/members/new", data={"kind": "person", "first_name": "Nell",
                                                         "notes": "Shown in brackets in the spreadsheet"})
    keys = {f["key"].split(":")[0] for h in quality.needing_attention(conn) for f in h["attention"]}
    assert {"label_mentions", "bracketed"} <= keys
    # one tap clears everything on the list page
    client.post(f"/households/{hid}/quality/fine?next=list")
    assert not quality.needing_attention(conn)


def test_migration_from_check_import_tag(tmp_path):
    import sqlite3
    from addressbook.db import connect, init_db
    path = str(tmp_path / "old.db")
    raw = sqlite3.connect(path)
    raw.executescript("""
        CREATE TABLE households (id INTEGER PRIMARY KEY, display_name TEXT NOT NULL, label_name TEXT NOT NULL DEFAULT '',
          surname TEXT NOT NULL DEFAULT '', phone TEXT NOT NULL DEFAULT '', email TEXT NOT NULL DEFAULT '',
          tags TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '', xmas_on_list INTEGER NOT NULL DEFAULT 0,
          xmas_method TEXT, archived INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, deleted_at TEXT);
        INSERT INTO households(display_name, tags, created_at) VALUES ('Old', 'Family, Check import', 'x');
        PRAGMA user_version=1;""")
    raw.close()
    conn = connect(path)
    init_db(conn)
    row = conn.execute("SELECT tags, import_notes FROM households").fetchone()
    assert row["tags"] == "Family" and row["import_notes"] == "[]"


def test_start_their_own_household(client, conn):
    from datetime import date
    year = date.today().year if date.today().month != 1 else date.today().year - 1
    client.post("/households/new", data={"label_name": "Mr & Mrs P Parent", "surname": "Parent", "line1": "1 Road",
                                         "town": "Town", "postcode": "AB1 2DE", "xmas_on_list": "1",
                                         "xmas_method": "hand"})
    old = household_id(conn, "Parent")
    for name in ("Pat", "Pam", "Kim", "Lee"):
        client.post(f"/households/{old}/members/new", data={"kind": "person", "first_name": name, "surname": "Parent",
                                                             "bday_day": "3", "bday_month": "4"})
    client.post(f"/christmas/{year}/start")
    kim = conn.execute("SELECT id FROM members WHERE first_name='Kim'").fetchone()[0]
    lee = conn.execute("SELECT id FROM members WHERE first_name='Lee'").fetchone()[0]
    page = client.get(f"/members/{kim}/split").text
    assert "Start their own household" in client.get(f"/members/{kim}/edit").text
    assert 'value="Kim Parent"' in page
    r = client.post(f"/members/{kim}/split", data={"label_name": "Kim Newname & Lee Parent", "surname": "Newname",
                                                    "also": str(lee), "line1": "9 New St", "town": "Elsewhere",
                                                    "postcode": "CD3 4EF", "xmas_on_list": "1", "xmas_method": "post",
                                                    "keep_note": "1"})
    assert "New household for Kim" in r.text and "Added to Christmas" in r.text
    new = conn.execute("SELECT * FROM households WHERE label_name='Kim Newname & Lee Parent'").fetchone()
    moved = {m["first_name"]: dict(m) for m in conn.execute("SELECT * FROM members WHERE household_id=?", (new["id"],))}
    assert set(moved) == {"Kim", "Lee"} and moved["Kim"]["surname"] == "Newname" and moved["Kim"]["bday_day"] == 3
    assert "moved out of Mr & Mrs P Parent's household" in new["notes"]
    assert "Kim & Lee moved to their own household" in conn.execute("SELECT notes FROM households WHERE id=?", (old,)).fetchone()[0]
    left = {m["first_name"] for m in conn.execute("SELECT * FROM members WHERE household_id=? AND deleted_at IS NULL", (old,))}
    assert left == {"Pat", "Pam"}
    # added to this year's Christmas with their own (posted) card
    rec = conn.execute("SELECT r.* FROM mailing_recipients r JOIN mailings m ON m.id=r.mailing_id WHERE m.year=?"
                       " AND r.household_id=?", (year, new["id"])).fetchone()
    assert rec["sending"] == 1 and rec["method"] == "post"
    # one undo puts everything back
    batch = conn.execute("SELECT id FROM batches WHERE label LIKE 'Kim moved out%'").fetchone()[0]
    client.post(f"/undo/batch/{batch}")
    assert conn.execute("SELECT household_id FROM members WHERE id=?", (kim,)).fetchone()[0] == old
    assert conn.execute("SELECT deleted_at FROM households WHERE id=?", (new["id"],)).fetchone()[0] is not None


def _household(client, conn, label, surname, members=(), **extra):
    data = {"label_name": label, "surname": surname, "line1": extra.pop("line1", "1 Road"),
            "town": extra.pop("town", "Town"), "postcode": extra.pop("postcode", "AB1 2DE"), **extra}
    client.post("/households/new", data=data)
    hid = conn.execute("SELECT id FROM households WHERE label_name=? ORDER BY id DESC", (label,)).fetchone()[0]
    for m in members:
        client.post(f"/households/{hid}/members/new", data={"kind": "person", "surname": surname, **m})
    return hid


def test_person_listed_in_two_households(client, conn):
    parents = _household(client, conn, "Mr & Mrs P Jones", "Jones", [
        {"first_name": "Pat"}, {"first_name": "Pip"}, {"first_name": "Rory", "bday_day": "5", "bday_month": "6"},
        {"first_name": "Dot", "bday_day": "1", "bday_month": "1", "bday_year": "2018"}])
    own = _household(client, conn, "Mr R Jones", "Jones", town="Leeds", postcode="LS6 3AA")
    rory = conn.execute("SELECT id FROM members WHERE first_name='Rory'").fetchone()[0]
    page = client.get(f"/households/{parents}").text
    assert "Rory may also be listed at Mr R Jones (Leeds). Same person?" in page
    assert "Dot may" not in page  # a child born 2018 won't have a home of their own
    assert "may also be listed" not in client.get(f"/households/{own}").text  # shown once, not on both
    assert "Sort out" in client.get("/households?attention=1").text
    form = client.get(f"/households/{parents}/elsewhere/{own}").text
    assert "could be Rory (same initial and surname)" in form
    r = client.post(f"/households/{parents}/elsewhere/{own}", data={f"act_{rory}": "move"})
    assert "Rory now only listed at Mr R Jones" in r.text
    m = conn.execute("SELECT household_id, bday_day FROM members WHERE id=?", (rory,)).fetchone()
    assert m["household_id"] == own and m["bday_day"] == 5
    assert "may also be listed" not in client.get(f"/households/{parents}").text
    batch = conn.execute("SELECT id FROM batches WHERE label LIKE 'Sorted out%'").fetchone()[0]
    client.post(f"/undo/batch/{batch}")
    assert conn.execute("SELECT household_id FROM members WHERE id=?", (rory,)).fetchone()[0] == parents


def test_same_person_twice_is_combined(client, conn):
    parents = _household(client, conn, "Mr & Mrs C Finch", "Finch", [
        {"first_name": "Cyril"}, {"first_name": "Cora", "notes": "Eldest"}])
    own = _household(client, conn, "Miss C Finch", "Finch", [
        {"first_name": "Cora", "bday_day": "9", "bday_month": "9", "bday_year": "1990"}], postcode="CD3 4EF")
    at_home = conn.execute("SELECT id FROM members WHERE first_name='Cora' AND household_id=?", (parents,)).fetchone()[0]
    at_own = conn.execute("SELECT id FROM members WHERE first_name='Cora' AND household_id=?", (own,)).fetchone()[0]
    # Cora's own home names her clearly; her parents' "C" is shared with Cyril. So the
    # warning sits with her parents, and Cyril isn't mistaken for "Miss C Finch".
    parents_page = client.get(f"/households/{parents}").text
    assert "Cora may also be listed at Miss C Finch" in parents_page and "Cyril may" not in parents_page
    assert "may also be listed" not in client.get(f"/households/{own}").text
    client.post(f"/households/{parents}/elsewhere/{own}", data={f"act_{at_home}": "keep_there"})
    kept = conn.execute("SELECT * FROM members WHERE id=?", (at_own,)).fetchone()
    assert kept["bday_year"] == 1990 and "Eldest" in kept["notes"]
    assert conn.execute("SELECT deleted_at FROM members WHERE id=?", (at_home,)).fetchone()[0] is not None


def test_different_people_and_birthday_choice(client, conn):
    a = _household(client, conn, "Mr & Mrs O Marsh", "Marsh", [
        {"first_name": "Olly"}, {"first_name": "Jo", "bday_day": "2", "bday_month": "2"}])
    b = _household(client, conn, "Jo Marsh", "Marsh", [{"first_name": "Jo", "bday_day": "3", "bday_month": "3"}],
                   postcode="CD3 4EF")
    jo_a = conn.execute("SELECT id FROM members WHERE first_name='Jo' AND household_id=?", (a,)).fetchone()[0]
    assert "The birthdays don't match" in client.get(f"/households/{a}/elsewhere/{b}").text
    client.post(f"/households/{a}/elsewhere/{b}", data={f"act_{jo_a}": "stay"})
    page = client.get(f"/households/{a}").text
    assert "<b>Needs attention</b>" not in page and "Warnings marked as fine" in page
    # Changing someone's name brings the question back
    client.post(f"/households/{a}/elsewhere/{b}", data={})  # nothing to do: no error
    jo_b = conn.execute("SELECT id FROM members WHERE first_name='Jo' AND household_id=?", (b,)).fetchone()[0]
    from addressbook import audit, repo
    from addressbook.db import transaction
    with transaction(conn):
        batch = audit.start_batch(conn, audit.User("x", "x", "x"), "test")
        repo.merge_members(conn, batch, jo_b, jo_a, "drop")
    assert conn.execute("SELECT bday_day FROM members WHERE id=?", (jo_b,)).fetchone()[0] == 2


def test_same_envelope_name_and_split_form_warning(client, conn):
    a = _household(client, conn, "Mrs R Heron", "Heron", [{"first_name": "Ruth"}])
    b = _household(client, conn, "Mrs R Heron", "Heron", postcode="CD3 4EF", town="Leeds")
    assert "Another household has the same envelope name: Mrs R Heron (Leeds)" in client.get(f"/households/{a}").text
    parents = _household(client, conn, "Mr & Mrs K Wren", "Wren", [{"first_name": "Kev"}, {"first_name": "Ivo"}])
    _household(client, conn, "Ivo Wren", "Wren", postcode="EF4 5GH")
    ivo = conn.execute("SELECT id FROM members WHERE first_name='Ivo' AND household_id=?", (parents,)).fetchone()[0]
    page = client.get(f"/members/{ivo}/split").text
    assert "Already in the address book?" in page and "That's them" in page
    assert client.get(f"/members/{conn.execute('SELECT id FROM members WHERE first_name=?', ('Kev',)).fetchone()[0]}/split").text.count("Already in the address book?") == 0


def test_paste_address_and_country_list(client, conn):
    r = client.post("/address/split", data={"text": "1600 Main St, Mountain View, CA 94043, USA"})
    assert r.json() == {"line1": "1600 Main St", "line2": "", "line3": "", "line4": "", "town": "Mountain View",
                        "county": "CA", "postcode": "94043", "country": "United States"}
    page = client.get("/households/new").text
    assert "Paste a whole address" in page and 'data-combo-options' in page and '"Luxembourg"' in page and 'list="countries"' not in page
    client.post("/households/new", data={"label_name": "Mr B Yankee", "surname": "Yankee", "line1": "1 Main St",
                                         "town": "Springfield", "county": "IL", "postcode": "62704", "country": "usa"})
    hid = household_id(conn, "Yankee")
    addr = conn.execute("SELECT * FROM addresses WHERE household_id=?", (hid,)).fetchone()
    assert addr["country"] == "United States"
    from addressbook import repo
    # the state is printed even when the county line is turned off for UK labels
    assert repo.address_lines(dict(addr), include_county=False) == ["1 Main St", "Springfield IL 62704", "UNITED STATES"]


def _member_id(conn, first, hid=None):
    sql, args = "SELECT id FROM members WHERE first_name=? AND deleted_at IS NULL", [first]
    if hid:
        sql += " AND household_id=?"
        args.append(hid)
    return conn.execute(sql, args).fetchone()[0]


def test_marriage_name_change_and_moving_in(client, conn):
    from datetime import date, timedelta
    soon = date.today() + timedelta(days=5)
    bride_home = _household(client, conn, "Mr & Mrs B Lark", "Lark", [{"first_name": "Bram"}, {"first_name": "Tess", "title": "Miss"}])
    groom_home = _household(client, conn, "Mr H Platt", "Platt", [{"first_name": "Hugo", "title": "Mr"}], postcode="CD3 4EF", town="Leeds")
    tess, hugo = _member_id(conn, "Tess"), _member_id(conn, "Hugo")
    page = client.get(f"/members/{tess}/partner").text
    assert "Hugo Platt · Mr H Platt" in page and "Keep Lark" in page
    r = client.post(f"/members/{tess}/partner", data={
        "partner": str(hugo), "kind": "married", "start_day": str(soon.day), "start_month": str(soon.month),
        "start_year": "2019", "anniversary": "1", "a_title": "Mrs", "a_surname": "take", "b_surname": "keep",
        "living": "with_b", "archive_empty": "1"})
    assert "Recorded: Tess and Hugo got married" in r.text
    t = conn.execute("SELECT * FROM members WHERE id=?", (tess,)).fetchone()
    assert (t["title"], t["surname"], t["household_id"]) == ("Mrs", "Platt", groom_home)
    old = conn.execute("SELECT * FROM name_history WHERE member_id=?", (tess,)).fetchone()
    assert (old["title"], old["surname"], old["reason"], old["until_year"]) == ("Miss", "Lark", "married", 2019)
    # Shown on the household and the person, found by her old surname
    hh = client.get(f"/households/{groom_home}").text
    assert "(née Lark)" in hh and "Married to Hugo" in hh and "Married to Tess" in hh
    assert "Previous names" in client.get(f"/members/{tess}/edit").text
    assert "Mr H Platt" in client.get("/households?q=lark").text
    assert "moved in with Hugo" in conn.execute("SELECT notes FROM households WHERE id=?", (bride_home,)).fetchone()[0]
    # Anniversary with the birthdays
    bd = client.get("/birthdays?days=30").text
    assert "Anniversaries" in bd and "Tess &amp; Hugo" in bd
    # Divorce: she goes back to her old name, and he moves out
    pid = conn.execute("SELECT id FROM partnerships").fetchone()[0]
    assert "Go back to Lark" in client.get(f"/partnerships/{pid}/end").text
    r = client.post(f"/partnerships/{pid}/end", data={"reason": "divorced", "end_year": "2025",
                                                       f"surname_{tess}": "back", f"title_{tess}": "Ms",
                                                       f"title_{hugo}": "Mr", "leaver": str(hugo)})
    assert "set up Hugo&#39;s own household" in r.text
    t = conn.execute("SELECT * FROM members WHERE id=?", (tess,)).fetchone()
    assert (t["title"], t["surname"]) == ("Ms", "Lark")
    assert "Tess &amp; Hugo" not in client.get("/birthdays?days=30").text
    assert "Divorced 2025" in client.get(f"/members/{tess}/edit").text


def test_new_partner_new_household_and_undo(client, conn):
    home = _household(client, conn, "Mr & Mrs G Wren", "Wren", [{"first_name": "Gus"}, {"first_name": "Ivo"}])
    ivo = _member_id(conn, "Ivo")
    r = client.post(f"/members/{ivo}/partner", data={
        "partner": "new", "new_first_name": "Olly", "new_surname": "Marsh", "kind": "civil",
        "a_surname": "double", "living": "new", "label_name": "Ivo & Olly Wren-Marsh", "line1": "4 Pond Lane",
        "town": "Testville", "postcode": "AB1 2DE", "xmas_on_list": "1", "xmas_method": "hand", "archive_empty": "1"})
    assert "became civil partners" in r.text
    new = conn.execute("SELECT * FROM households WHERE label_name='Ivo & Olly Wren-Marsh'").fetchone()
    people = {m["first_name"]: dict(m) for m in conn.execute("SELECT * FROM members WHERE household_id=? AND deleted_at IS NULL", (new["id"],))}
    assert set(people) == {"Ivo", "Olly"} and people["Ivo"]["surname"] == "Wren-Marsh"
    assert not conn.execute("SELECT archived FROM households WHERE id=?", (home,)).fetchone()[0]  # Gus still lives there
    batch = conn.execute("SELECT id FROM batches WHERE label LIKE 'Ivo and Olly%'").fetchone()[0]
    client.post(f"/undo/batch/{batch}")
    assert conn.execute("SELECT household_id, surname FROM members WHERE id=?", (ivo,)).fetchone()[:] == (home, "Wren")
    assert conn.execute("SELECT deleted_at FROM partnerships").fetchone()[0] is not None


def test_existing_couple_edit_and_remove(client, conn):
    home = _household(client, conn, "Mr & Mrs T Heron", "Heron", [{"first_name": "Toby"}, {"first_name": "Ruth"}])
    toby, ruth = _member_id(conn, "Toby"), _member_id(conn, "Ruth")
    client.post(f"/members/{toby}/partner", data={"partner": str(ruth), "kind": "married", "start_year": "1980",
                                                 "living": "stay"})
    pid = conn.execute("SELECT id FROM partnerships").fetchone()[0]
    assert conn.execute("SELECT COUNT(*) FROM name_history").fetchone()[0] == 0
    client.post(f"/partnerships/{pid}/edit", data={"kind": "married", "start_day": "3", "start_month": "6",
                                                   "start_year": "1980", "anniversary": "1", "back": str(toby)})
    assert conn.execute("SELECT start_day FROM partnerships").fetchone()[0] == 3
    assert "Ruth" not in client.get(f"/members/{toby}/partner").text.split("Everyone else")[0].split("Choose")[1]
    client.post(f"/partnerships/{pid}/edit", data={"remove": "1", "back": str(toby)})
    assert "None recorded" in client.get(f"/members/{toby}/edit").text
    # Bin emptying copes with partnerships
    client.post("/bin/empty")
    assert conn.execute("SELECT COUNT(*) FROM partnerships").fetchone()[0] == 0


def test_map_links_pdf_page_and_live_list(client, conn):
    hid = _household(client, conn, "Mr B Finch", "Finch", line1="9 New Street", town="Leeds", postcode="LS6 3AA")
    page = client.get(f"/households/{hid}").text
    assert "https://www.google.com/maps/search/?api=1&amp;query=9+New+Street%2C+Leeds%2C+LS6+3AA%2C+United+Kingdom" in page
    client.post("/households/new", data={"label_name": "Mr C Thin", "surname": "Thin", "town": "Leeds"})
    assert "google.com/maps" not in client.get(f"/households/{household_id(conn, 'Thin')}").text
    assert "data-live-list" in client.get("/households").text
    r = client.post("/labels/create", data={"count": "1", "start": "1", "layout": "avery_j8163", "title": "Test",
                                            "item_0": f"h:{hid}", "include_0": "1"})
    assert "data-pdf=" in r.text and "data-pdf-print" in r.text and "Open the PDF in a new tab" in r.text
    assert 'data-download="address-book-backup.json"' in client.get("/settings").text


def test_envelope_suggestions_and_titles(client, conn):
    hid = _household(client, conn, "Gwen & Bram Lark", "Lark", [{"first_name": "Gwen"}, {"first_name": "Bram"}])
    page = client.get(f"/households/{hid}?suggest=1").text
    assert "add titles" in page and "Show formal versions" in page
    gwen, bram = _member_id(conn, "Gwen"), _member_id(conn, "Bram")
    r = client.post(f"/households/{hid}/titles", data={f"title_{gwen}": "Mrs", f"title_{bram}": "Mr"})
    assert "Mr &amp; Mrs B Lark" in r.text and "Mr B &amp; Mrs G Lark" in r.text and "Show formal versions" not in r.text
    split = client.get(f"/members/{gwen}/split").text
    assert 'value="Mrs G Lark"' in split and 'data-value="Gwen Lark"' in split



def test_posting_check_in_background(client, conn, monkeypatch):
    import httpx
    from addressbook import posting

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url, **k):
            raise httpx.ConnectError("[Errno -3] Temporary failure in name resolution\nmore detail")

    monkeypatch.setattr(posting.httpx, "Client", FakeClient)
    monkeypatch.setattr(posting, "fetch_bank_holidays", lambda c: None)
    r = client.post("/settings/posting-dates/check", data={"check": "1"})
    assert r.status_code == 200
    assert r.json()["status"] == "Couldn't read Royal Mail's page: couldn't reach the site. Previous dates kept."
    assert 'data-async="' in client.get("/settings").text
    r = client.post("/settings/posting-dates/fetch", data={"check": "1"})
    assert "couldn&#39;t reach the site" in r.text or "couldn't reach the site" in r.text


def test_royal_mail_second_page_and_browser_headers(client, conn, monkeypatch):
    import httpx
    from addressbook import posting
    from test_units import ROYAL_MAIL_SAMPLE
    seen = []

    class FakeClient:
        def __init__(self, *a, headers=None, **k):
            self.headers = {k.lower(): v for k, v in (headers or {}).items()}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url, **k):
            seen.append((url, self.headers.get("user-agent", "")))
            if url == posting.ROYAL_MAIL_URLS[0]:
                return httpx.Response(403, request=httpx.Request("GET", url))
            return httpx.Response(200, text=ROYAL_MAIL_SAMPLE, request=httpx.Request("GET", url))

    monkeypatch.setattr(posting.httpx, "Client", FakeClient)
    monkeypatch.setattr(posting, "fetch_bank_holidays", lambda c: None)
    r = client.post("/settings/posting-dates/check", data={"check": "1"})
    assert r.json()["status"].startswith("Read ") and len(seen) == 2
    assert all("Chrome/" in ua for _, ua in seen)



def test_birthday_card_sent(client, conn):
    from datetime import date, timedelta
    soon = date.today() + timedelta(days=6)
    hid = _household(client, conn, "Mr B Finch", "Finch", [
        {"first_name": "Bram", "bday_day": str(soon.day), "bday_month": str(soon.month), "greeting": "post"}],
        line1="9 New Street", town="Leeds", postcode="LS6 3AA")
    bram = _member_id(conn, "Bram")
    page = client.get("/birthdays?days=30").text
    assert f"/birthdays/{bram}/{soon.year}/sent" in page and "Post by" in page
    r = client.post(f"/birthdays/{bram}/{soon.year}/sent", headers={"Accept": "application/json"}, data={"_": "1"})
    assert r.json() == {"value": 1}
    page = client.get("/birthdays?days=30").text
    assert 'sent-toggle on' in page and 'row bday sent' in page and "Bram" in page  # still listed
    assert 'label-btn' not in page
    assert "row bday sent" in client.get("/").text
    assert "birthday card sent" in client.get("/history").text
    r = client.post(f"/birthdays/{bram}/{soon.year}/sent", headers={"Accept": "application/json"}, data={"_": "1"})
    assert r.json() == {"value": 0}


def _fill_label_form(page: str, **extra) -> dict:
    count = int(re.search(r'name="count" value="(\d+)"', page).group(1))
    data = {"count": str(count), "start": "1", "layout": "avery_j8163",
            "content": re.search(r'name="content" value="(\w+)"', page).group(1), **extra}
    for i in range(count):
        data[f"item_{i}"] = re.search(rf'name="item_{i}" value="([^"]+)"', page).group(1)
        if re.search(rf'name="include_{i}" value="1" checked', page):
            data[f"include_{i}"] = "1"
    return data


def test_christmas_hand_delivered_labels_are_a_separate_name_only_batch(client, conn):
    import json
    from urllib.parse import parse_qs, urlparse
    import_sample(client)
    year = date.today().year
    client.post(f"/christmas/{year}/start")
    methods = dict(conn.execute("SELECT r.id, r.method FROM mailing_recipients r JOIN mailings m ON m.id=r.mailing_id"
                                " WHERE m.year=?", (year,)).fetchall())
    hand = {rid for rid, m in methods.items() if m == "hand"}
    assert hand and hand != set(methods)
    # A hand-delivered household with no address still gets a (name-only) label.
    no_addr = next(iter(hand))
    hid = conn.execute("SELECT household_id FROM mailing_recipients WHERE id=?", (no_addr,)).fetchone()[0]
    conn.execute("UPDATE addresses SET line1='', postcode='' WHERE household_id=?", (hid,))
    conn.commit()

    page = client.get(f"/christmas/{year}").text
    assert "for posted cards" in page and f"Print {len(hand)} label" in page and "for hand-delivered cards" in page

    # An unknown method falls back to posted cards, which never include hand-delivered ones.
    loc = client.post(f"/christmas/{year}/labels", data={"method": "bogus"}, follow_redirects=False).headers["location"]
    post_items = {int(i[2:]) for i in parse_qs(urlparse(loc).query)["items"][0].split(",")}
    assert post_items and not post_items & hand

    loc = client.post(f"/christmas/{year}/labels", data={"method": "hand"}, follow_redirects=False).headers["location"]
    q = parse_qs(urlparse(loc).query)
    assert q["names"] == ["1"] and "by hand" in q["title"][0]
    assert {int(i[2:]) for i in q["items"][0].split(",")} == hand
    page = client.get(loc).text
    assert 'name="content" value="name"' in page and "Add the addresses too" in page
    assert "can't be printed" not in page and "label-preview address" not in page
    r = client.post("/labels/create", data=_fill_label_form(page, title="Hand"))
    assert r.status_code == 200
    spec = json.loads(conn.execute("SELECT spec FROM label_jobs ORDER BY id DESC LIMIT 1").fetchone()[0])
    assert len(spec["labels"]) == len(hand) and all(len(block) == 1 for block in spec["labels"])
    printed = {rid for (rid,) in conn.execute("SELECT id FROM mailing_recipients WHERE label_printed=1")}
    assert printed == hand
    page = client.get(f"/christmas/{year}").text
    assert "for hand-delivered cards" not in page and "for posted cards" in page
    r = client.post(f"/christmas/{year}/labels", data={"method": "hand"})
    assert "Every hand-delivered card still to give has a label" in r.text


def test_label_prepare_can_switch_between_names_only_and_addresses(client, conn):
    import html
    import json
    import_sample(client)
    hid = household_id(conn, "Bloggs")
    page = client.get(f"/labels/prepare?items=h:{hid}").text
    assert 'name="content" value="full"' in page and "Just the names" in page and "label-preview address" in page
    page = client.get(f"/labels/prepare?items=h:{hid}&names=1&title=Test").text
    assert 'name="content" value="name"' in page and "label-preview address" not in page
    client.post("/labels/create", data=_fill_label_form(page, title="x" * 500))
    job = conn.execute("SELECT description, spec FROM label_jobs ORDER BY id DESC LIMIT 1").fetchone()
    assert json.loads(job["spec"])["labels"] == [[html.unescape(re.search(r'name="name_0" value="([^"]+)"', page).group(1))]]
    assert len(job["description"]) < 150


def test_by_hand_corner_note_on_hand_delivered_labels(client, conn):
    import json
    from urllib.parse import parse_qs, urlparse
    from addressbook import labels
    import_sample(client)
    year = date.today().year
    client.post(f"/christmas/{year}/start")
    loc = client.post(f"/christmas/{year}/labels", data={"method": "hand"}, follow_redirects=False).headers["location"]
    hand = parse_qs(urlparse(loc).query)["items"][0].split(",")
    page = client.get(loc).text
    assert 'name="mark_hand" value="1" checked' in page and "corner-tag" in page
    r = client.post("/labels/create", data=_fill_label_form(page, mark_hand="1"))
    job = re.search(r"/labels/job/(\d+)\.pdf", r.text).group(1)
    spec = json.loads(conn.execute("SELECT spec FROM label_jobs WHERE id=?", (job,)).fetchone()[0])
    assert spec["corners"] == ["By hand"] * len(hand)
    drawn = []
    from reportlab.pdfgen import canvas
    real = canvas.Canvas.drawRightString
    canvas.Canvas.drawRightString = lambda self, x, y, text, *a, **k: (drawn.append(text), real(self, x, y, text, *a, **k))[1]
    try:
        assert client.get(f"/labels/job/{job}.pdf").content.startswith(b"%PDF")
    finally:
        canvas.Canvas.drawRightString = real
    assert drawn == ["By hand"] * len(hand)

    # Without the option there's no corner note; posted labels never get one.
    client.post(f"/christmas/{year}/labels/reset", data={"which": "hand"})
    page = client.get(loc).text
    client.post("/labels/create", data=_fill_label_form(page))
    assert "corners" not in json.loads(conn.execute("SELECT spec FROM label_jobs ORDER BY id DESC LIMIT 1").fetchone()[0])
    loc = client.post(f"/christmas/{year}/labels", data={"method": "post"}, follow_redirects=False).headers["location"]
    page = client.get(loc).text
    assert "mark_hand" not in page
    client.post("/labels/create", data=_fill_label_form(page, mark_hand="1"))
    assert "corners" not in json.loads(conn.execute("SELECT spec FROM label_jobs ORDER BY id DESC LIMIT 1").fetchone()[0])

    # Stored corner notes are only ever the allowed text.
    assert labels.clean_corners(["<script>", "By hand", 5], 4) == ["", "By hand", "", ""]
    assert labels.clean_corners(None, 2) == ["", ""]


def test_reset_printed_labels_keeps_everything_else_and_can_be_undone(client, conn):
    import_sample(client)
    year = date.today().year
    client.post(f"/christmas/{year}/start")
    season = conn.execute("SELECT id FROM mailings WHERE year=? AND deleted_at IS NULL", (year,)).fetchone()[0]
    rows = lambda: {r["id"]: dict(r) for r in conn.execute(
        "SELECT id, method, label_printed, written, sent, received FROM mailing_recipients WHERE mailing_id=?",
        (season,))}
    older = conn.execute("SELECT COUNT(*) FROM mailing_recipients WHERE mailing_id<>? AND label_printed=1",
                         (season,)).fetchone()[0]
    conn.execute("UPDATE mailing_recipients SET label_printed=1, written=1, sent=1, received=1 WHERE mailing_id=?",
                 (season,))
    conn.commit()
    before = rows()
    assert {r["method"] for r in before.values()} == {"post", "hand"}
    page = client.get(f"/christmas/{year}").text
    assert "Need to print labels again?" in page and 'value="all"' in page

    r = client.post(f"/christmas/{year}/labels/reset", data={"which": "nonsense"})
    assert "Choose which labels" in r.text and rows() == before
    r = client.post(f"/christmas/{year}/labels/reset", data={"which": "post"})
    assert "ready to print again" in r.text
    after = rows()
    for rid, row in after.items():
        assert row["label_printed"] == (0 if before[rid]["method"] == "post" else 1)
        assert (row["written"], row["sent"], row["received"]) == (1, 1, 1)
    batch = conn.execute("SELECT id FROM batches ORDER BY id DESC LIMIT 1").fetchone()[0]
    client.post(f"/undo/batch/{batch}")
    assert rows() == before

    client.post(f"/christmas/{year}/labels/reset", data={"which": "all"})
    assert all(r["label_printed"] == 0 and r["received"] == 1 for r in rows().values())
    r = client.post(f"/christmas/{year}/labels/reset", data={"which": "all"})
    assert "No printed labels to reset" in r.text
    # Other years are never touched.
    assert conn.execute("SELECT COUNT(*) FROM mailing_recipients WHERE mailing_id<>? AND label_printed=1",
                        (season,)).fetchone()[0] == older
    assert client.post(f"/christmas/{year + 50}/labels/reset", data={"which": "all"}).status_code in (400, 404)


def test_print_one_christmas_card_label_before_the_bulk_run(client, conn):
    import html
    from urllib.parse import parse_qs, urlparse
    import_sample(client)
    year = date.today().year
    client.post(f"/christmas/{year}/start")
    page = client.get(f"/christmas/{year}?show=all").text
    links = [html.unescape(u) for u in re.findall(r'href="([^"]*/labels/prepare\?[^"]+)"', page)]
    assert links and "Print label" in page and "Print again" not in page
    one = next(u for u in links if "names=0" in u)
    rid = int(parse_qs(urlparse(one).query)["items"][0][2:])
    prep = client.get(one).text
    assert 'name="count" value="1"' in prep
    client.post("/labels/create", data=_fill_label_form(prep))
    printed = {i for (i,) in conn.execute("SELECT id FROM mailing_recipients WHERE label_printed=1")}
    assert printed == {rid}
    page = client.get(f"/christmas/{year}?show=all").text
    assert "Print again" in page and "Label printed" in page
    # The bulk run for posted cards leaves out the one already printed.
    loc = client.post(f"/christmas/{year}/labels", data={"method": "post"}, follow_redirects=False).headers["location"]
    items = parse_qs(urlparse(loc).query)["items"][0].split(",")
    assert items and f"r:{rid}" not in items


def test_overseas_labels_can_be_printed_on_their_own(client, conn):
    from urllib.parse import parse_qs, urlparse
    import_sample(client)
    year = date.today().year
    client.post(f"/christmas/{year}/start")
    loc = client.post(f"/christmas/{year}/labels", data={"method": "post"}, follow_redirects=False).headers["location"]
    every = parse_qs(urlparse(loc).query)["items"][0].split(",")
    abroad = [rid for (rid,) in conn.execute(
        "SELECT r.id FROM mailing_recipients r JOIN addresses a ON a.household_id=r.household_id"
        " AND a.deleted_at IS NULL AND a.valid_to IS NULL"
        " WHERE r.method='post' AND a.country NOT IN ('', 'United Kingdom')") if f"r:{rid}" in every]
    assert len(abroad) == 1 and len(every) > 1
    abroad = abroad[0]
    page = client.get(f"/christmas/{year}").text
    assert "Print 1 overseas label now" in page
    loc = client.post(f"/christmas/{year}/labels", data={"method": "overseas"}, follow_redirects=False).headers["location"]
    q = parse_qs(urlparse(loc).query)
    assert q["items"] == [f"r:{abroad}"] and "overseas" in q["title"][0]


def test_header_search_suggestions(client, conn):
    import_sample(client)
    assert client.get("/search/suggest?q=b").json() == {"q": "b", "total": 0, "results": []}
    data = client.get("/search/suggest?q=Bloggs").json()
    assert data["total"] >= 1 and len(data["results"]) == min(data["total"], 8)
    hit = data["results"][0]
    assert set(hit) == {"id", "name", "where"} and isinstance(hit["id"], int) and "Bloggs" in hit["name"]
    assert client.get("/search/suggest?q=zzzzzz").json()["results"] == []
    assert len(client.get("/search/suggest?q=" + "x" * 5000).json()["q"]) == 100
    # More than eight matches: eight shown, with the total for "See all".
    for i in range(10):
        client.post("/households/new", data={"display_name": f"Sampleton {i}", "label_name": f"Mr Q Sampleton {i}",
                                             "surname": "Sampleton"})
    data = client.get("/search/suggest?q=sampleton").json()
    assert data["total"] == 10 and len(data["results"]) == 8
    assert "data-suggest" in client.get("/").text


def test_posted_card_without_a_full_address_offers_to_add_it(client, conn):
    import_sample(client)
    year = date.today().year
    client.post(f"/christmas/{year}/start")
    rid, hid = conn.execute("SELECT r.id, r.household_id FROM mailing_recipients r JOIN mailings m ON m.id=r.mailing_id"
                            " WHERE m.year=? AND r.method='post' LIMIT 1", (year,)).fetchone()
    conn.execute("UPDATE addresses SET line1='', line2='', postcode='', town='Utrecht', country='Netherlands'"
                 " WHERE household_id=?", (hid,))
    conn.commit()
    page = client.get(f"/christmas/{year}?show=all").text
    row = page[page.index(f"/christmas/r/{rid}/") - 3000:page.index(f"/christmas/r/{rid}/")]
    assert f'href="/households/{hid}/edit">✏️ Add the address to print a label' in row
    assert f"items=r%3A{rid}&" not in page


def test_household_page_marks_this_years_card_received(client, conn):
    from addressbook.routes_contacts import season_year
    import_sample(client)
    year = season_year(date.today())
    hid = household_id(conn, "Bloggs")
    page = client.get(f"/households/{hid}").text
    assert "xmas-now" not in page  # no season started yet
    client.post(f"/christmas/{year}/start")
    rid = conn.execute("SELECT r.id FROM mailing_recipients r JOIN mailings m ON m.id=r.mailing_id"
                       " WHERE m.year=? AND r.household_id=?", (year, hid)).fetchone()
    page = client.get(f"/households/{hid}").text
    assert f"Christmas {year}" in page
    assert rid, "the sample's Bloggs household is on the card list"
    rid = rid[0]
    assert f"/christmas/r/{rid}/toggle/received?next=/households/{hid}" in page
    r = client.post(f"/christmas/r/{rid}/toggle/received?next=/households/{hid}", follow_redirects=False)
    assert r.headers["location"].startswith(f"/households/{hid}")
    assert conn.execute("SELECT received FROM mailing_recipients WHERE id=?", (rid,)).fetchone()[0] == 1
    # An off-site "next" is ignored.
    r = client.post(f"/christmas/r/{rid}/toggle/received?next=//evil.example", follow_redirects=False)
    assert "evil" not in r.headers["location"]

    # A household that isn't on this year's list can still be marked as having sent a card.
    client.post("/households/new", data={"display_name": "The Newcards", "label_name": "Mr N Newcards",
                                         "surname": "Newcards"})
    new = household_id(conn, "Newcards")
    page = client.get(f"/households/{new}").text
    assert "Not on this year's list" in page and f'action="/christmas/{year}/add"' in page
    r = client.post(f"/christmas/{year}/add", data={"household_id": new, "mode": "received",
                                                     "next": f"/households/{new}"})
    assert "marked as received" in r.text and "Not sending a card" in r.text
    row = conn.execute("SELECT sending, received FROM mailing_recipients r JOIN mailings m ON m.id=r.mailing_id"
                       " WHERE m.year=? AND r.household_id=?", (year, new)).fetchone()
    assert tuple(row) == (0, 1)


def test_household_page_folds_away_older_christmas_years(client, conn):
    import_sample(client)
    hid = household_id(conn, "Bloggs")
    for y in (2010, 2011, 2012):
        conn.execute("INSERT INTO mailings (name, kind, year, created_at) VALUES (?, 'christmas', ?, '2026-01-01')",
                     (f"Christmas {y}", y))
    conn.commit()
    years = [y for (y,) in conn.execute("SELECT year FROM mailings WHERE kind='christmas' AND deleted_at IS NULL"
                                         " ORDER BY year DESC")]
    assert len(years) > 3
    page = client.get(f"/households/{hid}").text
    table, _, rest = page.partition("older-years")
    assert f">{years[0]}</a>" in table and f">{years[1]}</a>" in table and f">{years[2]}</a>" not in table
    assert f"{len(years) - 2} earlier years" in rest and f">{years[-1]}</a>" in rest


def test_no_birthday_list_and_quick_entry(client, conn):
    import html
    import_sample(client)
    hid = household_id(conn, "Bloggs")
    client.post(f"/households/{hid}/members/new", data={"kind": "person", "first_name": "Quill", "status": "current"})
    client.post(f"/households/{hid}/members/new", data={"kind": "person", "first_name": "Wren", "status": "deceased"})
    client.post(f"/households/{hid}/members/new", data={"kind": "pet", "first_name": "Biscuit", "species": "dog"})
    mid = conn.execute("SELECT id FROM members WHERE first_name='Quill'").fetchone()[0]
    count = lambda: conn.execute(
        "SELECT COUNT(*) FROM members m JOIN households h ON h.id=m.household_id WHERE m.deleted_at IS NULL"
        " AND h.deleted_at IS NULL AND h.archived=0 AND m.kind='person' AND m.status='current'"
        " AND m.bday_day IS NULL").fetchone()[0]
    n = count()
    page = client.get("/birthdays").text
    assert f'view=missing" class="">No birthday <small>{n}</small>' in page
    page = client.get("/birthdays?view=missing").text
    assert f'id="h{hid}"' in page and "Quill" in page
    assert "Wren" not in page and "Biscuit" not in page  # passed away, and pets, aren't listed
    assert page.count('class="bday-add"') == n

    # Bad dates are refused without saving anything.
    for bad in ({"day": "31", "month": "2"}, {"day": "45", "month": "1"}, {"day": "3", "month": "13"},
                {"day": "3", "month": "1", "year": "1700"}, {"day": "x", "month": "1"}, {"month": "4"}):
        r = client.post(f"/members/{mid}/birthday", data=bad)
        assert "isn't a date" in html.unescape(r.text)
        assert conn.execute("SELECT bday_day FROM members WHERE id=?", (mid,)).fetchone()[0] is None
    r = client.post(f"/members/{mid}/birthday", data={"day": "29", "month": "2", "year": ""})
    assert "Saved Quill's birthday" in html.unescape(r.text) and "Quill" not in r.text.split("No birthday", 1)[1]
    assert tuple(conn.execute("SELECT bday_day, bday_month, bday_year FROM members WHERE id=?",
                              (mid,)).fetchone()) == (29, 2, None)
    assert count() == n - 1
    batch = conn.execute("SELECT id FROM batches ORDER BY id DESC LIMIT 1").fetchone()[0]
    client.post(f"/undo/batch/{batch}")
    assert conn.execute("SELECT bday_day FROM members WHERE id=?", (mid,)).fetchone()[0] is None
    client.post(f"/members/{mid}/birthday", data={"day": "7", "month": "6", "year": "1990"})
    assert tuple(conn.execute("SELECT bday_day, bday_month, bday_year FROM members WHERE id=?",
                              (mid,)).fetchone()) == (7, 6, 1990)
    assert client.post("/members/999999/birthday", data={"day": "1", "month": "1"}).status_code == 404


def test_new_household_on_the_card_list_joins_this_years_christmas(client, conn):
    import html
    from addressbook.routes_contacts import season_year
    import_sample(client)
    year = season_year(date.today())
    client.post(f"/christmas/{year}/start")
    in_season = lambda hid: conn.execute(
        "SELECT r.sending, r.method FROM mailing_recipients r JOIN mailings m ON m.id=r.mailing_id"
        " WHERE m.year=? AND r.household_id=? AND r.deleted_at IS NULL", (year, hid)).fetchone()
    r = client.post("/households/new", data={"display_name": "The Latecomers", "label_name": "Mr L Latecomer",
                                             "surname": "Latecomer", "xmas_on_list": "1", "xmas_method": "hand"})
    assert f"Added to Christmas {year}" in html.unescape(r.text)
    hid = household_id(conn, "Latecomer")
    assert tuple(in_season(hid)) == (1, "hand")
    # Undoing the add takes them out of this year too.
    batch = conn.execute("SELECT id FROM batches ORDER BY id DESC LIMIT 1").fetchone()[0]
    client.post(f"/undo/batch/{batch}")
    assert in_season(hid) is None

    # Not on the card list: not added, but the household page offers it.
    client.post("/households/new", data={"display_name": "The Maybes", "label_name": "Ms M Maybe",
                                         "surname": "Maybe"})
    hid = household_id(conn, "Maybe")
    assert in_season(hid) is None
    page = client.get(f"/households/{hid}").text
    assert "Send them a card this year" in page and "Add to card list" in page
    r = client.post(f"/christmas/{year}/add", data={"household_id": hid, "mode": "send",
                                                     "next": f"/households/{hid}"})
    assert f"Added to Christmas {year}" in r.text and "Send them a card this year" not in r.text
    assert in_season(hid)[0] == 1
    # Just this year: they aren't put on the card list for future years.
    assert conn.execute("SELECT xmas_on_list FROM households WHERE id=?", (hid,)).fetchone()[0] == 0

    # "Add to card list" on the household page adds them to this year as well.
    client.post("/households/new", data={"display_name": "The Listers", "label_name": "Mr L Lister",
                                         "surname": "Lister"})
    hid = household_id(conn, "Lister")
    r = client.post(f"/christmas/list/{hid}", data={"on": "1"})
    assert f"Added to Christmas {year}" in r.text and in_season(hid)[0] == 1
    batch = conn.execute("SELECT id FROM batches ORDER BY id DESC LIMIT 1").fetchone()[0]
    client.post(f"/undo/batch/{batch}")
    assert in_season(hid) is None
    assert conn.execute("SELECT xmas_on_list FROM households WHERE id=?", (hid,)).fetchone()[0] == 0

    # Ticking "on the card list" later, by editing, adds them too.
    client.post("/households/new", data={"display_name": "The Laters", "label_name": "Mr L Later", "surname": "Later"})
    hid = household_id(conn, "Later")
    edit = client.get(f"/households/{hid}/edit").text
    data = {k: v for k, v in re.findall(r'<input[^>]*name="(\w+)"[^>]*value="([^"]*)"', edit)}
    data.update({"display_name": "The Laters", "label_name": "Mr L Later", "surname": "Later", "xmas_on_list": "1",
                 "xmas_method": "post"})
    r = client.post(f"/households/{hid}/edit", data=data)
    assert f"Added to Christmas {year}" in r.text and in_season(hid)[0] == 1
    assert "➕ Add</a>" in client.get(f"/christmas/{year}").text


def test_add_to_this_year_picker_and_missing_choice(client, conn):
    import json
    import_sample(client)
    year = date.today().year
    client.post(f"/christmas/{year}/start")
    client.post("/households/new", data={"display_name": "The </script> Testers", "label_name": "Mr T Tester",
                                         "surname": "Tester"})
    page = client.get(f"/christmas/{year}").text
    raw = re.search(r'<script type="application/json" data-pick-options>(.*?)</script>', page, re.S).group(1)
    assert "</script>" not in raw  # names can't break out of the data block
    pick = json.loads(raw)
    hid = household_id(conn, "Tester")
    entry = next(o for o in pick if o["id"] == hid)
    assert entry["name"] == "Mr T Tester" and "tester" in entry["find"]
    assert "Add to Christmas" in page and 'class="primary block"' in page
    r = client.post(f"/christmas/{year}/add", data={"household_id": "", "mode": "send"})
    assert r.status_code == 200 and "Choose a household to add" in r.text
    r = client.post(f"/christmas/{year}/add", data={"household_id": "999999", "mode": "send"})
    assert "Choose a household to add" in r.text


def test_find_someone_on_the_christmas_list(client, conn):
    import_sample(client)
    year = date.today().year
    client.post(f"/christmas/{year}/start")
    rid, hid = conn.execute("SELECT r.id, r.household_id FROM mailing_recipients r JOIN mailings m ON m.id=r.mailing_id"
                            " WHERE m.year=? AND r.method='post' LIMIT 1", (year,)).fetchone()
    client.post(f"/households/{hid}/members/new", data={"kind": "person", "first_name": "Zebedee", "status": "current"})
    # Already sent, so not under "To send" - but finding still shows them.
    conn.execute("UPDATE mailing_recipients SET sent=1 WHERE id=?", (rid,))
    conn.commit()
    page = client.get(f"/christmas/{year}").text
    assert f'id="r{rid}"' not in page and "data-xmas-find" in page
    page = client.get(f"/christmas/{year}?show=todo&find=zebed").text
    assert f'id="r{rid}"' in page and page.count('class="recipient"') == 1
    assert f"/christmas/r/{rid}/toggle/received" in page and "matching “zebed”" in page
    page = client.get(f"/christmas/{year}?find=nobody+at+all").text
    assert 'class="recipient"' not in page and "They sent us one" in page
    page = client.get(f"/christmas/{year}?find=" + "z" * 500).text
    assert "z" * 101 not in page


def test_label_counts_leave_out_cards_already_sent(client, conn):
    from urllib.parse import parse_qs, urlparse
    import_sample(client)
    year = date.today().year
    client.post(f"/christmas/{year}/start")
    loc = client.post(f"/christmas/{year}/labels", data={"method": "post"}, follow_redirects=False).headers["location"]
    every = parse_qs(urlparse(loc).query)["items"][0].split(",")
    assert len(every) >= 2
    # Two overseas cards, one already posted without a label.
    a, b = (int(i[2:]) for i in every[:2])
    for rid in (a, b):
        hid = conn.execute("SELECT household_id FROM mailing_recipients WHERE id=?", (rid,)).fetchone()[0]
        conn.execute("UPDATE addresses SET country='Luxembourg', postcode='L-1234', town='Testange', line1='1 Rue Test'"
                     " WHERE household_id=?", (hid,))
    conn.execute("UPDATE mailing_recipients SET sent=1 WHERE id=?", (b,))
    conn.commit()
    abroad = conn.execute(
        "SELECT COUNT(*) FROM mailing_recipients r JOIN addresses ad ON ad.household_id=r.household_id"
        " AND ad.valid_to IS NULL AND ad.deleted_at IS NULL JOIN mailings m ON m.id=r.mailing_id"
        " WHERE m.year=? AND r.method='post' AND r.sent=0 AND ad.country NOT IN ('', 'United Kingdom')",
        (year,)).fetchone()[0]
    page = client.get(f"/christmas/{year}").text
    assert f"Print {abroad} overseas label" in page
    shown = re.search(r"Overseas post <small class=\"muted\">(\d+)</small>", page).group(1)
    assert int(shown) == abroad
    loc = client.post(f"/christmas/{year}/labels", data={"method": "overseas"}, follow_redirects=False).headers["location"]
    items = parse_qs(urlparse(loc).query)["items"][0].split(",")
    assert f"r:{a}" in items and f"r:{b}" not in items and len(items) == abroad
    loc = client.post(f"/christmas/{year}/labels", data={"method": "post"}, follow_redirects=False).headers["location"]
    assert f"r:{b}" not in parse_qs(urlparse(loc).query)["items"][0].split(",")
    # Its own Print label button still works.
    page = client.get(f"/christmas/{year}?show=all").text
    assert f"items=r%3A{b}&" in page


def test_greetings_in_the_side_margins_of_label_sheets(client, conn):
    import json
    from reportlab.pdfgen import canvas
    from addressbook import labels
    from addressbook.db import get_settings
    import_sample(client)
    year = date.today().year
    client.post(f"/christmas/{year}/start")
    loc = client.post(f"/christmas/{year}/labels", data={"method": "post"}, follow_redirects=False).headers["location"]
    page = client.get(loc).text
    assert 'name="side_notes" value="1" >' in page  # offered, off until switched on in Settings
    client.post("/settings", data={"section": "labels", "label_layout": "avery_j8163", "label_offset_x": "0",
                                   "label_offset_y": "0", "label_side_notes": "1"})
    assert get_settings(conn)["label_side_notes"] is True
    page = client.get(loc).text
    assert 'name="side_notes" value="1" checked' in page
    r = client.post("/labels/create", data=_fill_label_form(page, side_notes="1", output="sheet"))
    job = re.search(r"/labels/job/(\d+)\.pdf", r.text).group(1)
    spec = json.loads(conn.execute("SELECT spec FROM label_jobs WHERE id=?", (job,)).fetchone()[0])
    assert len(spec["side_notes"]) == len(spec["labels"]) and any(spec["side_notes"])

    # The notes are drawn turned on their side, in the outer margins only.
    drawn = []
    real = canvas.Canvas.drawCentredString
    canvas.Canvas.drawCentredString = lambda self, x, y, text, *a, **k: (drawn.append(text), real(self, x, y, text, *a, **k))[1]
    try:
        assert client.get(f"/labels/job/{job}.pdf").content.startswith(b"%PDF")
    finally:
        canvas.Canvas.drawCentredString = real
    assert drawn == [n for n in spec["side_notes"] if n]

    # Emoji (pets) are dropped, long greetings are cut, and nothing is printed without the option.
    assert labels.clean_side_notes(["Ben & Rex 🐕", "x" * 300, None], 4) == ["Ben & Rex", "x" * 80, "", ""]
    r = client.post("/labels/create", data=_fill_label_form(client.get(loc).text, output="sheet"))
    spec = json.loads(conn.execute("SELECT spec FROM label_jobs ORDER BY id DESC LIMIT 1").fetchone()[0])
    assert "side_notes" not in spec
    assert client.get("/labels/test.pdf").content.startswith(b"%PDF")


def test_christmas_gifts_for_people(client, conn):
    import html
    import_sample(client)
    year = date.today().year
    hid = household_id(conn, "Bloggs")
    client.post(f"/households/{hid}/members/new", data={"kind": "person", "first_name": "Pip", "status": "current",
                                                         "xmas_gift": "  £20   in a card  " + "x" * 100})
    client.post(f"/households/{hid}/members/new", data={"kind": "person", "first_name": "Kit", "status": "current",
                                                         "xmas_gift": "£15.50"})
    client.post(f"/households/{hid}/members/new", data={"kind": "person", "first_name": "Gone", "status": "moved_out",
                                                         "xmas_gift": "£99"})
    client.post(f"/households/{hid}/members/new", data={"kind": "pet", "first_name": "Rufus", "species": "dog",
                                                         "xmas_gift": "£5"})
    gifts = dict(conn.execute("SELECT first_name, xmas_gift FROM members WHERE household_id=?", (hid,)).fetchall())
    assert gifts["Pip"].startswith("£20 in a card x") and len(gifts["Pip"]) == 60
    assert gifts["Kit"] == "£15.50" and gifts["Rufus"] == ""
    page = html.unescape(client.get(f"/households/{hid}").text)
    assert "🎁 £15.50 at Christmas" in page

    client.post(f"/christmas/{year}/start")
    page = html.unescape(client.get(f"/christmas/{year}").text)
    assert "🎁 Pip £20 in a card" in page and "Kit £15.50" in page and "Gone £99" not in page
    assert "3 Christmas gifts to give" not in page and "2 Christmas gifts to give · £35.50 in money" in page
    assert "?show=gifts" in page
    page = client.get(f"/christmas/{year}?show=gifts").text
    assert page.count('class="recipient"') == 1

    # Merging two records keeps the gift from the one being dropped.
    from addressbook import repo
    from addressbook.db import transaction
    from addressbook import audit
    keep = conn.execute("SELECT id FROM members WHERE first_name='Gone'").fetchone()[0]
    client.post(f"/households/{hid}/members/new", data={"kind": "person", "first_name": "Gone", "status": "current"})
    plain = conn.execute("SELECT id FROM members WHERE first_name='Gone' AND xmas_gift=''").fetchone()[0]
    with transaction(conn):
        b = audit.start_batch(conn, audit.SYSTEM, "merge")
        repo.merge_members(conn, b, plain, keep)
    assert conn.execute("SELECT xmas_gift FROM members WHERE id=?", (plain,)).fetchone()[0] == "£99"


def test_older_database_gets_the_christmas_gift_column(tmp_path):
    import sqlite3
    from addressbook import db
    path = tmp_path / "old.db"
    c = sqlite3.connect(path)
    c.row_factory = sqlite3.Row
    db.init_db(c)
    c.execute("PRAGMA foreign_keys=OFF")
    c.executescript("CREATE TABLE m2 AS SELECT * FROM members; DROP TABLE members;")
    added = {"xmas_gift", "bday_gift", "relation", "relation_of", "relation_of_id", "died_day", "died_month", "died_year"}
    cols = [r["name"] for r in c.execute("PRAGMA table_info(m2)") if r["name"] not in added]
    c.execute(f"CREATE TABLE members AS SELECT {', '.join(cols)} FROM m2")
    c.execute("DROP TABLE m2")
    c.execute("PRAGMA user_version=4")
    c.commit()
    assert "xmas_gift" not in {r["name"] for r in c.execute("PRAGMA table_info(members)")}
    db.init_db(c)
    assert added <= {r["name"] for r in c.execute("PRAGMA table_info(members)")}
    assert c.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION


def test_birthday_gifts_and_godparent_relationships(client, conn):
    import html
    from addressbook import repo
    import_sample(client)
    hid = household_id(conn, "Bloggs")
    client.post(f"/households/{hid}/members/new", data={
        "kind": "person", "first_name": "Pip", "status": "current", "bday_day": "3", "bday_month": "4",
        "bday_gift": "£10  book token", "relation": "godchild", "relation_of": "  Hugo  "})
    client.post(f"/households/{hid}/members/new", data={
        "kind": "person", "first_name": "Kit", "status": "current", "relation": "godparent", "relation_of": "me"})
    client.post(f"/households/{hid}/members/new", data={
        "kind": "person", "first_name": "Odd", "status": "current", "relation": "cousin", "relation_of": "Hugo"})
    client.post(f"/households/{hid}/members/new", data={
        "kind": "pet", "first_name": "Rufus", "species": "dog", "relation": "godchild", "bday_gift": "bone"})
    rows = {r["first_name"]: dict(r) for r in conn.execute(
        "SELECT first_name, bday_gift, relation, relation_of FROM members WHERE household_id=?", (hid,))}
    assert rows["Pip"] == {"first_name": "Pip", "bday_gift": "£10 book token", "relation": "godchild",
                           "relation_of": "Hugo"}
    assert rows["Odd"]["relation"] == "" and rows["Odd"]["relation_of"] == ""  # not a known relationship
    assert rows["Rufus"]["relation"] == "" and rows["Rufus"]["bday_gift"] == ""
    assert repo.relation_text(rows["Pip"]) == "Hugo's godchild"
    assert repo.relation_text(rows["Kit"]) == "My godparent"
    assert repo.relation_text({"relation": "godchild", "relation_of": ""}) == "Godchild"

    page = html.unescape(client.get(f"/households/{hid}").text)
    assert "Hugo's godchild" in page and "My godparent" in page and "🎁 £10 book token on their birthday" in page
    page = html.unescape(client.get("/birthdays?view=months").text)
    assert "Hugo's godchild" in page
    mid = conn.execute("SELECT id FROM members WHERE first_name='Kit'").fetchone()[0]
    form = client.get(f"/members/{mid}/edit").text
    assert 'value="godparent" selected' in form and "data-picker" in form



def test_whose_godchild_is_a_person_in_the_address_book(client, conn):
    import html
    import json
    import_sample(client)
    hid = household_id(conn, "Bloggs")
    client.post(f"/households/{hid}/members/new", data={"kind": "person", "first_name": "Hugo", "surname": "Bloggs",
                                                         "status": "current"})
    hugo = conn.execute("SELECT id FROM members WHERE first_name='Hugo'").fetchone()[0]
    form = client.get(f"/households/{hid}/members/new").text
    people = json.loads(re.search(r'data-pick-options>(.*?)</script>', form, re.S).group(1))
    assert any(p["id"] == hugo and p["name"] == "Hugo Bloggs" for p in people)
    # Picking Hugo links the record; the typed text doesn't matter.
    client.post(f"/households/{hid}/members/new", data={"kind": "person", "first_name": "Pip", "status": "current",
                                                         "relation": "godchild", "relation_of": "Hugo Blo",
                                                         "relation_of_id": str(hugo)})
    pip = conn.execute("SELECT id, relation_of, relation_of_id FROM members WHERE first_name='Pip'").fetchone()
    assert (pip["relation_of"], pip["relation_of_id"]) == ("Hugo", hugo)
    page = html.unescape(client.get(f"/households/{hid}").text)
    assert "Hugo's godchild" in page
    # Hugo's page lists his godchild, and the picker doesn't offer Hugo himself.
    form = html.unescape(client.get(f"/members/{hugo}/edit").text)
    assert "Hugo's godchildren and godparents" in form and "Pip" in form
    people = json.loads(re.search(r'data-pick-options>(.*?)</script>', form, re.S).group(1))
    assert hugo not in [p["id"] for p in people]
    # Nonsense or self links are ignored.
    client.post(f"/members/{hugo}/edit", data={"kind": "person", "first_name": "Hugo", "surname": "Bloggs",
                                               "status": "current", "relation": "godparent",
                                               "relation_of_id": str(hugo)})
    assert conn.execute("SELECT relation_of_id FROM members WHERE id=?", (hugo,)).fetchone()[0] is None

    # Renaming Hugo updates how Pip's badge reads, and undo puts it back.
    client.post(f"/members/{hugo}/edit", data={"kind": "person", "first_name": "Hugh", "surname": "Bloggs",
                                               "status": "current"})
    assert conn.execute("SELECT relation_of FROM members WHERE id=?", (pip["id"],)).fetchone()[0] == "Hugh"
    batch = conn.execute("SELECT id FROM batches ORDER BY id DESC LIMIT 1").fetchone()[0]
    client.post(f"/undo/batch/{batch}")
    assert conn.execute("SELECT relation_of FROM members WHERE id=?", (pip["id"],)).fetchone()[0] == "Hugo"

    # Deleting Hugo and emptying the Bin leaves Pip's record intact, unlinked.
    client.post(f"/members/{hugo}/delete")
    assert conn.execute("SELECT deleted_at FROM members WHERE id=?", (hugo,)).fetchone()[0]
    client.post("/bin/empty")
    assert conn.execute("SELECT COUNT(*) FROM members WHERE id=?", (hugo,)).fetchone()[0] == 0
    row = conn.execute("SELECT relation, relation_of, relation_of_id FROM members WHERE id=?", (pip["id"],)).fetchone()
    assert tuple(row) == ("godchild", "Hugo", None)


def test_birthday_gift_offers_a_label_and_message_only_does_not(client, conn):
    import_sample(client)
    hid = household_id(conn, "Bloggs")
    soon = date.today() + timedelta(days=10)
    for name, greeting in (("Pip", "gift"), ("Kit", "message")):
        client.post(f"/households/{hid}/members/new", data={
            "kind": "person", "first_name": name, "status": "current", "greeting": greeting, "remind": "1",
            "bday_day": str(soon.day), "bday_month": str(soon.month)})
    page = client.get("/birthdays").text
    pip = conn.execute("SELECT id FROM members WHERE first_name='Pip'").fetchone()[0]
    kit = conn.execute("SELECT id FROM members WHERE first_name='Kit'").fetchone()[0]
    assert f"items=m:{pip}&" in page and f"items=m:{kit}&" not in page


def test_birthday_gift_has_a_post_by_date(client, conn):
    from addressbook import birthdays
    from addressbook.db import get_settings
    import_sample(client)
    hid = household_id(conn, "Bloggs")
    soon = date.today() + timedelta(days=20)
    for name, greeting in (("Pip", "gift"), ("Kit", "hand"), ("Ivo", "post")):
        client.post(f"/households/{hid}/members/new", data={
            "kind": "person", "first_name": name, "status": "current", "greeting": greeting, "remind": "1",
            "bday_day": str(soon.day), "bday_month": str(soon.month)})
    items = {i["member"]["first_name"]: i for i in birthdays.upcoming(conn, date.today(), 60, get_settings(conn))}
    assert items["Pip"]["post_by"] == items["Ivo"]["post_by"] and items["Pip"]["post_by"] < soon
    assert items["Kit"]["post_by"] is None
    assert "Post by" in client.get("/birthdays").text


def test_archived_household_drops_out_of_this_years_cards_to_send(client, conn):
    from urllib.parse import parse_qs, urlparse
    import_sample(client)
    year = date.today().year
    client.post(f"/christmas/{year}/start")
    rows = conn.execute("SELECT r.id, r.household_id, r.method FROM mailing_recipients r JOIN mailings m"
                        " ON m.id=r.mailing_id WHERE m.year=? AND r.sending=1", (year,)).fetchall()
    rid, hid, method = next(r for r in rows if r["method"] == "hand")
    before = client.get(f"/christmas/{year}").text
    assert f'id="r{rid}"' in before
    client.post(f"/households/{hid}/archive")
    assert conn.execute("SELECT archived FROM households WHERE id=?", (hid,)).fetchone()[0] == 1
    for show in ("todo", "hand", "all"):
        page = client.get(f"/christmas/{year}?show={show}").text
        in_list = f'id="r{rid}"' in page
        assert not in_list or (show == "all" and "Archived</small>" in page)
    loc = client.post(f"/christmas/{year}/labels", data={"method": "hand"}, follow_redirects=False).headers["location"]
    if "items=" in loc:
        assert f"r:{rid}" not in parse_qs(urlparse(loc).query)["items"][0].split(",")
    # The household page doesn't offer this year's card while archived.
    assert "Send them a card this year" not in client.get(f"/households/{hid}").text
    # Nothing is lost: unarchiving brings the card back.
    client.post(f"/households/{hid}/archive")
    assert f'id="r{rid}"' in client.get(f"/christmas/{year}").text
    # A card already sent stays where it was.
    conn.execute("UPDATE mailing_recipients SET sent=1 WHERE id=?", (rid,))
    conn.commit()
    client.post(f"/households/{hid}/archive")
    assert f'id="r{rid}"' in client.get(f"/christmas/{year}?show=hand").text


def test_switch_a_card_between_post_and_hand_from_the_list(client, conn):
    import_sample(client)
    year = date.today().year
    client.post(f"/christmas/{year}/start")
    rid, hid = conn.execute("SELECT r.id, r.household_id FROM mailing_recipients r JOIN mailings m"
                            " ON m.id=r.mailing_id WHERE m.year=? AND r.method='hand' AND r.sending=1",
                            (year,)).fetchone()
    conn.execute("UPDATE mailing_recipients SET label_printed=1 WHERE id=?", (rid,))
    conn.commit()
    page = client.get(f"/christmas/{year}?show=hand").text
    row = page[page.index(f'id="r{rid}"'):]
    assert "📮 Post it instead" in row[:4000]
    r = client.post(f"/christmas/r/{rid}/method?show=hand", data={"method": "post"}, follow_redirects=False)
    assert r.headers["location"].endswith(f"#r{rid}") and "posting+this+year" in r.headers["location"]
    row = conn.execute("SELECT method, label_printed FROM mailing_recipients WHERE id=?", (rid,)).fetchone()
    assert tuple(row) == ("post", 0)  # the name-only hand label won't do for the post
    # Just this year: the household's usual way is unchanged.
    assert conn.execute("SELECT xmas_method FROM households WHERE id=?", (hid,)).fetchone()[0] == "hand"
    page = client.get(f"/christmas/{year}?show=post").text
    assert "🤝 Deliver by hand instead" in page[page.index(f'id="r{rid}"'):][:4000]
    batch = conn.execute("SELECT id FROM batches ORDER BY id DESC LIMIT 1").fetchone()[0]
    client.post(f"/undo/batch/{batch}")
    row = conn.execute("SELECT method, label_printed FROM mailing_recipients WHERE id=?", (rid,)).fetchone()
    assert tuple(row) == ("hand", 1)
    assert client.post(f"/christmas/r/{rid}/method", data={"method": "carrier pigeon"}).status_code == 400


def _import_file(client, name: str, data: bytes):
    r = client.post("/import/excel", files={"file": (name, data)})
    sid = re.search(r"/import/excel/(\d+)/map", str(r.url)).group(1)
    sheet = re.search(r'name="sheet"[^>]*>.*?<option value="([^"]+)"', r.text, re.S)
    form = {"sheet": sheet.group(1) if sheet else "Addresses", "header_row": "0"}
    for col, opts in re.findall(r'name="(col_\d+)"[^>]*>(.*?)</select>', r.text, re.S):
        form[col] = re.search(r'value="(\w+)" selected', opts).group(1)
    r = client.post(f"/import/excel/{sid}/map", data=form)
    assert r.status_code == 200
    r = client.post(f"/import/excel/{sid}/commit", data={})
    assert r.status_code == 200
    return form


def _snapshot(conn):
    hh = {}
    for h in conn.execute("SELECT * FROM households WHERE deleted_at IS NULL"):
        a = conn.execute("SELECT * FROM addresses WHERE household_id=? AND valid_to IS NULL AND deleted_at IS NULL",
                         (h["id"],)).fetchone()
        people = sorted((m["first_name"], m["kind"], m["status"]) for m in conn.execute(
            "SELECT * FROM members WHERE household_id=? AND deleted_at IS NULL", (h["id"],)))
        cards = sorted((r["year"], r["sent"], r["received"]) for r in conn.execute(
            "SELECT m.year, r.sent, r.received FROM mailing_recipients r JOIN mailings m ON m.id=r.mailing_id"
            " WHERE r.household_id=? AND r.deleted_at IS NULL AND (r.sent=1 OR r.received=1)", (h["id"],)))
        hh[h["label_name"]] = {"surname": h["surname"], "list": h["xmas_on_list"], "method": h["xmas_method"],
                               "postcode": a["postcode"] if a else "", "line1": a["line1"] if a else "",
                               "country": a["country"] if a else "", "people": people, "cards": cards}
    return hh


def test_export_can_be_imported_again(client, conn, tmp_path, monkeypatch):
    import io
    import openpyxl
    from fastapi.testclient import TestClient
    from addressbook.db import connect
    from addressbook.main import app
    from conftest import USER
    import_sample(client)
    # The sample's pet is called "Rex2" to test an odd spreadsheet layout; real names have no digits.
    conn.execute("UPDATE members SET first_name='Patch' WHERE first_name='Rex2'")
    conn.commit()
    before = _snapshot(conn)
    xlsx = client.get("/export/addresses.xlsx").content
    wb = openpyxl.load_workbook(io.BytesIO(xlsx))
    assert wb.sheetnames == ["Addresses", "People"]
    header = [c.value for c in wb["Addresses"][1]]
    assert header[0] == "Envelope name" and "Sent 2021" in header and "Received 2016" in header
    people = [c.value for c in wb["People"][1]]
    assert people[:4] == ["Household", "Envelope name", "Title", "First name"]
    csv_text = client.get("/export/addresses.csv").text
    assert csv_text.splitlines()[0].startswith("Envelope name,Known as,Surname")

    for name, data in (("addresses.xlsx", xlsx), ("addresses.csv", csv_text.encode())):
        fresh = tmp_path / name.replace(".", "_")
        fresh.mkdir()
        monkeypatch.setenv("DATA_DIR", str(fresh))
        with TestClient(app) as again:
            again.headers.update(USER)
            mapping = _import_file(again, name, data)
            assert "label" in mapping.values() and "sent_year" in mapping.values()
            c2 = connect()
            after = _snapshot(c2)
            c2.close()
        for k in before:
            diff = {f: (after.get(k, {}).get(f), v) for f, v in before[k].items() if after.get(k, {}).get(f) != v}
            assert not diff, (name, k, diff)
        assert set(after) == set(before)


def test_people_and_birthdays_exports(client, conn):
    import csv
    import io
    import_sample(client)
    hid = household_id(conn, "Bloggs")
    client.post(f"/households/{hid}/members/new", data={
        "kind": "person", "first_name": "Pip", "status": "current", "bday_day": "3", "bday_month": "4",
        "bday_year": "2015", "greeting": "gift", "bday_gift": "£10", "xmas_gift": "=£20"})
    rows = list(csv.DictReader(io.StringIO(client.get("/export/people.csv").text)))
    pip = next(r for r in rows if r["First name"] == "Pip")
    assert pip["Birthday"] == "3 April" and pip["Born"] == "2015" and pip["Birthday gift"] == "£10"
    assert pip["Christmas gift"] == "'=£20" and pip["For their birthday we send"]
    assert any(r["Person or pet"].startswith("Pet") for r in rows)
    text = client.get("/export/birthdays.csv").text
    rows = list(csv.DictReader(io.StringIO(text)))
    assert list(rows[0]) == ["name", "day", "month", "year", "lead_days", "greeting", "note"]
    assert any(r["name"].startswith("Pip") and r["day"] == "3" and r["greeting"] == "gift" for r in rows)
    # The birthdays file is accepted by the birthdays import.
    from addressbook.importers.birthdays import parse_csv
    assert any(p["name"].startswith("Pip") and p["month"] == 4 for p in parse_csv(text))


def test_date_someone_passed_away(client, conn):
    import csv
    import io
    import_sample(client)
    hid = household_id(conn, "Bloggs")
    client.post(f"/households/{hid}/members/new", data={"kind": "person", "first_name": "Wren", "status": "current"})
    mid = conn.execute("SELECT id FROM members WHERE first_name='Wren'").fetchone()[0]
    form = client.get(f"/members/{mid}/edit").text
    assert 'name="died_day"' in form and 'data-show-if="status=deceased" hidden' in form
    died = lambda: tuple(conn.execute("SELECT died_day, died_month, died_year FROM members WHERE id=?",
                                      (mid,)).fetchone())
    base = {"kind": "person", "first_name": "Wren", "status": "deceased"}
    client.post(f"/members/{mid}/edit", data={**base, "died_day": "3", "died_month": "3", "died_year": "2026"})
    assert died() == (3, 3, 2026)
    page = client.get(f"/households/{hid}").text
    assert "Passed away 3 March 2026" in page
    rows = list(csv.DictReader(io.StringIO(client.get("/export/people.csv").text)))
    assert next(r for r in rows if r["First name"] == "Wren")["Status"] == "Passed away 3 March 2026"
    # Only part of the date is fine; impossible or future dates aren't kept.
    client.post(f"/members/{mid}/edit", data={**base, "died_month": "11", "died_year": "2019"})
    assert died() == (None, 11, 2019) and "Passed away November 2019" in client.get(f"/households/{hid}").text
    client.post(f"/members/{mid}/edit", data={**base, "died_day": "31", "died_month": "2", "died_year": "2020"})
    assert died() == (None, None, 2020)
    client.post(f"/members/{mid}/edit", data={**base, "died_year": str(date.today().year + 1)})
    assert died() == (None, None, None)
    # Not passed away: no date kept.
    client.post(f"/members/{mid}/edit", data={**base, "died_year": "2018"})
    client.post(f"/members/{mid}/edit", data={**base, "status": "current", "died_year": "2018"})
    assert died() == (None, None, None)
    batch = conn.execute("SELECT id FROM batches ORDER BY id DESC LIMIT 1").fetchone()[0]
    client.post(f"/undo/batch/{batch}")
    assert died() == (None, None, 2018)
