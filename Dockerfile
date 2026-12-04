FROM python:3.12-slim-bookworm AS base
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl \
    && install -d /usr/share/postgresql-common/pgdg \
    && curl -fsSL https://www.postgresql.org/media/keys/ACCC4CF8.asc -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc \
    && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt bookworm-pgdg main" > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends postgresql-client-18 \
    && rm -rf /var/lib/apt/lists/*
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATA_DIR=/app/data
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && groupadd --gid 10001 shelf-life \
    && useradd --uid 10001 --gid shelf-life --create-home shelf-life \
    && mkdir /app/data && chown shelf-life:shelf-life /app/data

FROM base AS browser-base
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/playwright
COPY requirements-browser.txt .
RUN pip install --no-cache-dir -r requirements-browser.txt \
    && python -m playwright install --with-deps --only-shell chromium

FROM base AS runtime
COPY *.py schema.sql index.html ./
COPY migrations ./migrations
COPY static ./static
COPY tests ./tests
USER shelf-life
EXPOSE 4317
CMD ["sh", "-c", "python migrate_sqlite.py && exec python app.py --host 0.0.0.0"]

FROM browser-base AS browser-tests
COPY --from=runtime /app /app
CMD ["python", "-B", "tests/browser_checks.py"]
