FROM python:3.12-slim

WORKDIR /app

COPY pyproject.toml README.md ./
COPY app/ app/
RUN pip install --no-cache-dir .

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# Runs as root: the service chowns experiment directories in the users'
# homes (bind mount) and reads the deployment ssh key.
EXPOSE 8080

CMD ["python", "-m", "uvicorn", "app.main:app", \
     "--host", "0.0.0.0", \
     "--port", "8080", \
     "--proxy-headers", \
     "--forwarded-allow-ips", "*"]
