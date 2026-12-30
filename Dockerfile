# The base image is pinned by digest. Dependabot proposes updates; a person reviews them.
ARG BASE_IMAGE=python:3.12.16-alpine3.25@sha256:3ed2b2d6f92e4b4fce1ae0ea0e6759f05799626387ec288962e947565ab7d3dc

FROM ${BASE_IMAGE} AS build
WORKDIR /build
COPY requirements.txt .
# Hash-checked wheels only, so no package runs its own install code.
RUN python -m venv --without-pip /opt/venv \
    && pip --python /opt/venv/bin/python install --no-cache-dir --disable-pip-version-check \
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
# Install fixed packages that are newer than the base image, and remove pip, which a running
# service does not need. The published digest records the exact result.
RUN apk upgrade --no-cache && pip uninstall --yes --quiet --root-user-action ignore pip
COPY --from=build /opt/venv /opt/venv
COPY --from=build /opt/app /opt/app
# Numeric, so Kubernetes can confirm that it is not root. The app writes nothing to disk.
USER 10001:10001
EXPOSE 8080
ENTRYPOINT ["python", "-m", "payments"]
