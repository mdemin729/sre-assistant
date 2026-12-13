FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY main.py .
COPY static ./static
# Unbuffered output: log lines reach Cloud Logging immediately.
ENV PYTHONUNBUFFERED=1
CMD ["python", "main.py"]
