FROM node:22-slim AS frontend-build

WORKDIR /app/frontend

COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./
RUN npm run build


FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    procps \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY alembic.ini /app/alembic.ini
COPY backend/requirements.txt /tmp/requirements.txt
# Upgrade pip first: the image's bundled pip 25.0.1 cannot parse the trishul
# packages' dev-extra metadata (packaging InvalidVersion: 'dev'); 26.x can.
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r /tmp/requirements.txt \
    && rm -f /tmp/requirements.txt

COPY backend/alembic /app/backend/alembic
COPY backend/app /app/backend/app
COPY backend/packages /app/backend/packages
COPY backend/mibs_bundled /app/backend/mibs_bundled
COPY --from=frontend-build /app/frontend/dist /app/frontend/dist

RUN groupadd --system --gid 10001 trishul \
    && useradd --system --uid 10001 --gid trishul --create-home --home-dir /home/trishul --shell /usr/sbin/nologin trishul \
    && mkdir -p /app/backend/data /home/trishul/.cache/trishul-smi/lark \
    && chown -R trishul:trishul /app/backend/data /home/trishul/.cache

WORKDIR /app/backend

ENV PORT=8000

EXPOSE 8000 1061/udp 1162/udp

USER trishul

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=5 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4)"]

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
