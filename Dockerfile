FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.12.7 /uv /bin/uv
WORKDIR /srv
# uv's own Python: Debian's comes with a SQLite that can, rarely, damage a store in WAL mode (app/store.py).
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_PREFERENCE=only-managed UV_PYTHON_INSTALL_DIR=/opt/python UV_PYTHON=3.12
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY . .
ENV PATH="/srv/.venv/bin:$PATH"
RUN python -c "from app import store; assert store.wal_is_safe()"
# The live service looks for injury news by itself; compose.yaml turns it off for a dev copy.
ENV NEWS_CHECK=true
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
