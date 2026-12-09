FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

COPY app/ ./app/
COPY tests/ ./tests/

RUN mkdir -p /tmp/prometheus-multiprocess

EXPOSE 8000

CMD ["python", "-m", "app.start"]
