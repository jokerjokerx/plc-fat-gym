# syntax=docker/dockerfile:1.7

FROM python:3.12-slim AS runtime

ARG IRONPLC_VERSION=0.241.0
ARG IRONPLC_SHA256=7339d862d137def67c401647236cd4417557ee8c19f0891f5ce7faaab33c6449
ARG UV_VERSION=0.12.3

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PLC_FAT_GYM_IRONPLC_DIR=/opt/ironplc \
    PATH="/opt/ironplc:/usr/local/bin:${PATH}"

# IronPLC v0.241.0 ships a Linux x86_64 (musl) release archive. Fail early on
# other architectures instead of producing an image that cannot execute it.
RUN set -eux; \
    arch="$(dpkg --print-architecture)"; \
    if [ "$arch" != "amd64" ]; then \
        echo "PLC-FAT-Gym V0.1.0 requires linux/amd64 (current: ${arch})" >&2; \
        exit 1; \
    fi

RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends ca-certificates curl; \
    rm -rf /var/lib/apt/lists/*

# Install the pinned official IronPLC release, verify its published SHA-256,
# and keep all four binaries plus compatibility libraries under /opt/ironplc.
RUN set -eux; \
    archive="ironplcc-x86_64-linux-musl.tar.gz"; \
    curl -fsSL -o "/tmp/${archive}" \
        "https://github.com/ironplc/ironplc/releases/download/v${IRONPLC_VERSION}/${archive}"; \
    echo "${IRONPLC_SHA256}  /tmp/${archive}" | sha256sum -c -; \
    mkdir -p /opt/ironplc; \
    tar -xzf "/tmp/${archive}" -C /opt/ironplc; \
    chmod 0755 \
        /opt/ironplc/ironplcc \
        /opt/ironplc/ironplcvm \
        /opt/ironplc/ironplcmcp \
        /opt/ironplc/ironplcvmd; \
    rm -f "/tmp/${archive}"; \
    /opt/ironplc/ironplcc version

RUN pip install --no-cache-dir "uv==${UV_VERSION}"

RUN set -eux; \
    groupadd --system --gid 10001 app; \
    useradd --system --uid 10001 --gid app --home-dir /home/app --create-home --shell /usr/sbin/nologin app; \
    mkdir -p /app /app/artifacts; \
    chown -R app:app /app

WORKDIR /app

# Copy only project inputs needed for an editable-free runtime install; never
# copy local toolchains, virtualenvs, test caches, or runtime artifacts.
COPY --chown=app:app pyproject.toml uv.lock README.md README.zh-CN.md LICENSE ./
COPY --chown=app:app src ./src
COPY --chown=app:app scenarios ./scenarios
COPY --chown=app:app schemas ./schemas
COPY --chown=app:app examples ./examples
COPY --chown=app:app docs ./docs

USER app
ENV PATH="/app/.venv/bin:${PATH}"

RUN uv sync --frozen --no-dev --python 3.12

ENTRYPOINT ["plc-fat-gym"]
CMD ["--help"]

HEALTHCHECK --interval=30s --timeout=10s --start-period=10s --retries=3 \
    CMD plc-fat-gym scenarios >/dev/null || exit 1
