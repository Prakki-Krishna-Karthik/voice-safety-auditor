FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app/src
WORKDIR /app
COPY requirements-production.txt requirements-production.txt
COPY requirements-onnx.txt requirements-onnx.txt
RUN pip install --no-cache-dir -r requirements-production.txt -r requirements-onnx.txt
COPY src src
COPY data data
COPY migrations migrations
COPY alembic.ini .
COPY dashboard dashboard
COPY create_demo_data.py create_demo_data.py
COPY benchmark-results benchmark-results
RUN useradd --create-home --uid 10001 voiceguard && mkdir -p /app/dashboard-data && chown -R voiceguard:voiceguard /app
USER voiceguard
EXPOSE 8000
CMD ["uvicorn", "voiceguard_api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
