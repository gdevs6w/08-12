"""Демонстрация: штатная рассылка и сценарий частичного отказа.

Запускает сервис in-process (TestClient) с заглушками доставки, шлёт два
отчёта и печатает ответы плюс журнал диагностики.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fastapi.testclient import TestClient

from dodo.app import app

CSV = 'Точка,Выручка,Комментарий\n"Точка, север",12500.50,"Повторный заказ"\nЮг,9800.00,\n'
CSV_BYTES = CSV.encode("utf-8")


def _post(client, name, csv_bytes=CSV_BYTES):
    response = client.post(
        "/webhook",
        data={"name": name, "header": '{"notification_format":"CSV"}'},
        files={"files": ("report.csv", csv_bytes, "text/csv")},
    )
    print(f"\nPOST /webhook name={name!r} -> HTTP {response.status_code}")
    print(json.dumps(response.json(), ensure_ascii=False, indent=2))
    return response


def _stubs_dir() -> Path:
    candidates = []
    if os.getenv("MOCK_STUBS_DIR"):
        candidates.append(Path(os.environ["MOCK_STUBS_DIR"]))
    candidates += [
        ROOT / "internship-report-delivery" / "stubs" / "python",
        ROOT / "stubs" / "python",
    ]
    for candidate in candidates:
        if (candidate / "delivery_mock.py").exists():
            return candidate
    raise SystemExit("delivery_mock.py not found; set MOCK_STUBS_DIR")


def main() -> None:
    workdir = Path(tempfile.mkdtemp(prefix="dodo-demo-"))
    defaults = {
        "TRANSPORT": "mock",
        "CONFIG_PATH": str(ROOT / "config" / "reports.toml"),
        "MOCK_STUBS_DIR": str(_stubs_dir()),
        "BITRIX_WEBHOOK_URL": "https://bitrix.example.test/rest/1/sample-secret/im.v2.File.upload",
    }
    for key, value in defaults.items():
        os.environ.setdefault(key, value)
    # Демо всегда пишет состояние в свой temp-каталог, чтобы повторный запуск
    # не считал отчёты дублями из прошлого прогона.
    os.environ.update(
        DB_PATH=str(workdir / "dodo.sqlite3"),
        DELIVERY_LOG=str(workdir / "deliveries.jsonl"),
        DELIVERY_MOCK_LOG=str(workdir / "delivery-mock.jsonl"),
        DELIVERY_MOCK_FAIL="",
    )

    print("=" * 70)
    print("Сценарий 1: штатная рассылка «Отчёт 1»")
    print("=" * 70)
    with TestClient(app) as client:
        _post(client, "Отчёт 1")

    print("=" * 70)
    print("Сценарий 2: почта недоступна (SMTP 451), Bitrix24 работает — «Отчёт 3»")
    print("=" * 70)
    os.environ["DELIVERY_MOCK_FAIL"] = "email"
    with TestClient(app) as client:
        _post(client, "Отчёт 3")

        print("\nGET /deliveries?report=Отчёт 3")
        log = client.get("/deliveries", params={"report": "Отчёт 3"}).json()
        print(json.dumps(log, ensure_ascii=False, indent=2))

        print("=" * 70)
        print("Сценарий 3: почта восстановлена, повтор запроса добирает упавшие каналы")
        print("=" * 70)
        os.environ["DELIVERY_MOCK_FAIL"] = ""
        _post(client, "Отчёт 3")

        print("\nПовтор без изменений: дубль, без новых отправок")
        _post(client, "Отчёт 3")

    print(f"\nРабочая директория демо: {workdir}")


if __name__ == "__main__":
    main()
