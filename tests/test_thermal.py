"""Thermal label printing: rendering, TSPL/ZPL encoding, transports and the web flow (made-up data)."""
import re
import socket
import threading
import time
from datetime import date

import pytest

from conftest import import_sample


def _cfg(**over):
    from addressbook import thermal
    from addressbook.db import DEFAULT_SETTINGS
    s = dict(DEFAULT_SETTINGS)
    s.update(over)
    return thermal.config(s)


def _household(client, conn, label="Mr T Thermal", surname="Thermal"):
    client.post("/households/new", data={"label_name": label, "surname": surname, "line1": "7 Gap Lane",
                                         "town": "Testville", "postcode": "AB1 2DE"})
    return conn.execute("SELECT id FROM households WHERE surname=?", (surname,)).fetchone()[0]


def _enable(client, **extra):
    data = {"section": "thermal", "thermal_enabled": "1", "thermal_transport": "usb",
            "thermal_device": "/dev/usb/lp0", "thermal_language": "tspl", "thermal_width_mm": "102",
            "thermal_height_mm": "51", "thermal_gap_mm": "3", "thermal_dpi": "203", "thermal_offset_x": "0",
            "thermal_offset_y": "0", "thermal_density": "8", "thermal_port": "9100"}
    data.update(extra)
    return client.post("/settings", data=data)


@pytest.fixture()
def sent(monkeypatch):
    """Capture what would be sent to the printer."""
    from addressbook import thermal
    jobs = []
    monkeypatch.setattr(thermal, "send", lambda data, cfg: jobs.append((data, cfg)))
    return jobs


# ---------------------------------------------------------------- units
def test_config_is_bounded():
    c = _cfg(thermal_width_mm=float("nan"), thermal_height_mm=9999, thermal_gap_mm=-4, thermal_dpi=999,
             thermal_device="/etc/passwd", thermal_language="pcl", thermal_transport="carrier-pigeon",
             thermal_density=99, thermal_port="x", thermal_offset_x=-500)
    assert c["width_mm"] == 102.0 and c["height_mm"] == 300 and c["gap_mm"] == 0
    assert c["dpi"] == 203 and c["device"] == "/dev/usb/lp0" and c["language"] == "tspl"
    assert c["transport"] == "usb" and c["density"] == 15 and c["port"] == 9100 and c["offset_x"] == -20
    assert c["size_text"] == "102 × 300 mm"


def test_render_size_polarity_and_fit():
    from addressbook import thermal
    cfg = _cfg()
    img = thermal.render(["Mr & Mrs J Bloggs", "1 High Street", "Testville", "AB1 2DE"], cfg)
    assert img.mode == "1" and img.width % 8 == 0 and img.width >= 815 and img.height == 408
    raw = img.tobytes()
    assert raw[0] == 0xFF  # corner is white: 1 bits = white, so black prints as 0 (TSPL)
    assert any(b != 0xFF for b in raw)  # some text was drawn
    # a line far too long for the label is shortened, not dropped or overflowing
    long_img = thermal.render(["X" * 300, "1 Road"], cfg)
    assert long_img.size == img.size
    # 300 dpi scales the image
    assert thermal.render(["A"], _cfg(thermal_dpi=300)).height == round(51 / 25.4 * 300)


def test_offsets_move_the_text():
    from addressbook import thermal
    a = thermal.render(["Mr A"], _cfg())
    b = thermal.render(["Mr A"], _cfg(thermal_offset_x=5.0))
    first_black = lambda im: min(x for x in range(im.width) for y in range(im.height) if im.getpixel((x, y)) == 0)
    assert first_black(b) - first_black(a) == thermal.dots(5.0, 203)


def test_encode_tspl():
    from addressbook import thermal
    cfg = _cfg()
    job = thermal.build_job([["Mr A", "1 Road"], ["Mrs B", "2 Road"]], cfg)
    assert job.startswith(b"SIZE 102 mm,51 mm\r\nGAP 3 mm,0 mm\r\nDIRECTION 1,0\r\nREFERENCE 0,0\r\nDENSITY 8\r\n")
    assert job.count(b"CLS\r\n") == 2 and job.count(b"\r\nPRINT 1,1\r\n") == 2
    m = re.search(rb"BITMAP 0,0,(\d+),(\d+),0,", job)
    wb, h = int(m.group(1)), int(m.group(2))
    assert wb == 102 and h == 408
    start = m.end()
    assert job[start + wb * h:start + wb * h + 2] == b"\r\n"  # exactly wb*h bitmap bytes
    assert b"DIRECTION 0,0" in thermal.build_job([["A"]], _cfg(thermal_upside_down=True))


def test_encode_zpl():
    from addressbook import thermal
    cfg = _cfg(thermal_language="zpl", thermal_density=10)
    job = thermal.build_job([["Mr A"]], cfg).decode()
    assert job.startswith("^XA\n^PW816\n^LL408\n") and job.rstrip().endswith("^XZ") and "~SD20" in job
    total, wb, data = re.search(r"\^GFA,(\d+),\d+,(\d+),([0-9A-F]+)\^FS", job).groups()
    assert int(total) == int(wb) * 408 and len(data) == 2 * int(total)
    assert data.startswith("00")  # white is 0 in ZPL (inverted from the image)


def test_network_transport_sends_everything():
    from addressbook import thermal
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    got = bytearray()

    def serve():
        c, _ = srv.accept()
        while chunk := c.recv(65536):
            got.extend(chunk)
        c.close()
    t = threading.Thread(target=serve)
    t.start()
    data = thermal.build_job([["Mr A", "1 Road"]] * 3, _cfg())
    thermal.send(data, _cfg(thermal_transport="network", thermal_host="127.0.0.1",
                            thermal_port=srv.getsockname()[1]))
    t.join(5)
    srv.close()
    assert bytes(got) == data


def test_network_needs_a_valid_host():
    from addressbook import thermal
    with pytest.raises(thermal.PrinterError, match="IP address"):
        thermal.send(b"x", _cfg(thermal_transport="network", thermal_host=""))
    with pytest.raises(thermal.PrinterError, match="IP address"):
        thermal.send(b"x", _cfg(thermal_transport="network", thermal_host="bad host; rm"))
    assert thermal.valid_host("192.168.1.50") and thermal.valid_host("printer.local")
    assert not thermal.valid_host("a..b") and not thermal.valid_host("-x")


def test_usb_transport_writes_the_device(tmp_path, monkeypatch):
    from addressbook import thermal
    dev = tmp_path / "lp0"
    dev.write_bytes(b"")
    monkeypatch.setattr(thermal, "DEVICE_RE", re.compile(r".*"))
    data = bytes(range(256)) * 1000
    thermal.send(data, {**_cfg(), "device": str(dev)})
    assert dev.read_bytes() == data
    with pytest.raises(thermal.PrinterError, match="No printer at"):
        thermal.send(b"x", {**_cfg(), "device": str(tmp_path / "missing" / "lp9")})


def test_usb_device_path_is_checked():
    from addressbook import thermal
    with pytest.raises(thermal.PrinterError, match="Pick the USB printer"):
        thermal.send(b"x", {**_cfg(), "device": "/etc/passwd"})


def test_stuck_printer_times_out(monkeypatch):
    from addressbook import thermal
    monkeypatch.setattr(thermal, "SEND_TIMEOUT", 0.2)
    with pytest.raises(thermal.PrinterError, match="didn't take the job"):
        thermal._with_timeout(lambda progress: time.sleep(2), "/dev/usb/lp0")


def test_slow_printer_that_keeps_taking_data_is_not_an_error(monkeypatch):
    """A long job goes in bursts as the printer's buffer fills and empties: only a real stall is an error."""
    from addressbook import thermal
    monkeypatch.setattr(thermal, "SEND_TIMEOUT", 0.3)
    def slow(progress):
        for _ in range(8):  # 1.6 s in all, far past the timeout, but never 0.3 s without progress
            time.sleep(0.2)
            progress.moved(100)
    thermal._with_timeout(slow, "/dev/usb/lp0")

    def stalls(progress):
        progress.moved(100)
        time.sleep(2)
    with pytest.raises(thermal.PrinterError, match="stopped partway"):
        thermal._with_timeout(stalls, "/dev/usb/lp0")


def test_network_printer_gets_the_whole_job_in_pieces():
    import socket
    import threading
    from addressbook import thermal
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    got = bytearray()
    def accept():
        conn, _ = server.accept()
        with conn:
            while chunk := conn.recv(1000):
                got.extend(chunk)
                time.sleep(0.001)
    t = threading.Thread(target=accept)
    t.start()
    data = bytes(range(256)) * 400
    thermal.send(data, {**_cfg(), "transport": "network", "host": "127.0.0.1", "port": server.getsockname()[1]})
    t.join(5)
    server.close()
    assert bytes(got) == data


# ---------------------------------------------------------------- web
def test_settings_save_and_validate(client, conn):
    from addressbook.db import get_settings
    page = client.get("/settings").text
    assert 'id="thermal"' in page and "Use a label printer" in page
    r = _enable(client, thermal_device="/dev/../etc/passwd", thermal_host="evil host!", thermal_port="99999",
                thermal_language="pcl", thermal_dpi="999", thermal_width_mm="nan", thermal_density="-3",
                thermal_transport="network")
    assert r.status_code == 200
    s = get_settings(conn)
    assert s["thermal_enabled"] is True and s["thermal_device"] == "/dev/usb/lp0"
    assert s["thermal_host"] == "" and s["thermal_port"] == 65535 and s["thermal_language"] == "tspl"
    assert s["thermal_dpi"] == 203 and s["thermal_width_mm"] == 102.0 and s["thermal_density"] == 0
    assert s["thermal_transport"] == "network"
    _enable(client, thermal_device="/dev/usb/lp1", thermal_host="192.168.1.50", thermal_language="zpl")
    s = get_settings(conn)
    assert s["thermal_device"] == "/dev/usb/lp1" and s["thermal_host"] == "192.168.1.50"
    assert s["thermal_language"] == "zpl"


def test_test_label_route(client, conn, sent, monkeypatch):
    r = client.post("/settings/thermal-test", data={"section": "thermal"}, follow_redirects=False)
    assert r.headers["location"].endswith("#thermal") and "Tick" in r.headers["location"].replace("+", " ")
    assert sent == []
    r = client.post("/settings/thermal-test", data={**{"thermal_enabled": "1", "thermal_width_mm": "102",
                                                     "thermal_height_mm": "38"}}, follow_redirects=False)
    assert "test+label+sent" in r.headers["location"] and len(sent) == 1
    data, cfg = sent[0]
    assert data.startswith(b"SIZE 102 mm,38 mm") and cfg["height_mm"] == 38

    from addressbook import thermal

    def broken(data, cfg):
        raise thermal.PrinterError("No printer at /dev/usb/lp0.")
    monkeypatch.setattr(thermal, "send", broken)
    r = client.post("/settings/thermal-test", data={"thermal_enabled": "1"}, follow_redirects=False)
    assert "wasn%27t+printed" in r.headers["location"] and r.headers["location"].endswith("#thermal")


def test_prepare_page_offers_printer_only_when_enabled(client, conn):
    hid = _household(client, conn)
    page = client.get(f"/labels/prepare?items=h:{hid}").text
    assert 'name="output" value="sheet"' in page and "Label printer" not in page and "Make the PDF" in page
    _enable(client)
    page = client.get(f"/labels/prepare?items=h:{hid}").text
    assert 'value="thermal" checked' in page and "Print the labels" in page and "102 × 51 mm labels" in page


def test_print_job_on_the_label_printer(client, conn, sent):
    from addressbook.db import get_setting
    hid = _household(client, conn)
    _enable(client)
    before = get_setting(conn, "next_label_position")
    r = client.post("/labels/create", data={"count": "1", "output": "thermal", "title": "Birthday: Test",
                                            "item_0": f"h:{hid}", "include_0": "1"})
    assert "Sent 1 label to the label printer" in r.text and "Print again" in r.text
    assert len(sent) == 1 and sent[0][0].count(b"PRINT 1,1") == 1
    job = conn.execute("SELECT * FROM label_jobs ORDER BY id DESC").fetchone()
    assert job["description"] == "Label printer: Birthday: Test: 1 label"
    assert get_setting(conn, "next_label_position") == before  # the sheet position is untouched
    assert get_setting(conn, "label_output") == "thermal"
    png = client.get(f"/labels/job/{job['id']}/preview/0.png")
    assert png.headers["content-type"] == "image/png" and png.content.startswith(b"\x89PNG")
    assert client.get(f"/labels/job/{job['id']}/preview/1.png").status_code == 404
    assert client.get(f"/labels/job/{job['id']}.pdf").status_code == 404
    r = client.post(f"/labels/job/{job['id']}/thermal")
    assert "Sent 1 label" in r.text and len(sent) == 2


def test_printer_errors_are_shown_and_can_be_retried(client, conn, monkeypatch):
    from addressbook import thermal
    hid = _household(client, conn)
    _enable(client)

    def broken(data, cfg):
        raise thermal.PrinterError("No printer at /dev/usb/lp0.")
    monkeypatch.setattr(thermal, "send", broken)
    r = client.post("/labels/create", data={"count": "1", "output": "thermal", "item_0": f"h:{hid}",
                                            "include_0": "1"})
    assert "Not printed: No printer at /dev/usb/lp0." in r.text and "Print again" in r.text


def test_sheet_jobs_still_work_and_can_go_to_the_printer(client, conn, sent):
    hid = _household(client, conn)
    _enable(client)
    r = client.post("/labels/create", data={"count": "1", "output": "sheet", "start": "2", "layout": "avery_j8163",
                                            "item_0": f"h:{hid}", "include_0": "1"})
    assert "data-pdf=" in r.text and "Print these on the label printer instead" in r.text and sent == []
    job = re.search(r"/labels/job/(\d+)\.pdf", r.text).group(1)
    assert client.get(f"/labels/job/{job}.pdf").content.startswith(b"%PDF")
    r = client.post(f"/labels/job/{job}/thermal")
    assert "Sent 1 label" in r.text and len(sent) == 1


def test_old_jobs_without_output_and_disabled_printer(client, conn, sent):
    import json
    hid = _household(client, conn)
    conn.execute("INSERT INTO label_jobs(created_at, description, spec) VALUES('2026-01-01T00:00:00+00:00','Old',?)",
                 (json.dumps({"layout": "avery_j8163", "start": 1, "offset_x": 0, "offset_y": 0,
                              "labels": [["Mr A", "1 Road"]]}),))
    jid = conn.execute("SELECT MAX(id) FROM label_jobs").fetchone()[0]
    page = client.get(f"/labels/job/{jid}").text
    assert "data-pdf=" in page and "label printer instead" not in page
    assert client.get(f"/labels/job/{jid}.pdf").content.startswith(b"%PDF")
    # thermal output is refused while the printer is switched off
    r = client.post("/labels/create", data={"count": "1", "output": "thermal", "item_0": f"h:{hid}",
                                            "include_0": "1"})
    assert "data-pdf=" in r.text and sent == []
    r = client.post(f"/labels/job/{jid}/thermal")
    assert "Turn on the label printer" in r.text and sent == []


def test_christmas_labels_on_the_printer_mark_recipients(client, conn, sent):
    import_sample(client)
    _enable(client)
    year = date.today().year
    client.post(f"/christmas/{year}/start")
    loc = client.post(f"/christmas/{year}/labels", follow_redirects=False).headers["location"]
    page = client.get(loc).text
    count = int(re.search(r'name="count" value="(\d+)"', page).group(1))
    data = {"count": str(count), "output": "thermal", "title": "Xmas"}
    for i in range(count):
        data[f"item_{i}"] = re.search(rf'name="item_{i}" value="([^"]+)"', page).group(1)
        data[f"include_{i}"] = "1"
    r = client.post("/labels/create", data=data)
    assert f"Sent {count} label" in r.text
    assert sent[0][0].count(b"PRINT 1,1") == count
    printed = conn.execute("SELECT COUNT(*) FROM mailing_recipients WHERE label_printed=1").fetchone()[0]
    assert printed == count
    # the "printed" ticks are one batch, and undoing it clears them all
    batch = conn.execute("SELECT id FROM batches WHERE label LIKE 'Printed %' ORDER BY id DESC").fetchone()[0]
    client.post(f"/undo/batch/{batch}")
    assert conn.execute("SELECT COUNT(*) FROM mailing_recipients WHERE label_printed=1").fetchone()[0] == 0


def test_redirect_keeps_fragment_after_query(client):
    r = client.post("/settings/thermal-test", data={}, follow_redirects=False)
    loc = r.headers["location"]
    assert loc.index("?msg=") < loc.index("#thermal")


def test_corner_note_is_drawn_top_right_and_leaves_room_for_the_address():
    from addressbook import thermal
    cfg = thermal.config(_cfg())
    lines = ["Mr & Mrs J Bloggs", "1 High Street", "Testville", "AB1 2DE"]
    plain, marked = thermal.render(lines, cfg), thermal.render(lines, cfg, corner="By hand")
    w, h = plain.size
    top_right = (w // 2, 0, w, h // 6)
    black = lambda img, box: img.crop(box).histogram()[0]
    assert black(marked, top_right) > black(plain, top_right)
    # The address is pushed below the corner strip rather than drawn over it.
    first_row = lambda img: next(y for y in range(h) if any(img.getpixel((x, y)) == 0 for x in range(w // 2)))
    assert first_row(marked) > first_row(plain)


# ---------------------------------------------------------------- write a label
def test_write_a_label_prints_typed_text_on_the_label_printer(client, conn, sent):
    import html
    import json
    _enable(client)
    page = client.get("/labels/custom").text
    assert 'name="output" value="thermal" checked' in page and "See how it looks first" in page
    text = "\r\n  From: The Testers\r\n12 Example Road\r\nTestville AB1 2CD\r\n\r\n"
    r = client.post("/labels/custom", data={"text": text, "copies": "3", "output": "thermal", "action": "print"})
    assert "Sent 3 labels to the label printer" in html.unescape(r.text) and len(sent) == 1
    job = conn.execute("SELECT id, description, spec FROM label_jobs ORDER BY id DESC LIMIT 1").fetchone()
    spec = json.loads(job["spec"])
    assert spec["custom"] is True and spec["output"] == "thermal" and "sent" not in spec
    assert spec["labels"] == [["  From: The Testers", "12 Example Road", "Testville AB1 2CD"]] * 3
    assert job["description"] == "Label printer: “From: The Testers”: 3 labels"
    # Nothing to do with Christmas is marked as printed.
    assert conn.execute("SELECT COUNT(*) FROM mailing_recipients WHERE label_printed=1").fetchone()[0] == 0

    # "Change the text" brings the text back.
    page = html.unescape(client.get(f"/labels/custom?job={job['id']}").text)
    assert "From: The Testers\n12 Example Road" in page and 'value="3"' in page


def test_write_a_label_preview_then_print(client, conn, sent):
    import json
    _enable(client)
    r = client.post("/labels/custom", data={"text": "Fragile", "copies": "1", "output": "thermal",
                                            "action": "preview"})
    assert not sent and "🖨️ Print</button>" in r.text and "/preview/0.png" in r.text
    job = conn.execute("SELECT id, spec FROM label_jobs ORDER BY id DESC LIMIT 1").fetchone()
    assert json.loads(job["spec"])["sent"] is False
    assert client.get(f"/labels/job/{job['id']}/preview/0.png").headers["content-type"] == "image/png"
    r = client.post(f"/labels/job/{job['id']}/thermal")
    assert len(sent) == 1 and "Print again" in r.text
    assert "sent" not in json.loads(conn.execute("SELECT spec FROM label_jobs WHERE id=?", (job["id"],)).fetchone()[0])


def test_write_a_label_checks_its_input(client, conn, sent):
    import html
    n = lambda: conn.execute("SELECT COUNT(*) FROM label_jobs").fetchone()[0]
    before = n()
    for data, msg in (({"text": "  \n \n"}, "Type what to print"),
                      ({"text": "\n".join(f"line {i}" for i in range(9))}, "up to 8 lines"),
                      ({"text": "x" * 101}, "under 100 characters")):
        assert msg in html.unescape(client.post("/labels/custom", data=data).text)
    assert n() == before and not sent
    # Without the label printer it makes a sheet; copies are kept within bounds.
    r = client.post("/labels/custom", data={"text": "Hello", "copies": "9999", "output": "thermal", "start": "99"})
    import json
    spec = json.loads(conn.execute("SELECT spec FROM label_jobs ORDER BY id DESC LIMIT 1").fetchone()[0])
    assert spec["output"] == "sheet" and len(spec["labels"]) == 50 and 1 <= spec["start"] <= 14 and not sent
    assert "Change the text" in r.text
    # A job that isn't an own label doesn't fill the form.
    assert "Hello" not in client.get("/labels/custom?job=abc").text


def test_blank_lines_between_text_are_kept_on_labels():
    from reportlab.pdfgen import canvas
    from addressbook import labels, thermal
    assert labels.label_lines(["", " ", "Fragile", "", "  ", "This way up", "", None]) == ["Fragile", "", "", "This way up"]
    cfg = thermal.config({})
    def ink_rows(img):
        rows = [y for y in range(img.height) if img.crop((0, y, img.width, y + 1)).histogram()[0]]
        return rows[0], rows[-1]
    tight = ink_rows(thermal.render(["Fragile", "This way up"], cfg))
    spaced = ink_rows(thermal.render(["Fragile", "", "This way up"], cfg))
    assert spaced[1] - spaced[0] > tight[1] - tight[0]

    ys = []
    real = canvas.Canvas.drawString
    canvas.Canvas.drawString = lambda self, x, y, text, *a, **k: (ys.append((text, y)), real(self, x, y, text, *a, **k))[1]
    try:
        labels.render([["Fragile", "", "This way up"]])
    finally:
        canvas.Canvas.drawString = real
    drawn = dict(ys)
    gap = drawn["Fragile"] - drawn["This way up"]
    ys.clear()
    canvas.Canvas.drawString = lambda self, x, y, text, *a, **k: (ys.append((text, y)), real(self, x, y, text, *a, **k))[1]
    try:
        labels.render([["Fragile", "This way up"]])
    finally:
        canvas.Canvas.drawString = real
    drawn = dict(ys)
    assert gap > drawn["Fragile"] - drawn["This way up"]


def test_write_a_label_keeps_blank_lines(client, conn, sent):
    import json
    _enable(client)
    client.post("/labels/custom", data={"text": "\r\nFragile\r\n\r\nThis way up\r\n\r\n", "copies": "1",
                                        "output": "thermal", "action": "print"})
    spec = json.loads(conn.execute("SELECT spec FROM label_jobs ORDER BY id DESC LIMIT 1").fetchone()[0])
    assert spec["labels"] == [["Fragile", "", "This way up"]]


def _upright_widths(font, text):
    """Widths, in dots, of the strokes in `text` along a row a little above the baseline."""
    from PIL import Image, ImageDraw
    img = Image.new("1", (1200, 200), 1)
    ImageDraw.Draw(img).text((20, 120), text, font=font, fill=0, anchor="ls")
    y = 120 - max(3, round(font.size * 0.2))
    widths, n = [], 0
    for x in range(img.width):
        if img.getpixel((x, y)) == 0:
            n += 1
        elif n:
            widths.append(n)
            n = 0
    return widths


@pytest.mark.parametrize("dpi", [203, 300])
def test_sans_serif_strokes_are_all_the_same_number_of_dots(dpi):
    """Uneven strokes (2, 3 and 4 dots mixed) make the text look lumpy on a label printer."""
    from addressbook import thermal
    cfg = {**_cfg(), "dpi": dpi}
    pt = thermal.MIN_PT
    while pt <= thermal.MAX_PT:  # every size the text can shrink to
        font = thermal._font(thermal._px(pt, dpi, cfg["font_scale"]), cfg["font_file"])
        widths = _upright_widths(font, "lihnmTHIFr")
        assert len(widths) == 15 and len(set(widths)) == 1, (pt, widths)
        pt += 0.5


def test_lines_of_text_are_drawn_on_whole_dots(monkeypatch):
    from PIL import ImageDraw
    from addressbook import thermal
    seen = []
    real = ImageDraw.ImageDraw.text
    monkeypatch.setattr(ImageDraw.ImageDraw, "text",
                        lambda self, xy, *a, **k: (seen.append(xy), real(self, xy, *a, **k))[1])
    for lines in (["One"], ["One", "Two"], ["One", "Two", "Three", "Four", "Five"]):
        thermal.render(lines, _cfg(), corner="By hand")
    assert len(seen) == 11 and all(float(v).is_integer() for xy in seen for v in xy)
