FROM node:22.23.4-bookworm-slim AS frontend
WORKDIR /build
COPY package.json package-lock.json ./
RUN npm ci --ignore-scripts
COPY scripts ./scripts
COPY frontend ./frontend
RUN npm run build

FROM python:3.12.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    && groupadd --gid 10001 webclipboard \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin webclipboard
COPY app ./app
COPY docs/licenses ./docs/licenses
COPY THIRD_PARTY_NOTICES.md ./THIRD_PARTY_NOTICES.md
COPY --from=frontend /build/frontend/static ./frontend/static
USER 10001:10001
EXPOSE 8080
CMD ["python", "-m", "app"]
