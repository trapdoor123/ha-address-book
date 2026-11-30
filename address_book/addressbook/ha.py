"""Talking to Home Assistant through the Supervisor API."""
from __future__ import annotations

import logging
import os

import httpx

log = logging.getLogger(__name__)
SUPERVISOR_URL = "http://supervisor/core/api"


def available() -> bool:
    return bool(os.environ.get("SUPERVISOR_TOKEN"))


def call_service(domain: str, service: str, data: dict) -> bool:
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        log.info("No SUPERVISOR_TOKEN; would call %s.%s %s", domain, service, data)
        return False
    try:
        r = httpx.post(f"{SUPERVISOR_URL}/services/{domain}/{service}", json=data,
                       headers={"Authorization": f"Bearer {token}"}, timeout=15)
        r.raise_for_status()
        return True
    except Exception as exc:  # pragma: no cover - network
        log.warning("Calling %s.%s failed: %s", domain, service, exc)
        return False


def notify(targets: list[str], title: str, message: str) -> None:
    """Send to each notify target, or to HA's notification panel if none are set."""
    sent = False
    for target in targets or []:
        target = target.removeprefix("notify.")
        sent = call_service("notify", target, {"title": title, "message": message}) or sent
    if not sent:
        call_service("persistent_notification", "create",
                     {"title": title, "message": message, "notification_id": "address_book"})
