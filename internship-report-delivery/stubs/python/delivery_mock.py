"""Local delivery doubles with interfaces inspired by SMTP, Requests and HTTPX."""

from __future__ import annotations

import asyncio
import json
import os
import smtplib
import time
from dataclasses import dataclass
from datetime import datetime, timezone

_DELAY_SECONDS = 0.1


def _record_attempt(channel: str) -> bool:
    failed = os.getenv("DELIVERY_MOCK_FAIL") == channel
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "channel": channel,
        "outcome": "failed" if failed else "accepted",
    }
    journal_path = os.getenv("DELIVERY_MOCK_LOG") or "delivery-mock.jsonl"
    with open(journal_path, "a", encoding="utf-8") as journal:
        journal.write(json.dumps(entry) + "\n")
        journal.flush()
        os.fsync(journal.fileno())
    return failed


def _attempt(channel: str) -> bool:
    time.sleep(_DELAY_SECONDS)
    return _record_attempt(channel)


async def _attempt_async(channel: str) -> bool:
    await asyncio.sleep(_DELAY_SECONDS)
    return await asyncio.to_thread(_record_attempt, channel)


class SMTP:
    """Context manager for the smtplib.SMTP.send_message workflow."""

    def __init__(self, host="", port=0, **_options):
        pass

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        pass

    def send_message(self, msg, from_addr=None, to_addrs=None, **_options) -> dict:
        if _attempt("email"):
            raise smtplib.SMTPDataError(451, b"Simulated SMTP failure")
        return {}


async def send(message, /, **_options) -> tuple[dict, str]:
    """Imitate aiosmtplib.send and return refused recipients and the SMTP reply."""
    if await _attempt_async("email"):
        raise smtplib.SMTPDataError(451, b"Simulated SMTP failure")
    return {}, "Message accepted by delivery mock"


class WebhookHTTPError(Exception):
    def __init__(self, response: WebhookResponse):
        self.response = response
        super().__init__(f"Simulated webhook returned HTTP {response.status_code}")


@dataclass(frozen=True)
class WebhookResponse:
    status_code: int

    def json(self) -> dict:
        if self.status_code == 503:
            return {
                "error": "MOCK_UNAVAILABLE",
                "error_description": "Simulated webhook failure",
            }
        return {"result": {"file": {"id": 501}, "messageId": 701}}

    def raise_for_status(self) -> WebhookResponse:
        if self.status_code >= 400:
            raise WebhookHTTPError(self)
        return self


def post(url, data=None, json=None, **_options) -> WebhookResponse:
    """Imitate a JSON POST using requests.post."""
    return WebhookResponse(503 if _attempt("webhook") else 200)


class AsyncClient:
    """Context manager for the httpx.AsyncClient.post workflow."""

    def __init__(self, **_options):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_value, traceback) -> None:
        pass

    async def post(self, url, *, json=None, **_options) -> WebhookResponse:
        return WebhookResponse(503 if await _attempt_async("webhook") else 200)
