# The bot as an image: docker run -e API_ID -e API_HASH -e BOT_TOKEN -v ydtb-data:/srv/ydtb/data ghcr.io/romamo/ydtb
FROM ghcr.io/astral-sh/uv:0.12.5-python3.14-trixie-slim AS build
# uv fetches the pinned pytubefix commit with git, and compiles tgcrypto, which ships no wheel for Python 3.14
RUN apt-get update && apt-get install -y --no-install-recommends git gcc libc6-dev && rm -rf /var/lib/apt/lists/*
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=0
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev --no-editable

# The same Python at the same path as the build stage, so the copied virtual environment runs as is
FROM python:3.14-slim-trixie
COPY --from=build /app/.venv /app/.venv
RUN useradd --create-home ydtb && mkdir -p /srv/ydtb/data && chown -R ydtb:ydtb /srv/ydtb
USER ydtb
# The Pyrogram session, users' YouTube tokens and the videos being sent live in data/ under the working directory
WORKDIR /srv/ydtb
VOLUME /srv/ydtb/data
ENV PATH=/app/.venv/bin:$PATH
ENTRYPOINT ["ydtb"]
