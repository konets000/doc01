FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app/src

WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src
COPY database ./database

RUN pip install --no-cache-dir .

EXPOSE 8000

CMD ["sh", "-c", "python -m autotrade.migrate && exec uvicorn autotrade.main:app --host ${API_HOST:-0.0.0.0} --port ${API_PORT:-8000}"]
