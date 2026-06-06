FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml .
COPY src/ src/
RUN pip install --no-cache-dir .

# Run as non-root per saits-security PSS restricted mandate
RUN useradd -u 10001 -r -s /bin/false sc-cp
USER 10001:10001

EXPOSE 8080
CMD ["uvicorn", "sc_control_plane.main:app", "--host", "0.0.0.0", "--port", "8080"]
