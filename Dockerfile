# The base image is pinned by digest. Dependabot proposes updates; a person reviews them.
ARG BASE_IMAGE=python:3.12.16-slim-trixie@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

FROM ${BASE_IMAGE} AS build
WORKDIR /build
COPY requirements.txt .
# Hash-checked wheels only, so no package runs its own install code.
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir --disable-pip-version-check \
       --require-hashes --only-binary :all: -r requirements.txt
COPY src/payments /opt/app/payments

FROM ${BASE_IMAGE}
ARG APP_VERSION=0.0.0-dev
ARG APP_COMMIT=unknown
ENV APP_VERSION=${APP_VERSION} \
    APP_COMMIT=${APP_COMMIT} \
    HOST=0.0.0.0 \
    PORT=8080 \
    PATH=/opt/venv/bin:$PATH \
    PYTHONPATH=/opt/app \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
COPY --from=build /opt/venv /opt/venv
COPY --from=build /opt/app /opt/app
# Numeric, so Kubernetes can confirm that it is not root. The app writes nothing to disk.
USER 10001:10001
EXPOSE 8080
ENTRYPOINT ["python", "-m", "payments"]
