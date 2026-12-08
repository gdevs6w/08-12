FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.12.15 /uv /uvx /bin/

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    TRANSPORT=mock \
    CONFIG_PATH=config/reports.toml \
    DB_PATH=/data/dodo.sqlite3 \
    DELIVERY_LOG=/data/deliveries.jsonl \
    MOCK_STUBS_DIR=/app/stubs/python

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src ./src
COPY config ./config
COPY scripts ./scripts
COPY internship-report-delivery/stubs/python ./stubs/python
RUN uv sync --frozen --no-dev

RUN mkdir -p /data
VOLUME ["/data"]
EXPOSE 8000

CMD ["uv", "run", "--frozen", "--no-dev", "dodo"]
