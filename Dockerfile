FROM python:3.12-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 libgomp1 && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --create-home worker && mkdir samples state && chown worker samples state
COPY app.py engine.py invoice_layout.py receipt_layout.py verify.py fixtures.py index.html policies.json results.json real_results.json business_results.json extended_results.json ./
ENV DOCUFLOW_DB=/app/state/documents.db PYTHONDONTWRITEBYTECODE=1
USER worker
EXPOSE 8876
CMD ["python","-m","uvicorn","app:app","--host","0.0.0.0","--port","8876"]
