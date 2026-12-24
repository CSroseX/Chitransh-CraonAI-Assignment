# Chitransh -CraonAI- Assignment
FROM python:3.13-slim
COPY --from=mwader/static-ffmpeg:9.1-1 /ffmpeg /ffprobe /usr/local/bin/
COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /usr/local/bin/uv

WORKDIR /srv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never \
    PATH="/srv/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONPATH=/srv

COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev

COPY app ./app
COPY scripts ./scripts

RUN useradd --create-home app && mkdir /data && chown app /data
USER app

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
