# For long-running deployments (ECS, Kubernetes, a VM). Vercel uses api/index.py instead.
FROM python:3.12-slim AS build
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir --no-deps --prefix=/install .

FROM python:3.12-slim
RUN useradd --create-home --uid 10001 switchyard
COPY --from=build /install /usr/local
WORKDIR /app
COPY switchyard.yaml ./
USER switchyard
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=2s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz')"
CMD ["switchyard", "serve", "--host", "0.0.0.0", "--port", "8080", "--config", "switchyard.yaml"]
