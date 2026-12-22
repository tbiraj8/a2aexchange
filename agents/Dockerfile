FROM python:3.13-slim
RUN useradd --system --create-home --uid 10001 client && pip install --no-cache-dir httpx==0.28.1
WORKDIR /client
COPY --chown=client:client client.py .
USER client
CMD ["python", "-u", "client.py"]
