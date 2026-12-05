from datetime import date

from addressbook import labels, posting
from addressbook.textutil import (country_region, destination_countries, find_postcode, greeting_names,
                                  is_uk_postcode, parse_members, suggest_label_names)

ROYAL_MAIL_SAMPLE = """
<html><body><h1>Get ready for Christmas 2026</h1>
<h2>Last Posting Dates for inland services (Christmas 2026)</h2>
<table><tr><td>Friday 18 December</td><td>2nd Class, 2nd Class Signed For</td></tr>
<tr><td>Monday 21 December</td><td>1st Class, 1st Class Signed For, Royal Mail Tracked 24®</td></tr>
<tr><td>Wednesday 23 December</td><td>Special Delivery Guaranteed®</td></tr></table>
<h3>Europe</h3><table><tr><th>Destination</th><th>Recommended last posting date</th></tr>
<tr><td>Europe</td><td>Friday 11 December</td></tr>
<tr><td>Belgium, France, Germany, Ireland, Netherlands, Spain, Switzerland</td><td>Tuesday 15 December</td></tr></table>
<h3>Rest of World</h3><table><tr><td>USA &amp; Canada</td><td>Saturday 12 December</td></tr>
<tr><td>Australia</td><td>Wednesday 2nd December</td></tr></table>
<table><tr><td></td><td>Last posting date from the UK</td><td>Last arrival at BFPO</td></tr>
<tr><td>Operations</td><td>17 November</td><td>24 November</td></tr></table>
</body></html>
"""


def test_parse_royal_mail():
    rows = {(k, key): d for k, key, _, d in posting.parse_royal_mail(ROYAL_MAIL_SAMPLE, 2026)}
    assert rows[("inland", "2nd")] == "2026-12-18"
    assert rows[("inland", "1st")] == "2026-12-21"
    assert rows[("international", "USA & Canada")] == "2026-12-12"
    assert rows[("international", "Australia")] == "2026-12-02"
    assert not any("Operations" in key for _, key in rows)


def test_parse_royal_mail_wrong_year():
    import pytest
    with pytest.raises(ValueError):
        posting.parse_royal_mail(ROYAL_MAIL_SAMPLE, 2027)


def test_deadline_matching():
    rows = posting.parse_royal_mail(ROYAL_MAIL_SAMPLE, 2026)
    dates = [{"kind": k, "key": key, "label": label, "date": d} for k, key, label, d in rows]
    assert posting.deadline_for(dates, "", "2nd")["date"] == "2026-12-18"
    assert posting.deadline_for(dates, "United States of America")["date"] == "2026-12-12"
    assert posting.deadline_for(dates, "France")["date"] == "2026-12-15"
    assert posting.deadline_for(dates, "Austria")["date"] == "2026-12-11"  # falls back to Europe
    assert posting.deadline_for(dates, "Japan") is None


def test_post_by_skips_sundays_and_holidays():
    # Birthday Tuesday 29 Dec 2026; 3 delivery days, 28 Dec is a bank holiday, 27 Dec a Sunday
    d = posting.subtract_delivery_days(date(2026, 12, 29), 3, {"2026-12-25", "2026-12-28"})
    assert d == date(2026, 12, 23)


def test_postcodes():
    assert is_uk_postcode("sw1a 1aa") and is_uk_postcode("BN1  1AA") and not is_uk_postcode("12345")
    assert find_postcode("Anytown TT1 1AA") == ("TT1 1AA", "Anytown")


def test_countries():
    assert country_region("") == "uk" and country_region("England") == "uk"
    assert country_region("Holland") == "europe" and country_region("USA") == "world"
    assert destination_countries("USA & Canada") == {"United States", "Canada"}


def test_parse_members():
    members, issues = parse_members("Tom, Ann, Walter (d), Kath(erine), Lucy (Dog: Biscuit), Paul + wife", "Example")
    names = {m["first_name"]: m for m in members}
    assert names["Walter"]["status"] == "deceased"
    assert names["Kath"]["notes"] == "Full name: Katherine"
    assert names["Biscuit"]["kind"] == "pet"
    assert any("wife" in i for i in issues)
    assert greeting_names(members) == "Tom, Ann, Kath, Lucy, Paul & Biscuit 🐕"


def test_suggest_label_names():
    from addressbook.textutil import envelope_names_unknown, missing_titles

    def P(i, first, title="", surname="Bloggs"):
        return {"id": i, "kind": "person", "first_name": first, "surname": surname, "title": title, "status": "current"}
    assert suggest_label_names("Bloggs", [P(1, "Jo", "Mrs")]) == ["Mrs J Bloggs", "Mrs Jo Bloggs", "Jo Bloggs"]
    # A couple: the formal versions come first
    assert suggest_label_names("Bloggs", [P(1, "Ted", "Mr"), P(2, "Jo", "Mrs")])[:3] == [
        "Mr & Mrs T Bloggs", "Mr T & Mrs J Bloggs", "Ted & Jo Bloggs"]
    # Titles missing: borrowed from the envelope name ("Mr & Mrs T…" means Ted is the Mr)
    assert suggest_label_names("Bloggs", [P(1, "Jo"), P(2, "Ted")], "Mr & Mrs T Bloggs")[0] == "Mr T & Mrs J Bloggs"
    # A recorded couple with a child: they're on the envelope, with family options
    out = suggest_label_names("Bloggs", [P(3, "Kit"), P(1, "Ted", "Mr"), P(2, "Jo", "Mrs")], "", {1, 2})
    assert out[0] == "Mr & Mrs T Bloggs & family" and "The Bloggs Family" in out
    # Different surnames
    assert suggest_label_names("Platt", [P(1, "Hugo", "Mr", "Platt"), P(2, "Gwen", "Ms", "Lark")])[0] == \
        "Mr H Platt & Ms G Lark"
    # No titles at all: say which people need one
    assert [p["first_name"] for p in missing_titles([P(1, "Ted"), P(2, "Jo")], "Ted & Jo Bloggs")] == ["Ted", "Jo"]
    # Envelope names people who aren't listed (imported parents, children listed)
    assert envelope_names_unknown("Mr & Mrs P Bloggs", [P(1, "Kit"), P(2, "Rory")])
    assert not envelope_names_unknown("Mr & Mrs T Bloggs", [P(1, "Ted"), P(2, "Jo")])


def test_label_fit_and_render():
    size, lines = labels.fit(["A very long name " * 3, "1 Road"], 87, 32)
    assert 7 <= size <= 12
    pdf = labels.render([["Mr X", "1 Road", "Town", "AB1 2DE"]] * 20, start=10)
    assert pdf.startswith(b"%PDF") and pdf.count(b"/Type /Page\n") + pdf.count(b"/Type /Page ") >= 1


def test_posting_check_stops_once_found(tmp_path):
    from addressbook.db import connect, init_db, set_setting
    conn = connect(str(tmp_path / "t.db"))
    init_db(conn)
    assert posting.should_fetch(conn, date(2026, 10, 1))
    assert not posting.should_fetch(conn, date(2026, 8, 31))
    set_setting(conn, "posting_dates_last_check", "2026-10-01T09:00:00+00:00")
    assert not posting.should_fetch(conn, date(2026, 10, 3))   # weekly
    assert posting.should_fetch(conn, date(2026, 10, 8))
    posting.store_dates(conn, 2026, [("inland", "2nd", "2nd Class", "2026-12-18")], "royalmail")
    assert not posting.should_fetch(conn, date(2026, 10, 20))  # found: stop for the year
    assert posting.should_fetch(conn, date(2027, 9, 1))        # next year starts again


def test_european_postcode_prefix_and_country_alias():
    from addressbook.importers.excel import _parse_address
    addr, issues = _parse_address(["Villa Rose", "2 Rue Haute", "L-1234 Testville", "G.D. DE LUXEMBOURG"],
                                  "", "", "", "")
    assert addr["country"] == "Luxembourg" and addr["town"] == "L-1234 Testville" and not issues
    addr, issues = _parse_address(["Hauptstr. 5", "D-10115 Berlin"], "", "", "", "")
    assert addr["country"] == "Germany" and not issues


def test_several_markers_in_one_bracket():
    members, issues = parse_members("Ann, Rex (dog, d)", "Example")
    rex = [m for m in members if m["first_name"] == "Rex"][0]
    assert rex["kind"] == "pet" and rex["status"] == "deceased" and not issues


def test_gift_amount_kept_as_note_without_flag():
    members, issues = parse_members("Pat (£20 xmas, £20 birthday)", "Example")
    assert members[0]["notes"] == "£20 xmas, £20 birthday" and not issues


def test_editing_family_clears_its_warnings():
    from addressbook.importers.excel import apply_edits
    row = {"label_name": "Mrs A Example", "surname": "Example", "members_text": "Ann, Bob (in brackets)",
           "issues": ["No postcode", "'(Bob)' was in brackets"], "member_issues": ["'(Bob)' was in brackets"]}
    out = apply_edits(row, None, "Ann, Bob (d)")
    assert out["issues"] == ["No postcode"]


def test_age_in_year_estimates_birth_year():
    members, issues = parse_members("Lyn, Mike, Sam (11 in 2018), Jo (7 in 2018)", "Example")
    by_name = {m["first_name"]: m for m in members}
    assert by_name["Sam"]["bday_year"] == 2007 and by_name["Jo"]["bday_year"] == 2011
    assert by_name["Sam"]["notes"] == "Age 11 in 2018; born about 2007"
    assert not issues
    # editing the family list in the preview keeps the estimate
    from addressbook.textutil import format_members
    again, issues = parse_members(format_members(members, "Example"), "Example")
    assert {m["first_name"]: m.get("bday_year") for m in again}["Sam"] == 2007 and not issues


def test_split_one_line_addresses():
    from addressbook.addresses import split_one_line as s, last_lines

    def short(text):
        return {k: v for k, v in s(text).items() if v}

    assert short("Flat 2, 10 High St, Headingley, Leeds LS6 3AA, United Kingdom") == {
        "line1": "Flat 2", "line2": "10 High St", "line3": "Headingley", "town": "Leeds", "postcode": "LS6 3AA"}
    assert short("1 Church Lane, Fakenham, Norfolk NR21 0AA, UK") == {
        "line1": "1 Church Lane", "town": "Fakenham", "county": "Norfolk", "postcode": "NR21 0AA"}
    assert short("301 Front St W, Toronto, ON M5V 2T6, Canada")["county"] == "ON"
    assert short("Bennelong Point, Sydney NSW 2000, Australia")["town"] == "Sydney"
    assert short("Rue des Champs 12, 8117 Bridel, Luxembourg") == {
        "line1": "Rue des Champs 12", "town": "Bridel", "postcode": "8117", "country": "Luxembourg"}
    assert short("12 Rue des Champs, L-8117 Bridel")["country"] == "Luxembourg"
    assert short("Dam 1, 1012 JS Amsterdam, Netherlands")["postcode"] == "1012 JS"
    assert short("1 Grafton Street, Dublin 2, D02 X285, Ireland") == {
        "line1": "1 Grafton Street", "town": "Dublin 2", "postcode": "D02 X285", "country": "Ireland"}
    assert short("5 Queen St, Auckland 1010, New Zealand")["postcode"] == "1010"
    assert short("10 High St\nLeeds\nLS6 3AA") == {"line1": "10 High St", "town": "Leeds", "postcode": "LS6 3AA"}
    assert last_lines({"town": "Bridel", "postcode": "L-8117", "country": "Luxembourg"}) == ["L-8117 Bridel", ""]
    assert last_lines({"town": "Leeds", "county": "W Yorks", "postcode": "LS6 3AA"}, include_county=False) == [
        "Leeds", "", "LS6 3AA"]


def test_name_matching():
    from addressbook import matching
    parents = {"id": 1, "label_name": "Mr & Mrs P Jones", "display_name": "Jones", "surname": "Jones",
               "members": []}
    own = {"id": 2, "label_name": "Fred & Tess Jones", "display_name": "Fred & Tess", "surname": "Jones",
           "members": []}
    other = {"id": 3, "label_name": "Hugo Platt & Gwen Lark", "display_name": "", "surname": "Platt",
             "members": []}
    fred = {"id": 10, "kind": "person", "status": "current", "first_name": "Frederick", "surname": "Jones",
           "bday_year": None}
    parents["members"] = [fred]
    found = matching.elsewhere(fred, parents, [parents, own, other])
    assert [(c["household"]["id"], c["how"]) for c in found] == [(2, "name")]
    names = matching.household_names(other)
    assert {"platt", "lark"} <= names["surnames"] and {"hugo", "gwen"} <= names["firsts"]
    gwen = {"id": 11, "kind": "person", "status": "current", "first_name": "Gwen", "surname": "Lark"}
    assert matching.named_on(names, gwen, {"surname": "Lark"}) == "name"


def test_age_text():
    from datetime import date
    from addressbook.web import age_text
    today = date(2026, 12, 1)
    assert age_text({"bday_day": 5, "bday_month": 6, "bday_year": 1996}, today) == "30"
    assert age_text({"bday_day": 25, "bday_month": 12, "bday_year": 1996}, today) == "29"
    assert age_text({"bday_year": 2007, "notes": "Age 11 in 2018; born about 2007"}, today) == "about 19"
    assert age_text({"bday_day": 1, "bday_month": 1, "bday_year": 2007, "notes": "born about 2007"}, today) == "about 19"
    assert age_text({"bday_day": 5, "bday_month": 6, "bday_year": 1940, "status": "deceased"}, today) == ""
    assert age_text({"bday_day": 5, "bday_month": 6}, today) == ""


def test_royal_mail_label_tidying():
    assert posting.clean_label("Royal Mail Tracked 48®†") == "Royal Mail Tracked 48"
    assert posting._is_parcelforce("express48 express48large") and not posting._is_parcelforce("Special Delivery")


def test_requirements_are_pinned_and_match_what_is_installed():
    """The image Home Assistant builds must match the one the tests ran against (0.2.1)."""
    import importlib.metadata as md
    import os
    import re
    path = os.path.join(os.path.dirname(__file__), "..", "address_book", "requirements.txt")
    pins = {}
    for line in open(path, encoding="utf-8"):
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        m = re.fullmatch(r"([A-Za-z0-9_.\-]+)==([A-Za-z0-9_.\-]+)", line)
        assert m, f"not pinned exactly: {line}"
        pins[m.group(1)] = m.group(2)
    for name in ("fastapi", "starlette", "opentelemetry-api", "pydantic", "pillow", "uvicorn"):
        assert any(k.lower().replace("_", "-") == name for k in pins), f"{name} isn't pinned"
    wrong = {name: (want, md.version(name)) for name, want in pins.items() if md.version(name) != want}
    assert not wrong, f"installed versions differ from requirements.txt (pinned, installed): {wrong}"


def test_label_font_and_text_size_choices():
    from reportlab.pdfgen import canvas
    from addressbook import labels, thermal
    from addressbook.db import DEFAULT_SETTINGS
    short = ["Mr A Test", "1 Road", "Town", "AB1 2CD"]
    # Medium (the default) is a notch below the old size; long addresses still shrink to fit.
    assert labels.size_choice(DEFAULT_SETTINGS)["sheet"] == 11.0
    assert labels.fit(short, 87, 32, max_size=11.0)[0] == 11.0
    assert labels.fit(short, 87, 32, max_size=12.0)[0] == 12.0
    assert labels.fit(["X" * 80], 87, 32, max_size=11.0)[0] < 11.0
    assert labels.font_choice({"label_font": "nope"})["pdf"] == "Helvetica"
    assert labels.size_choice({"label_text_size": "huge"})["name"] == "Medium"

    fonts = []
    real = canvas.Canvas.setFont
    canvas.Canvas.setFont = lambda self, name, size, *a, **k: (fonts.append((name, size)), real(self, name, size, *a, **k))[1]
    try:
        assert labels.render([short], corners=["By hand"],
                             settings={"label_font": "serif", "label_text_size": "small"}).startswith(b"%PDF")
    finally:
        canvas.Canvas.setFont = real
    assert ("Times-Bold", labels.CORNER_SIZE) in fonts and ("Times-Roman", 10.0) in fonts

    # The label printer uses the same letter shapes, from fonts ReportLab ships.
    base = dict(DEFAULT_SETTINGS)
    sans = thermal.render(short, thermal.config(base))
    mono = thermal.render(short, thermal.config(base | {"thermal_font": "mono"}))
    assert sans.size == mono.size and sans.tobytes() != mono.tobytes()
    # The label printer has its own choices: the sheet settings don't change it.
    assert thermal.render(short, thermal.config(base | {"label_font": "mono"})).tobytes() == sans.tobytes()
    assert thermal.config(base | {"thermal_font": "<x>", "thermal_text_size": "9"})["font"] == "sans"
    big = thermal.render(["Mr A Test"], thermal.config(base | {"thermal_text_size": "large"}))
    small = thermal.render(["Mr A Test"], thermal.config(base | {"thermal_text_size": "small"}))
    assert big.histogram()[0] > small.histogram()[0]  # more black ink at the larger size
    assert thermal._font(20, "../../etc/passwd").getname()  # only names inside ReportLab's font folder


def test_label_font_settings_are_saved_and_checked(client, conn):
    from addressbook.db import get_settings
    client.post("/settings", data={"section": "labels", "label_layout": "avery_j8163", "label_offset_x": "0",
                                   "label_offset_y": "0", "label_font": "mono", "label_text_size": "small"})
    s = get_settings(conn)
    assert (s["label_font"], s["label_text_size"]) == ("mono", "small")
    client.post("/settings", data={"section": "labels", "label_layout": "avery_j8163", "label_offset_x": "0",
                                   "label_offset_y": "0", "label_font": "<b>", "label_text_size": "99"})
    s = get_settings(conn)
    assert (s["label_font"], s["label_text_size"]) == ("mono", "small")
    page = client.get("/settings").text
    assert 'value="mono" checked' in page and 'value="small" checked' in page and "font-sample" in page
    assert client.get("/labels/test.pdf").content.startswith(b"%PDF")
    # The label printer's font and size are set in its own section, separately from the sheets'.
    client.post("/settings", data={"section": "thermal", "thermal_transport": "usb", "thermal_font": "serif",
                                   "thermal_text_size": "large"})
    s = get_settings(conn)
    assert (s["thermal_font"], s["thermal_text_size"]) == ("serif", "large")
    assert (s["label_font"], s["label_text_size"]) == ("mono", "small")
    client.post("/settings", data={"section": "thermal", "thermal_font": "x", "thermal_text_size": "y"})
    s = get_settings(conn)
    assert (s["thermal_font"], s["thermal_text_size"]) == ("serif", "large")
    page = client.get("/settings").text
    assert 'name="thermal_font" value="serif" checked' in page and 'name="thermal_text_size" value="large" checked' in page
    assert 'name="label_font" value="mono" checked' in page
    assert "before 0." not in page and "next version" not in page
