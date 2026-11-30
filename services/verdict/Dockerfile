# Verdict Engine (M11). Build context is the REPOSITORY ROOT because the image
# installs the shared contracts from libs/schemas:
#   docker build -f services/verdict/Dockerfile -t idea/verdict:<sha> .

FROM python:3.12-slim-bookworm AS builder
WORKDIR /build
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH" \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
COPY services/verdict/requirements-runtime.txt ./requirements-runtime.txt
RUN pip install -r requirements-runtime.txt
COPY libs/schemas /build/libs/schemas
RUN pip install /build/libs/schemas

FROM python:3.12-slim-bookworm
RUN groupadd --gid 10001 app \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin app
COPY --from=builder /opt/venv /opt/venv
WORKDIR /app
COPY services/verdict/app ./app
COPY services/verdict/config ./config
ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    VERDICT_CONFIG_PATH=/app/config/verdict-config.yaml
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=5s --retries=3 \
    CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2).status == 200 else 1)"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
