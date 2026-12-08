"""Рассылка: получатели x каналы, конкурентно, с независимыми статусами."""

from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass

from .config import CHANNEL_BITRIX, CHANNEL_EMAIL, Employee, Settings
from .transports import BitrixSender, DeliveryError, EmailSender, redact

STATUS_ACCEPTED = "accepted"
STATUS_FAILED = "failed"
STATUS_SKIPPED = "skipped"


@dataclass
class DeliveryResult:
    employee: str
    channel: str
    status: str
    error: str | None = None


async def deliver(
    settings: Settings,
    report_name: str,
    attachment: tuple[str, bytes],
    email_sender: EmailSender,
    bitrix_sender: BitrixSender,
    only: set[tuple[str, str]] | None = None,
) -> list[DeliveryResult]:
    rule = settings.reports.get(report_name)
    if rule is None:
        return []
    tasks = []
    for key in rule.recipients:
        employee = settings.employees.get(key)
        if employee is None:
            tasks.append(
                asyncio.sleep(0, result=DeliveryResult(key, "any", STATUS_FAILED, "unknown"))
            )
            continue
        for channel in rule.channels:
            if only is None or (employee.name, channel) in only:
                args = (
                    settings,
                    email_sender,
                    bitrix_sender,
                    employee,
                    channel,
                    report_name,
                    attachment,
                )
                tasks.append(_dispatch(*args))
    return list(await asyncio.gather(*tasks))


async def _dispatch(
    settings: Settings,
    email_sender: EmailSender,
    bitrix_sender: BitrixSender,
    employee: Employee,
    channel: str,
    report_name: str,
    attachment: tuple[str, bytes],
) -> DeliveryResult:
    if not employee.supports(channel):
        return DeliveryResult(employee.name, channel, STATUS_SKIPPED, "no contact for channel")
    try:
        if channel == CHANNEL_EMAIL:
            await email_sender.send(
                employee.email,
                subject=report_name,
                body=f"Вложение: {report_name}",
                attachment=attachment,
            )
        elif channel == CHANNEL_BITRIX:
            await bitrix_sender.send(
                employee.bitrix_id,
                message=report_name,
                filename=attachment[0],
                content=attachment[1],
            )
        else:
            return DeliveryResult(employee.name, channel, STATUS_FAILED, "unknown channel")
    except DeliveryError as error:
        return DeliveryResult(employee.name, channel, STATUS_FAILED, redact(str(error), settings))
    except Exception as error:  # noqa: BLE001 - isolate a single channel failure
        message = redact(f"{type(error).__name__}: {error}", settings)
        return DeliveryResult(employee.name, channel, STATUS_FAILED, message)
    return DeliveryResult(employee.name, channel, STATUS_ACCEPTED)


def summarize(results: list[DeliveryResult] | list[dict]) -> dict[str, int]:
    summary = {STATUS_ACCEPTED: 0, STATUS_FAILED: 0, STATUS_SKIPPED: 0}
    for item in results:
        summary[item.status if isinstance(item, DeliveryResult) else item["status"]] += 1
    return summary


def serialize(results: list[DeliveryResult]) -> list[dict]:
    return [asdict(result) for result in results]


def merge_results(previous: list[dict], retried: list[DeliveryResult]) -> list[dict]:
    """Заменить в прежнем результате повторённые записи новыми."""
    replaced = {(item.employee, item.channel): item for item in retried}
    merged = []
    for item in previous:
        updated = replaced.pop((item["employee"], item["channel"]), None)
        merged.append(asdict(updated) if updated is not None else item)
    merged.extend(asdict(item) for item in replaced.values())
    return merged
