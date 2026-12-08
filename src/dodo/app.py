"""HTTP-сервис доставки отчётов Apache Superset 6.1."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, File, Form, Query, Request, UploadFile
from fastapi.responses import JSONResponse

from . import delivery, store
from .config import load_settings
from .convert import csv_to_xlsx
from .delivery import STATUS_FAILED
from .transports import build_senders

logger = logging.getLogger("dodo")

RETRY_AFTER_SECONDS = 30


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = load_settings()
    app.state.settings = settings
    app.state.store = store.Store(settings.db_path, settings.delivery_log)
    app.state.email_sender, app.state.bitrix_sender = build_senders(settings)
    yield


app = FastAPI(title="dodo report delivery", lifespan=lifespan)


@app.get("/health")
async def health(request: Request) -> dict:
    settings = request.app.state.settings
    return {
        "status": "ok",
        "transport": settings.transport,
        "reports": sorted(settings.reports),
    }


@app.get("/deliveries")
async def deliveries(
    request: Request,
    report: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=2000),
) -> JSONResponse:
    entries = request.app.state.store.history(report, limit)
    return JSONResponse({"count": len(entries), "entries": entries})


@app.post("/webhook", summary="Приём CSV-отчёта от Superset")
async def webhook(
    request: Request,
    name: str | None = Form(None, description="Имя отчёта из Superset (по нему выбирается рассылка)"),
    files: list[UploadFile] | None = File(None, description="Вложение; при нескольких полях ожидается одно"),
    header: str | None = Form(None, description="Метаданные JSON-строкой; для маршрутизации не нужны"),
    text: str | None = Form(None, description="Доп. поле Superset, не используется"),
    description: str | None = Form(None, description="Доп. поле Superset, не используется"),
    url: str | None = Form(None, description="Доп. поле Superset, не используется"),
) -> JSONResponse:
    settings = request.app.state.settings
    report_name = (name or "").strip()
    if not report_name or not files:
        return JSONResponse(
            {"status": "bad_request", "error": "name and files are required"},
            status_code=400,
        )

    if len(files) != 1:
        return JSONResponse(
            {
                "status": "bad_request",
                "error": "exactly one file is expected",
                "files": len(files),
            },
            status_code=400,
        )

    csv_bytes = await files[0].read()
    if not csv_bytes:
        return JSONResponse({"status": "bad_request", "error": "empty file"}, status_code=400)

    if report_name not in settings.reports:
        logger.warning("unknown report: %r", report_name)
        return JSONResponse(
            {"status": "ignored", "report": report_name, "reason": "unknown report"}
        )

    try:
        xlsx = csv_to_xlsx(csv_bytes)
    except ValueError as error:
        return JSONResponse({"status": "bad_request", "error": str(error)}, status_code=400)

    key = store.report_key(report_name, csv_bytes)
    state, cached = request.app.state.store.claim(key, report_name)

    if state == store.STATUS_DONE:
        retried = await _retry_failed(request, report_name, key, cached, xlsx)
        if retried is not None:
            return retried
        payload = {**cached, "duplicate": True}
        payload.pop("retried", None)
        return JSONResponse(payload)

    if state == store.STATUS_IN_PROGRESS:
        retried = await _retry_failed(request, report_name, key, cached, xlsx)
        if retried is not None:
            return retried
        return JSONResponse(
            {
                "status": "in_progress",
                "report": report_name,
                "duplicate": True,
                "reason": "another request is processing this report",
            },
            status_code=429,
            headers={"Retry-After": str(RETRY_AFTER_SECONDS)},
        )

    return await _run(request, report_name, key, xlsx)


async def _run(
    request: Request,
    report_name: str,
    key: str,
    xlsx: bytes,
    only: set[tuple[str, str]] | None = None,
    base: dict | None = None,
) -> JSONResponse:
    deliver = delivery.deliver(
        request.app.state.settings,
        report_name,
        ("report.xlsx", xlsx),
        request.app.state.email_sender,
        request.app.state.bitrix_sender,
        only=only,
    )
    try:
        results = await deliver
    except Exception:
        request.app.state.store.release(key)
        logger.exception("failed to deliver report %r", report_name)
        return JSONResponse({"status": "error", "report": report_name}, status_code=500)

    if base is None:
        payload = {
            "status": "processed",
            "report": report_name,
            "duplicate": False,
            "summary": delivery.summarize(results),
            "deliveries": delivery.serialize(results),
        }
    else:
        merged = delivery.merge_results(base.get("deliveries", []), results)
        payload = {
            **base,
            "status": "processed",
            "duplicate": True,
            "retried": True,
            "summary": delivery.summarize(merged),
            "deliveries": merged,
        }
    request.app.state.store.finish(key, payload)
    for item in delivery.serialize(results):
        request.app.state.store.log(report_name, key, item)
    return JSONResponse(payload)


async def _retry_failed(
    request: Request, report_name: str, key: str, cached: dict | None, xlsx: bytes
) -> JSONResponse | None:
    """Повторить только упавшие каналы, если по ключу есть частичный результат."""
    attempt = _failed_pairs(cached)
    if not attempt or not request.app.state.store.reclaim(key):
        return None
    logger.info("report %r retried %s", report_name, sorted(attempt))
    return await _run(request, report_name, key, xlsx, only=attempt, base=cached)


def _failed_pairs(cached: dict | None) -> set[tuple[str, str]]:
    if not cached:
        return set()
    return {
        (item["employee"], item["channel"])
        for item in cached.get("deliveries", [])
        if item["status"] == STATUS_FAILED
    }


def run() -> None:
    import uvicorn

    settings = load_settings()
    uvicorn.run(app, host=settings.host, port=settings.port)
