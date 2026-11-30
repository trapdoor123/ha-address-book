import io
import re
from datetime import date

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
    assert yank["country"] == "United States of America"
    # Christmas history: 2021 tracked both, 2016 only sent ("Recvd 2016" is empty)
    seasons = {r["year"]: dict(r) for r in conn.execute("SELECT * FROM mailings")}
    assert seasons[2021]["track_received"] == 1 and seasons[2016]["track_received"] == 0
    jones = household_id(conn, "Jones")
    rec = conn.execute("SELECT * FROM mailing_recipients WHERE household_id=? AND mailing_id=?",
                       (jones, seasons[2021]["id"])).fetchone()
    assert rec["sending"] == 0 and rec["received"] == 1
    # flagged rows are tagged
    tags = {r["surname"]: r["tags"] for r in conn.execute("SELECT surname, tags FROM households")}
    assert "Check import" in tags["Jones"]  # no address
    assert "Check import" in tags["Smith"]  # bad postcode
    assert "Check import" not in tags["Bloggs"]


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


def test_household_crud_history_and_move(client, conn):
    r = client.post("/households/new", data={"label_name": "Mr & Mrs T Test", "surname": "Test",
                                             "line1": "5 Old Lane", "town": "Oldtown", "postcode": "ab12de",
                                             "xmas_on_list": "1", "xmas_method": "post"})
    hid = household_id(conn, "Test")
    assert conn.execute("SELECT postcode FROM addresses WHERE household_id=?", (hid,)).fetchone()[0] == "AB1 2DE"
    client.post(f"/households/{hid}/members/new", data={"kind": "person", "first_name": "Tom", "title": "Mr"})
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


def test_hidden_rows_import_archived_for_review(client, conn):
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Title", "Initial", "LastName", "Add1", "Add2", "PostCode", "SendXmasCard?", "XmasCardTransport",
               "Sent 2021", "Notes"])
    ws.append(["Mr", "A", "Shown", "1 Road", "Town", "AB1 2DE", True, "Post", 1, "Al"])
    ws.append(["Mrs", "B", "Hiddenone", "2 Road", "Town", "AB1 2DE", False, None, 1, "Bea"])
    ws.append(["Mrs", "C", "Hiddentwo", "3 Road", "Town", "AB1 2DE", False, None, None, "Cy"])
    ws.row_dimensions[3].hidden = True
    ws.row_dimensions[4].hidden = True
    buf = io.BytesIO()
    wb.save(buf)
    r = client.post("/import/excel", files={"file": ("list.xlsx", buf.getvalue())})
    sid = re.search(r"/import/excel/(\d+)/map", str(r.url)).group(1)
    form = {"sheet": "Sheet", "header_row": "0"}
    for name, opts in re.findall(r'name="(col_\d+)"[^>]*>(.*?)</select>', r.text, re.S):
        form[name] = re.search(r'value="(\w+)" selected', opts).group(1)
    r = client.post(f"/import/excel/{sid}/map", data=form)
    assert "Hidden in your spreadsheet" in r.text and 'name="archive_3"' in r.text
    # untick "archive" for row 4 only: it imports as normal
    data = {f"present_{n}": "1" for n in (2, 3, 4)}
    data.update({f"include_{n}": "1" for n in (2, 3, 4)})
    data["archive_3"] = "1"
    r = client.post(f"/import/excel/{sid}/commit", data=data)
    assert "Review hidden rows" in r.text and "Hiddenone" not in client.get("/households").text
    rows = {r["surname"]: dict(r) for r in conn.execute("SELECT * FROM households")}
    assert rows["Hiddenone"]["archived"] == 1 and "Hidden in spreadsheet" in rows["Hiddenone"]["tags"]
    assert rows["Hiddentwo"]["archived"] == 0 and rows["Shown"]["archived"] == 0
    # Christmas history is still kept for the archived household
    assert conn.execute("SELECT COUNT(*) FROM mailing_recipients WHERE household_id=?",
                        (rows["Hiddenone"]["id"],)).fetchone()[0] == 1
    # review: keep it
    client.post(f"/households/{rows['Hiddenone']['id']}/hidden-review", data={"action": "keep"})
    h = conn.execute("SELECT * FROM households WHERE id=?", (rows["Hiddenone"]["id"],)).fetchone()
    assert h["archived"] == 0 and "Hidden in spreadsheet" not in h["tags"]
    assert "All reviewed" in client.get("/review/hidden").text
