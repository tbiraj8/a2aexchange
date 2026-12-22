FROM python:3.13-slim
RUN pip install --no-cache-dir httpx==0.28.1
WORKDIR /client
COPY client.py .
CMD ["python", "-u", "client.py"]
