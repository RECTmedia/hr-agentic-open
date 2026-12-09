# The dummy CV portal over Streamable HTTP. Set MCP_BEARER_TOKEN (32+ URL-safe characters) and PUBLIC_HOST.
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv
WORKDIR /app
RUN uv pip install --system --no-cache "mcp>=1.26,<2" uvicorn
COPY server.py ./
EXPOSE 8000
CMD ["sh", "-c", "exec python server.py --http --host 0.0.0.0 --port 8000 --public-host \"$PUBLIC_HOST\""]
