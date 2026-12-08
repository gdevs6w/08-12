# Заглушки доставки отчётов

Модули для локального запуска [тестового задания](../docs/internship-report-delivery.md). Каждый вызов имитирует задержку в 100 мс, дописывает одну строку JSONL и синхронизирует файл с диском перед возвратом результата. Сетевых запросов и установки библиотек для запуска заглушек не требуется.

| Среда | Почта | POST на вебхук |
| --- | --- | --- |
| [Python 3.10+](python/delivery_mock.py) | `SMTP.send_message` в стиле `smtplib`, `await send(...)` в стиле `aiosmtplib` | `post(...)` в стиле `requests`, `await AsyncClient.post(...)` в стиле `httpx` |
| [Node.js 20+](javascript/delivery-mock.mjs) | `await createTransport().sendMail(...)` в стиле Nodemailer | `await fetch(url, { method: 'POST', ... })` |
| [Go 1.20+](go/delivery_mock.go) | `SendMail` с сигнатурой `net/smtp.SendMail` | `Post` с сигнатурой `net/http.Post` |

Для Node.js оба интерфейса используют промисы. TypeScript импортирует тот же `.mjs` и подхватывает [декларации типов](javascript/delivery-mock.d.mts). В Go оба вызова можно запускать в горутинах.

## Настройки и результаты

- `DELIVERY_MOCK_LOG` задаёт путь к журналу. По умолчанию используется `delivery-mock.jsonl` в рабочей директории. Указанная директория должна существовать.
- `DELIVERY_MOCK_FAIL=email` имитирует SMTP 451, оставляя вебхук доступным. `DELIVERY_MOCK_FAIL=webhook` имитирует HTTP 503 с `error` и `error_description`. При пустом значении оба канала возвращают успех.
- При успехе вебхук возвращает HTTP 200 с `result.file.id` и `result.messageId`, как в задании. Журнал содержит только время UTC, канал и исход. `accepted` означает, что вызов принят заглушкой. Ошибка записи журнала передаётся вызывающему коду.

```jsonl
{"timestamp":"2026-12-01T09:00:00Z","channel":"email","outcome":"failed"}
{"timestamp":"2026-12-01T09:00:00Z","channel":"webhook","outcome":"accepted"}
```

## Подключение к коду

В Python поместите `delivery_mock.py` рядом с кодом или добавьте его директорию в `PYTHONPATH`. В примере `message` — готовое письмо `EmailMessage`, `webhook_url` — URL вебхука, `payload` — словарь для `im.v2.File.upload`.

```python
from delivery_mock import AsyncClient, SMTP, post, send

with SMTP("smtp.example.test", 25) as smtp:
    smtp.send_message(message)
response = post(webhook_url, json=payload)
response.raise_for_status()

async def deliver_async(message, webhook_url, payload):
    await send(message, hostname="smtp.example.test")
    async with AsyncClient() as client:
        response = await client.post(webhook_url, json=payload)
        return response.raise_for_status().json()
```

Оба варианта Python имитируют сбой почты через `smtplib.SMTPDataError`. `raise_for_status()` на заглушке вебхука выбрасывает `delivery_mock.WebhookHTTPError`.

В JavaScript и TypeScript используйте локальный импорт. В полях адресов можно передавать адреса вида `user1@example.test` строкой или массивом строк.

```js
import { createTransport, fetch } from './stubs/javascript/delivery-mock.mjs';

const transport = createTransport({ host: 'smtp.example.test' });
await transport.sendMail({ from: 'reports@example.test', to: 'user1@example.test', attachments });
const response = await fetch(webhookUrl, {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(payload),
});
```

В Go добавьте локальный модуль, подставив фактический путь к папке. `deliverymock.SendMail` и `deliverymock.Post` можно передать вместо функций стандартной библиотеки.

```bash
go mod edit -require=example.test/deliverymock@v0.0.0 -replace=example.test/deliverymock=./stubs/go
```

Заглушки подставляются на уровне кода приложения и имитируют ответы транспорта. Адресатов и содержимое XLSX можно проверить в тестах по аргументам вызовов. Локальные SMTP- и HTTP-приёмники позволяют проверить MIME-письмо и HTTP-запрос в том виде, в котором их отправляет сервис.

## Проверка

Из корня репозитория выполните команды для нужного языка. Каждый набор тестов проверяет штатный вызов, частичный отказ и ошибку записи журнала.

```bash
python3 -B -m unittest discover -s stubs/python -v
node stubs/javascript/delivery-mock.test.mjs
(cd stubs/go && go test ./...)
```
