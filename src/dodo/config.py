"""Настройки сервиса и правила рассылки.

Правила и контакты лежат в TOML (CONFIG_PATH). Переменные окружения задают
транспорт, учётные данные SMTP и URL вебхука Bitrix24.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

CHANNEL_EMAIL = "email"
CHANNEL_BITRIX = "bitrix"


@dataclass(frozen=True)
class Employee:
    key: str
    name: str
    email: str | None = None
    bitrix_id: str | None = None

    def supports(self, channel: str) -> bool:
        return bool(self.email if channel == CHANNEL_EMAIL else self.bitrix_id)


@dataclass(frozen=True)
class ReportRule:
    name: str
    recipients: tuple[str, ...]
    channels: tuple[str, ...]


@dataclass
class Settings:
    transport: str = "mock"
    host: str = "0.0.0.0"
    port: int = 8000
    db_path: Path = Path("var/dodo.sqlite3")
    delivery_log: Path = Path("var/deliveries.jsonl")
    mock_stubs_dir: Path = Path("internship-report-delivery/stubs/python")
    smtp_host: str = "localhost"
    smtp_port: int = 25
    smtp_from: str = "reports@example.test"
    smtp_user: str = ""
    smtp_password: str = ""
    bitrix_webhook_url: str = ""
    employees: dict[str, Employee] = field(default_factory=dict)
    reports: dict[str, ReportRule] = field(default_factory=dict)


def _load_rules(path: Path) -> tuple[dict[str, Employee], dict[str, ReportRule]]:
    with path.open("rb") as handle:
        raw = tomllib.load(handle)
    employees = {
        key: Employee(key, value.get("name", key), value.get("email"), value.get("bitrix_id"))
        for key, value in raw.get("employees", {}).items()
    }
    reports = {
        name: ReportRule(
            name,
            tuple(rule["recipients"]),
            tuple(rule.get("channels", (CHANNEL_EMAIL, CHANNEL_BITRIX))),
        )
        for name, rule in raw.get("reports", {}).items()
    }
    return employees, reports


def load_settings() -> Settings:
    load_dotenv()
    employees, reports = _load_rules(Path(os.getenv("CONFIG_PATH", "config/reports.toml")))
    return Settings(
        transport=os.getenv("TRANSPORT", "mock"),
        host=os.getenv("HOST", "0.0.0.0"),
        port=int(os.getenv("PORT", "8000")),
        db_path=Path(os.getenv("DB_PATH", "var/dodo.sqlite3")),
        delivery_log=Path(os.getenv("DELIVERY_LOG", "var/deliveries.jsonl")),
        mock_stubs_dir=Path(os.getenv("MOCK_STUBS_DIR", "internship-report-delivery/stubs/python")),
        smtp_host=os.getenv("SMTP_HOST", "localhost"),
        smtp_port=int(os.getenv("SMTP_PORT", "25")),
        smtp_from=os.getenv("SMTP_FROM", "reports@example.test"),
        smtp_user=os.getenv("SMTP_USER", ""),
        smtp_password=os.getenv("SMTP_PASSWORD", ""),
        bitrix_webhook_url=os.getenv("BITRIX_WEBHOOK_URL", ""),
        employees=employees,
        reports=reports,
    )
