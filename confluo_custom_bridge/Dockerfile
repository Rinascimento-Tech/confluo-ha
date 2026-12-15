ARG BUILD_FROM=python:3.13-slim
FROM ${BUILD_FROM}

ARG CONFLUO_REF=main
WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends git \
    && git clone --depth=1 --branch "${CONFLUO_REF}" --filter=blob:none --sparse https://github.com/Rinascimento-Tech/confluo.git /tmp/confluo \
    && git -C /tmp/confluo sparse-checkout set backend/custom-bridge \
    && cp -r /tmp/confluo/backend/custom-bridge/* /app/ \
    && rm -rf /tmp/confluo \
    && pip install --no-cache-dir -r /app/requirements.txt \
    && apt-get purge -y git && apt-get autoremove -y && rm -rf /var/lib/apt/lists/*

COPY bootstrap.py /usr/local/bin/confluo-custom-bridge-bootstrap.py
RUN chmod +x /usr/local/bin/confluo-custom-bridge-bootstrap.py

ENTRYPOINT ["python3", "/usr/local/bin/confluo-custom-bridge-bootstrap.py"]
