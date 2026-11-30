import io
import os
import sys

import openpyxl
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "address_book"))
os.environ["ADDRESSBOOK_ALLOW_ALL"] = "1"
os.environ["ADDRESSBOOK_NO_SCHEDULER"] = "1"

USER = {"X-Remote-User-Id": "abc", "X-Remote-User-Name": "sam", "X-Remote-User-Display-Name": "Sam"}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    from fastapi.testclient import TestClient
    from addressbook.main import app
    with TestClient(app) as c:
        c.headers.update(USER)
        yield c


@pytest.fixture()
def conn(client):
    from addressbook.db import connect
    c = connect()
    yield c
    c.close()


def sample_xlsx() -> bytes:
    """A small made-up sheet with the same quirks as a real-world address list."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Title", "Initial", "LastName", "Add1", "Add2", "Add3", "Add4", "PostCode", "Country",
               "SendXmasCard?", "XmasCardTransport", "Sent 2021", "Rcvd 2021", "Recvd 2016", "Sent 2016",
               "Notes"])
    ws.append(["Mr & Mrs", "J", "Bloggs", "1 High Street", "Testville", "AB1 2DE", None, None, None,
               True, "Post", 1, 1, None, 1, "Joe, Jo, Rex (Dog: Rex2), Bert (d)"])
    ws.append(["Mrs", "A", "Smith", "2 Low Road", "Sometown", "Somecounty", None, "zz9 9zz", None,
               True, "Hand", 1, None, None, None, "Anne"])
    ws.append(["Ms", "K", "Jones", None, None, None, None, None, None, False, None, None, 1, None, None,
               "Kate"])
    ws.append(["Mr", "B", "Yank", "10 Main Street", "Springfield IL 62704", None, None, None,
               "United States of America", True, "Post", None, None, None, None, "Bob, Paul + wife"])
    ws.append(["Dr", "C", "Doe", "3 Sea View", "Brighton", "East Sussex", "BN1  1AA", None, None,
               True, None, None, None, None, None, "Chris, Sam (Samantha)"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def import_sample(client):
    """Run the whole Excel import through the web UI with the suggested mapping."""
    import re
    r = client.post("/import/excel", files={"file": ("list.xlsx", sample_xlsx())})
    sid = re.search(r"/import/excel/(\d+)/map", str(r.url)).group(1)
    form = {"sheet": "Sheet", "header_row": "0"}
    for name, opts in re.findall(r'name="(col_\d+)"[^>]*>(.*?)</select>', r.text, re.S):
        form[name] = re.search(r'value="(\w+)" selected', opts).group(1)
    r = client.post(f"/import/excel/{sid}/map", data=form)
    assert r.status_code == 200
    r = client.post(f"/import/excel/{sid}/commit", data={})
    assert r.status_code == 200
    return r
