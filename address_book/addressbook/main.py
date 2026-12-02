"""FastAPI application for the Address Book add-on."""
from __future__ import annotations

import logging
import os
import threading
import time
from contextlib import asynccontextmanager
from datetime import date, datetime

from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles

from . import __version__, posting
from .db import connect, get_setting, init_db
from .routes_admin import router as admin_router
from .routes_christmas import router as christmas_router
from .routes_contacts import router as contacts_router
from .routes_relationships import router as relationships_router
from .routes_import import router as import_router
from .routes_labels import router as labels_router
from .web import BASE_DIR

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("addressbook")

# The Supervisor's ingress proxy connects from this address. Anything else is refused,
# unless ADDRESSBOOK_ALLOW_ALL is set (for local development).
INGRESS_IP = "172.30.32.2"


def _background_jobs(stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            conn = connect()
            try:
                today = date.today()
                if posting.should_fetch(conn, today):
                    log.info("Checking Royal Mail posting dates: %s", posting.fetch_posting_dates(conn))
                fetched = get_setting(conn, "bank_holidays_fetched") or ""
                try:
                    stale = not fetched or (datetime.now().date() - date.fromisoformat(fetched[:10])).days >= 30
                except ValueError:
                    stale = True
                if stale:
                    posting.fetch_bank_holidays(conn)
            finally:
                conn.close()
        except Exception:  # keep the loop alive whatever happens
            log.exception("Background job failed")
        stop.wait(6 * 3600)


@asynccontextmanager
async def lifespan(app: FastAPI):
    conn = connect()
    try:
        init_db(conn)
        posting.seed_bundled(conn)
    finally:
        conn.close()
    stop = threading.Event()
    if not os.environ.get("ADDRESSBOOK_NO_SCHEDULER"):
        threading.Thread(target=_background_jobs, args=(stop,), daemon=True).start()
    log.info("Address Book %s started", __version__)
    yield
    stop.set()


app = FastAPI(title="Address Book", version=__version__, lifespan=lifespan,
              docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def ingress_only(request: Request, call_next):
    if not os.environ.get("ADDRESSBOOK_ALLOW_ALL"):
        client = request.client.host if request.client else ""
        if client != INGRESS_IP:
            return PlainTextResponse("Open the Address Book from the Home Assistant sidebar.", status_code=403)
    response = await call_next(request)
    response.headers.setdefault("Cache-Control", "no-store")
    return response


app.mount("/static", StaticFiles(directory=os.path.join(BASE_DIR, "static")), name="static")
for r in (contacts_router, relationships_router, christmas_router, labels_router, import_router, admin_router):
    app.include_router(r)
