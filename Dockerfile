FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN --mount=type=secret,id=ca if [ -f /run/secrets/ca ]; then export PIP_CERT=/run/secrets/ca; fi; pip install --no-cache-dir -r requirements.txt && pip check
COPY apps/ apps/
COPY config/ config/
COPY templates/ templates/
COPY manage.py .
RUN chmod -R a+rX /app
USER 10001:10001
EXPOSE 8000
CMD ["gunicorn", "config.wsgi:application", "--bind=0.0.0.0:8000", "--workers=2", "--threads=4", "--timeout=90", "--worker-tmp-dir=/tmp", "--no-control-socket"]

FROM runtime AS development
COPY --chown=10001:10001 tests/ tests/
COPY --chown=10001:10001 pytest.ini .
ENV COVERAGE_FILE=/tmp/.coverage PYTEST_ADDOPTS="-o cache_dir=/tmp/pytest-cache"
