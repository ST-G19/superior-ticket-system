FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN groupadd --system --gid 1000 app \
    && useradd --system --uid 1000 --gid app --home-dir /app --shell /usr/sbin/nologin app

COPY requirements.prod.txt .
RUN python -m pip install --no-cache-dir -r requirements.prod.txt

COPY --chown=app:app manage.py ./
COPY --chown=app:app superior superior
COPY --chown=app:app tickets tickets
COPY --chown=app:app static static
COPY --chown=app:app locale locale
COPY --chown=app:app templates templates

RUN SUPERIOR_DEBUG=0 \
    SUPERIOR_SECRET_KEY=build-only-collectstatic-key \
    python manage.py collectstatic --noinput \
    && chown -R app:app /app/staticfiles

USER app

EXPOSE 8000

CMD ["sh", "-c", "exec gunicorn superior.wsgi:application --bind \"${GUNICORN_BIND:-0.0.0.0:${APP_PORT:-8000}}\" --workers \"${GUNICORN_WORKERS:-2}\" --threads \"${GUNICORN_THREADS:-2}\" --timeout \"${GUNICORN_TIMEOUT:-60}\" --log-level \"${GUNICORN_LOG_LEVEL:-info}\" --access-logfile - --error-logfile -"]
