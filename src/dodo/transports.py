"""Транспорты доставки.
"""

from __future__ import annotations

import base64
import importlib.util
import smtplib
import sys
from email.message import EmailMessage
from pathlib import Path
from typing import Protocol
from urllib.parse import urlsplit

from .config import Settings

_STUBS: dict[Path, object] = {}
XLSX_SUBTYPE = "vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class DeliveryError(Exception):
    """Ошибка отправки по каналу с человекочитаемым пояснением."""


class EmailSender(Protocol):
    async def send(
        self, recipient: str, subject: str, body: str, attachment: tuple[str, bytes]
    ) -> None: ...


class BitrixSender(Protocol):
    async def send(self, dialog_id: str, message: str, filename: str, content: bytes) -> None: ...


def build_message(
    from_addr: str, recipient: str, subject: str, body: str, attachment: tuple[str, bytes]
) -> EmailMessage:
    filename, content = attachment
    message = EmailMessage()
    message["From"] = from_addr
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(body)
    message.add_attachment(content, maintype="application", subtype=XLSX_SUBTYPE, filename=filename)
    return message


def bitrix_payload(dialog_id: str, message: str, filename: str, content: bytes) -> dict:
    fields = {"name": filename, "message": message, "content": base64.b64encode(content).decode()}
    return {"dialogId": dialog_id, "fields": fields}


def bitrix_error(status: int, body: dict) -> DeliveryError:
    detail = body.get("error_description") or body.get("error") or str(body)[:200]
    return DeliveryError(f"Bitrix24 HTTP {status}: {detail}")


def redact(text: str, settings: Settings) -> str:
    """Убрать URL вебхука и его секрет из текста перед логом/ответом."""
    url = settings.bitrix_webhook_url
    if not url:
        return text
    segments = urlsplit(url).path.split("/")
    text = text.replace(url, "<bitrix-webhook>")
    if len(segments) >= 4 and segments[3]:
        text = text.replace(segments[3], "***")
    return text


def _stub(settings: Settings):
    module_path = settings.mock_stubs_dir / "delivery_mock.py"
    if module_path not in _STUBS:
        spec = importlib.util.spec_from_file_location("delivery_mock", module_path)
        if spec is None or spec.loader is None:
            raise DeliveryError(f"Delivery stub not found at {module_path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        _STUBS[module_path] = module
    return _STUBS[module_path]


class EmailChannel:
    def __init__(self, settings: Settings):
        self.settings = settings

    async def send(
        self, recipient: str, subject: str, body: str, attachment: tuple[str, bytes]
    ) -> None:
        settings = self.settings
        message = build_message(settings.smtp_from, recipient, subject, body, attachment)
        try:
            if settings.transport == "real":
                import aiosmtplib

                await aiosmtplib.send(
                    message,
                    hostname=settings.smtp_host,
                    port=settings.smtp_port,
                    username=settings.smtp_user or None,
                    password=settings.smtp_password or None,
                )
            else:
                await _stub(settings).send(
                    message, hostname=settings.smtp_host, port=settings.smtp_port
                )
        except smtplib.SMTPException as error:
            code = getattr(error, "smtp_code", "error")
            raise DeliveryError(f"SMTP {code}: {error}") from error
        except Exception as error:
            raise DeliveryError(f"SMTP: {type(error).__name__}: {error}") from error


class BitrixChannel:
    def __init__(self, settings: Settings):
        self.settings = settings

    async def send(self, dialog_id: str, message: str, filename: str, content: bytes) -> None:
        payload = bitrix_payload(dialog_id, message, filename, content)
        if self.settings.transport == "real":
            await self._send_real(payload)
        else:
            await self._send_mock(payload)

    async def _send_real(self, payload: dict) -> None:
        import httpx

        url = self.settings.bitrix_webhook_url
        if not url:
            raise DeliveryError("BITRIX_WEBHOOK_URL is not configured")
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                response = await client.post(url, json=payload)
        except httpx.HTTPError as error:
            raise DeliveryError(f"Bitrix24 transport: {type(error).__name__}") from error
        if response.status_code >= 400:
            try:
                body = response.json()
            except ValueError:
                body = {"error_description": response.text[:200]}
            raise bitrix_error(response.status_code, body)

    async def _send_mock(self, payload: dict) -> None:
        stub = _stub(self.settings)
        url = (
            self.settings.bitrix_webhook_url
            or "https://bitrix.example.test/rest/1/sample-secret/im.v2.File.upload"
        )
        async with stub.AsyncClient(timeout=5) as client:
            response = await client.post(url, json=payload)
        try:
            response.raise_for_status()
        except stub.WebhookHTTPError as error:
            raise bitrix_error(error.response.status_code, error.response.json()) from error


def build_senders(settings: Settings) -> tuple[EmailSender, BitrixSender]:
    return EmailChannel(settings), BitrixChannel(settings)
