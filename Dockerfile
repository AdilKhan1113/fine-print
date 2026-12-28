# The web page
FROM node:24-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

# The app
FROM python:3.12-slim
RUN pip install --no-cache-dir uv==0.11.32
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_NO_CACHE=1 UV_PYTHON_DOWNLOADS=never PATH=/app/.venv/bin:$PATH
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY fineprint/ fineprint/
RUN uv sync --frozen --no-dev
# The small embedding model is part of the image, so the demo works offline.
RUN fineprint models
COPY data/ data/
COPY --from=web /web/dist web/dist

RUN useradd --create-home --uid 10001 app && mkdir -p var && chown app var
USER app
# Inside the container the app must listen on all interfaces. Compose publishes the port on 127.0.0.1 only.
ENV FINEPRINT_HOST=0.0.0.0 FINEPRINT_IN_CONTAINER=true
EXPOSE 8000
HEALTHCHECK --interval=5s --timeout=3s --start-period=20s --retries=20 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/overview', timeout=2)"]
CMD ["fineprint", "serve", "--demo"]
