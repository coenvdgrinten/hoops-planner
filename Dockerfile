FROM python:3.13-slim

# Install uv
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /usr/local/bin/

# Install system dependencies for WeasyPrint
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpango-1.0-0 \
    libpangocairo-1.0-0 \
    libcairo2 \
    libgdk-pixbuf-2.0-0 \
    libffi-dev \
    libssl-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Dependency manifests first, so the slow `uv sync` layer is cached across
# source-only changes. README.md is required because the project is built as
# a package (hatchling).
COPY pyproject.toml uv.lock manage.py README.md ./

# Install third-party deps WITHOUT the project itself. This layer depends only
# on pyproject.toml/uv.lock, so build caches (CI: GHA cache) reuse it whenever
# those files are unchanged — even when src/ changes.
RUN uv sync --frozen --no-install-project

# Now copy the source and install the project package on top. Fast: all deps
# are already present, this only builds/installs the local package.
COPY src/ src/
RUN uv sync --frozen

# Create media directory (assets are copied separately if needed)
RUN mkdir -p /app/media

# Set Python path
ENV PYTHONPATH=/app/src

# Copy and make entrypoint executable
COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

# Create media directory and copy assets
RUN mkdir -p /app/media/assets
COPY media/assets/ /app/media/assets/

EXPOSE 8000

ENTRYPOINT ["/entrypoint.sh"]
CMD ["uv", "run", "manage.py", "runserver", "0.0.0.0:8000"]
