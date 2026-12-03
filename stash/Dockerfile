FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src/ ./src/

# Pre-create watch subdirectories so the volume mount inherits them
RUN mkdir -p /app/incoming/processed /app/incoming/failed

CMD ["python", "-m", "src.main"]
