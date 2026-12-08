import json
import os
import smtplib
import tempfile
import time
import unittest
from email.message import EmailMessage
from pathlib import Path
from unittest.mock import patch

import delivery_mock

WEBHOOK_URL = "https://bitrix.example.test/rest/1/sample-secret/im.v2.File.upload"
PAYLOAD = {"dialogId": "101", "fields": {"content": "c2FtcGxlIHJlcG9ydA=="}}


class DeliveryMockTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(temporary_directory.cleanup)
        self.journal = Path(temporary_directory.name) / "delivery.jsonl"
        environment = patch.dict(
            os.environ, DELIVERY_MOCK_LOG=str(self.journal), DELIVERY_MOCK_FAIL=""
        )
        environment.start()
        self.addCleanup(environment.stop)
        self.message = EmailMessage()
        self.message["From"] = "reports@example.test"
        self.message["To"] = "user1@example.test"
        self.message.set_content("sample report")

    def assert_journal(self, *expected):
        entries = [json.loads(line) for line in self.journal.read_text().splitlines()]
        for entry in entries:
            self.assertEqual(set(entry), {"timestamp", "channel", "outcome"})
        self.assertEqual(
            [(entry["channel"], entry["outcome"]) for entry in entries], list(expected)
        )

    def test_sync_smtp_waits_and_records_acceptance(self):
        started = time.monotonic()
        with delivery_mock.SMTP("smtp.example.test", 25) as smtp:
            self.assertEqual(smtp.send_message(self.message), {})
        self.assertGreaterEqual(time.monotonic() - started, 0.09)
        self.assert_journal(("email", "accepted"))

    def test_sync_post_returns_bitrix_result_and_safe_journal(self):
        response = delivery_mock.post(WEBHOOK_URL, json=PAYLOAD, timeout=1)
        response.raise_for_status()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["result"]["file"]["id"], 501)
        self.assert_journal(("webhook", "accepted"))

    async def test_async_smtp_returns_smtp_reply(self):
        refused, reply = await delivery_mock.send(
            self.message, hostname="smtp.example.test"
        )
        self.assertEqual(refused, {})
        self.assertTrue(reply)
        self.assert_journal(("email", "accepted"))

    async def test_async_smtp_failure_allows_an_async_webhook(self):
        with patch.dict(os.environ, DELIVERY_MOCK_FAIL="email"):
            with self.assertRaises(smtplib.SMTPDataError) as failure:
                await delivery_mock.send(self.message)
            self.assertEqual(failure.exception.smtp_code, 451)
            async with delivery_mock.AsyncClient(timeout=1) as client:
                response = await client.post(WEBHOOK_URL, json=PAYLOAD)
            self.assertEqual(response.json()["result"]["messageId"], 701)
        self.assert_journal(("email", "failed"), ("webhook", "accepted"))

    def test_sync_smtp_failure_returns_a_temporary_smtp_error(self):
        with (
            patch.dict(os.environ, DELIVERY_MOCK_FAIL="email"),
            delivery_mock.SMTP() as smtp,
            self.assertRaises(smtplib.SMTPDataError) as failure,
        ):
            smtp.send_message(self.message)
        self.assertEqual(failure.exception.smtp_code, 451)
        self.assert_journal(("email", "failed"))

    async def test_async_webhook_failure_returns_503(self):
        with patch.dict(os.environ, DELIVERY_MOCK_FAIL="webhook"):
            async with delivery_mock.AsyncClient() as client:
                response = await client.post(WEBHOOK_URL, json=PAYLOAD)
        self.assertEqual(response.status_code, 503)
        self.assertIn("error_description", response.json())
        with self.assertRaises(delivery_mock.WebhookHTTPError):
            response.raise_for_status()
        self.assert_journal(("webhook", "failed"))

    def test_journal_failure_surfaces_to_caller(self):
        with (
            patch.dict(os.environ, DELIVERY_MOCK_LOG=str(self.journal / "missing")),
            self.assertRaises(OSError),
        ):
            delivery_mock.post(WEBHOOK_URL, json=PAYLOAD)
