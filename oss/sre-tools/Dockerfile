FROM python:3.12-slim
WORKDIR /app
# mcp: the official Model Context Protocol SDK; psycopg: PostgreSQL driver.
RUN pip install --no-cache-dir "mcp>=2,<3" "psycopg[binary]>=3.2"
COPY server.py .
ENV PYTHONUNBUFFERED=1
CMD ["python", "server.py"]
