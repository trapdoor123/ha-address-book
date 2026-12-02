"""Talking to Home Assistant through the Supervisor API."""
from __future__ import annotations

import logging
import os
import re

import httpx

log = logging.getLogger(__name__)
SUPERVISOR_URL = "http://supervisor/core/api"
_SLUG_RE = re.compile(r"^[a-z0-9_]+$")


def valid_service_name(name: str) -> bool:
    """Home Assistant service and domain names are lowercase letters, digits and underscores."""
    return bool(_SLUG_RE.fullmatch(name or ""))


def available() -> bool:
    return bool(os.environ.get("SUPERVISOR_TOKEN"))


def call_service(domain: str, service: str, data: dict) -> bool:
    if not (valid_service_name(domain) and valid_service_name(service)):
        log.warning("Refusing invalid Home Assistant service %r.%r", domain, service)
        return False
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
        target = (target or "").strip().removeprefix("notify.")
        if not valid_service_name(target):
            log.warning("Ignoring invalid notify target %r", target)
            continue
        sent = call_service("notify", target, {"title": title, "message": message}) or sent
    if not sent:
        call_service("persistent_notification", "create",
                     {"title": title, "message": message, "notification_id": "address_book"})
