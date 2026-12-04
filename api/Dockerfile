# syntax=docker/dockerfile:1
FROM python:3.12-slim
WORKDIR /srv
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PIP_DEFAULT_TIMEOUT=60 PIP_RETRIES=10
COPY api/requirements.txt .
# Optional extra CA (only for build machines behind a TLS-inspecting proxy; see docker-compose.override.example.yml)
# pip uses the classic TLS key exchange: the image's OpenSSL 3.5 sends a post-quantum handshake too large for one
# packet, which some networks drop (every pip download timed out in GitHub Codespaces). Build-time only.
RUN --mount=type=secret,id=extra_ca,required=false \
    if [ -f /run/secrets/extra_ca ]; then export PIP_CERT=/run/secrets/extra_ca; fi; \
    printf 'openssl_conf = d\n[d]\nssl_conf = s\n[s]\nsystem_default = t\n[t]\nGroups = X25519:P-256:P-384\n' > /tmp/pip-tls.cnf && \
    OPENSSL_CONF=/tmp/pip-tls.cnf pip install --no-cache-dir -r requirements.txt && \
    rm /tmp/pip-tls.cnf
COPY api/app ./app
COPY api/tests ./tests
COPY docs/mocks ./app/mocks
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --retries=5 CMD python -c "import urllib.request;urllib.request.urlopen('http://localhost:8000/health')"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
