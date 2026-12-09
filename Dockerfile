FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS base
RUN useradd --create-home --uid 1000 depot-mcp
WORKDIR /app
RUN chown depot-mcp:depot-mcp /app
USER depot-mcp
ENV UV_LINK_MODE=copy
COPY --chown=depot-mcp:depot-mcp pyproject.toml uv.lock README.md LICENSE ./
COPY --chown=depot-mcp:depot-mcp src ./src
RUN uv sync --frozen --no-dev

FROM base AS test
COPY --chown=depot-mcp:depot-mcp tests ./tests
RUN uv sync --frozen
RUN uv run ruff check
RUN uv run ruff format --check
RUN uv run pytest -q
RUN uv run mypy

FROM base AS runtime
ENV MCP_HOST=0.0.0.0
EXPOSE 11437
CMD ["uv", "run", "--no-sync", "depot-mcp"]
