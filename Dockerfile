FROM python:3.13-slim@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534 AS runtime
RUN useradd --system --create-home --uid 10001 app
WORKDIR /app
COPY backend/requirements.txt backend/requirements.lock ./
RUN pip install --no-cache-dir --require-hashes --only-binary=:all: -r requirements.lock \
    && pip install --no-index --no-deps -r requirements.txt \
    && pip check
COPY --chown=app:app backend backend
FROM node:22-alpine@sha256:83d923b3c7447fd998cbada9d918d67f64efc7375a104f4ce681f0e8cd496400 AS dashboard
WORKDIR /ui
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/index.html frontend/tsconfig.json frontend/vite.config.ts ./
COPY frontend/src ./src
RUN npm run build -- --mode gateway

FROM runtime AS package
COPY --chown=app:app tests/fixtures/invoices.json tests/fixtures/answers.json tests/fixtures/responses.json tests/fixtures/
COPY --from=dashboard --chown=app:app /ui/dist ./dashboard
RUN install -d -m 700 -o app -g app /home/app/operator /home/app/python /home/app/node
USER app
EXPOSE 8000
CMD ["uvicorn", "backend.package_app:app", "--host", "0.0.0.0", "--port", "8000"]

# Preserve the default test and local simulator image for existing Compose users.
FROM runtime AS development
COPY --chown=app:app agents/client.py agents/client.py
COPY --chown=app:app tests tests
USER app
CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
