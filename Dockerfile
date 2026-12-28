# Base from public.ecr.aws like Cycle Validation; same Python as the local .venv (3.12.15).
FROM public.ecr.aws/docker/library/python:3.12.15-slim-bookworm

WORKDIR /app

# Corporate certificates, like Cycle Validation: buildspec.yml copies the CodeBuild bundle
# into ingestion_v2/ca-certificates.crt before docker build.
COPY ca-certificates.crt /etc/ssl/certs/ca-certificates.crt
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DEBIAN_FRONTEND=noninteractive \
    SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt \
    REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt \
    UV_NO_CACHE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONPATH=/app/src \
    PATH="/app/.venv/bin:${PATH}"

# uv 0.13.1: the version used locally, it reads uv.lock (revision 5).
RUN pip install uv==0.13.1
COPY pyproject.toml uv.lock /app/
RUN uv sync --frozen --no-dev --no-install-project
COPY src/ /app/src/
COPY prompts/ /app/prompts/
# /app stays owned by root: the runtime user can read the code but not change it.
RUN useradd --uid 10001 --create-home ingestion

USER 10001
ENTRYPOINT ["python","-m","ingestion.cli"]
