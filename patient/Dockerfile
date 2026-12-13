# A single file and no dependencies, so the image is just Python plus main.py.
FROM python:3.12-slim
WORKDIR /app
COPY main.py .
# Unbuffered output: log lines reach Cloud Logging immediately.
ENV PYTHONUNBUFFERED=1
CMD ["python", "main.py"]
