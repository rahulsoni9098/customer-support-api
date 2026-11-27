FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HTTP_BIND_HOST=0.0.0.0

WORKDIR /app

# Cache package installation until requirements change.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

RUN groupadd --gid 10001 app \
    && useradd --uid 10001 --gid app --no-create-home app \
    && mkdir -p /app/data /app/.pytest_cache \
    && chown app:app /app/data /app/.pytest_cache \
    && chmod 700 /app/data

COPY openapi.yaml pytest.ini ./
COPY src/ ./src/
COPY scripts/ ./scripts/
COPY mcp/ ./mcp/
COPY fixtures/ ./fixtures/
COPY tests/ ./tests/
COPY postman/ ./postman/

USER app

EXPOSE 8000 8001

CMD ["python", "-m", "src.run"]
