# Build the embedded engine in a separate stage for the local MCP image.
FROM rust:1-bookworm AS rust
FROM python:3.12-bookworm AS builder
COPY --from=rust /usr/local/cargo /usr/local/cargo
COPY --from=rust /usr/local/rustup /usr/local/rustup
ENV CARGO_HOME=/usr/local/cargo RUSTUP_HOME=/usr/local/rustup PATH=/usr/local/cargo/bin:$PATH
WORKDIR /src
COPY pyproject.toml setup.cfg README.md LICENSE MANIFEST.in ./
COPY native ./native
COPY third_party/cognee ./third_party/cognee
COPY atmem ./atmem
RUN python -m pip wheel --no-deps -w /wheel .

FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    ATMEM_HOME=/data \
    ATMEM_DB=/data/memories.db
RUN --mount=type=bind,from=builder,source=/wheel,target=/wheel python -m pip install /wheel/*.whl

WORKDIR /data
VOLUME ["/data"]
ENTRYPOINT ["atmem", "mcp"]
