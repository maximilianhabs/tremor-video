# Weboberflaeche tremor-video fuer linux/amd64. Aus dem Projektordner bauen:
#   docker build --platform linux/amd64 -f web/deploy/Dockerfile -t local/tremor-web:0.1 .
ARG BASIS=python:3.13-slim-trixie@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7

# Modell wie `make modell`: laden und SHA-256 pruefen
FROM ${BASIS} AS modell
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates && rm -rf /var/lib/apt/lists/*
WORKDIR /m
COPY scripts/modell_laden.sh scripts/
RUN bash scripts/modell_laden.sh

FROM ${BASIS}
# ffmpeg, chromium (PDF), poppler-utils (Seitenzahl); GL/EGL/GLib fuer MediaPipe und OpenCV,
# PortAudio fuer das von MediaPipe mitgezogene sounddevice
RUN apt-get update && apt-get install -y --no-install-recommends \
        ffmpeg chromium poppler-utils fonts-dejavu-core fonts-liberation \
        libgl1 libegl1 libgles2 libglib2.0-0 libportaudio2 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.lock .
RUN pip install --no-cache-dir -r requirements.lock
COPY *.py pyproject.toml ./
COPY web/server.py web/qualitaet.py web/
COPY web/static web/static
COPY web/deploy/messen.sh web/deploy/messen_bericht.py web/deploy/
COPY --from=modell /m/models models
# modell_laden.sh legt die Datei mit mktemp an (0600, root): fuer den Dienstbenutzer lesbar machen
RUN chmod -R a+rX /app

# alles Schreibbare liegt im tmpfs /tmp
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    HOME=/tmp MPLCONFIGDIR=/tmp/mpl XDG_CONFIG_HOME=/tmp/.config XDG_CACHE_HOME=/tmp/.cache \
    CHROME_BIN=/usr/bin/chromium
USER 10001:10001
CMD ["python", "web/server.py"]
