# The dummy CV portal over Streamable HTTP. Set MCP_BEARER_TOKEN (32+ URL-safe characters) and PUBLIC_HOST.
FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir "mcp>=1.26,<2" uvicorn
COPY server.py ./
EXPOSE 8000
CMD ["sh", "-c", "exec python server.py --http --host 0.0.0.0 --port 8000 --public-host \"$PUBLIC_HOST\""]
