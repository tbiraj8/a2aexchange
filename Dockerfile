FROM python:3.13-slim
WORKDIR /app
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend backend
COPY agents/client.py agents/client.py
COPY tests tests
CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
