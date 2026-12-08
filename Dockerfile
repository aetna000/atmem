# AtMem memory MCP server (stdio). Used by MCP directories such as Glama.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    ATMEM_HOME=/data \
    ATMEM_DB=/data/memories.db

WORKDIR /src
COPY pyproject.toml README.md LICENSE MANIFEST.in ./
COPY atmem ./atmem
RUN pip install . && rm -rf /src

WORKDIR /data
VOLUME ["/data"]
ENTRYPOINT ["atmem", "mcp"]
