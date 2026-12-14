# Reisekosten – Image wird auf dem Server gebaut (tools/update.sh).
# Ziele: "pruefung" (mit Tests, für den Update-Lauf) und "app" (Betrieb, ohne Entwicklungswerkzeuge).
ARG PYTHON_IMAGE=python:3.12-slim-bookworm

FROM ${PYTHON_IMAGE} AS basis
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
RUN pip install --no-cache-dir "uv==0.11.32"
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./

FROM basis AS bau
COPY src ./src
RUN uv sync --locked --no-dev --no-editable

FROM basis AS pruefung
COPY src ./src
RUN uv sync --locked --no-editable
COPY tests ./tests
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin reisekosten
USER 10001
ENV PATH=/app/.venv/bin:$PATH
CMD ["pytest", "-q", "-p", "no:cacheprovider", "-m", "not repository"]

FROM ${PYTHON_IMAGE} AS app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PATH=/app/.venv/bin:$PATH \
    REISEKOSTEN_DATENVERZEICHNIS=/daten REISEKOSTEN_HOST=0.0.0.0 REISEKOSTEN_PORT=8000
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin reisekosten
COPY --from=bau /app/.venv /app/.venv
USER 10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import urllib.request,sys; urllib.request.urlopen('http://127.0.0.1:8000/reisekosten/gesundheit', timeout=4); sys.exit(0)"]
CMD ["python", "-m", "reisekosten"]
