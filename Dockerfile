FROM node:22-bookworm-slim AS ui
WORKDIR /ui
# A backend-only checkout can omit the entire frontend directory.
RUN --mount=type=bind,target=/source \
    mkdir -p /out && \
    if [ -f /source/frontend/package.json ]; then \
        cp -R /source/frontend/. . && npm ci && npm run build && \
        test -s dist/index.html && cp -R dist/. /out/; \
    fi

FROM python:3.12-slim AS runtime
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/srv/backend \
    DEMO_MODE=false PORT=8000
WORKDIR /srv
COPY backend/runtime.txt backend/
RUN python -m pip install --no-cache-dir -r backend/runtime.txt
COPY backend/app backend/app
COPY backend/fixtures backend/fixtures
COPY migrations migrations
COPY alembic.ini .
COPY --from=ui /out/ /srv/static/
USER 10001:10001
EXPOSE 8000
CMD ["sh", "-c", "exec python -m uvicorn app.main:app --host 0.0.0.0 --port \"${PORT}\""]
