# One image for the API (default command), the worker and the migrations.
# Pinned by digest, so every build starts from the same files. To update: docs/DEVELOPMENT.md,
# "When a security scan fails".
FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

# LANGSMITH_TRACING: LangChain can send prompts to LangSmith, a cloud service. Never do that here.
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 LANGSMITH_TRACING=false
WORKDIR /app
RUN useradd --uid 10001 --create-home appuser

COPY requirements.txt .
# pip isn't needed to run the app, and it is often what a scan complains about.
RUN pip install --no-cache-dir -r requirements.txt && pip uninstall --yes pip

COPY alembic.ini .
COPY migrations ./migrations
COPY app ./app

# Uploaded files. A new Compose volume copies this owner; Kubernetes sets it with fsGroup.
RUN install --directory --owner=10001 --group=10001 --mode=750 storage

# A number, so Kubernetes can check that it isn't root. Only /tmp and storage have to be writable.
USER 10001
EXPOSE 8000
CMD ["uvicorn", "--factory", "app.main:create_app", "--host", "0.0.0.0", "--port", "8000"]
