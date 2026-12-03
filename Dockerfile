FROM python:3.12-slim

WORKDIR /app

# LICENSE and NOTICE: AGPL, the license goes with every copy of the image
# (and the license-files of pyproject.toml)
COPY pyproject.toml README.md LICENSE NOTICE ./
COPY app/ app/
RUN pip install --no-cache-dir .

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# No USER here: the deployment sets the uid the gateways write as over NFS
# (uid 1000 on the sites, see docker-compose.yml).
EXPOSE 8080

CMD ["python", "-m", "uvicorn", "app.main:app", \
     "--host", "0.0.0.0", \
     "--port", "8080", \
     "--proxy-headers", \
     "--forwarded-allow-ips", "*"]
