FROM python:3.13-slim-bookworm
ARG BUILD_VERSION=0.5.11
ARG BUILD_ARCH
LABEL io.hass.version="${BUILD_VERSION}" io.hass.type="addon" io.hass.arch="${BUILD_ARCH}"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOMEBILL_DB=/data/homebill.db
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ ./backend/
COPY static/ ./static/
EXPOSE 8099
CMD ["python", "-m", "backend.server"]
