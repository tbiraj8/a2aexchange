FROM python:3.13-slim
RUN useradd --system --create-home --uid 10001 app
WORKDIR /app
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY --chown=app:app backend backend
COPY --chown=app:app tests tests
USER app
CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
