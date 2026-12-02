FROM denoland/deno:bin-2.9.8 AS deno
FROM python:3.11-slim-bookworm@sha256:ef56ae98435cc40d8a27020b0b32a9941515acd5840f0fba34858bb34dd362d

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    KLIPKU_ENGINE=/app/engine KLIPKU_DATA=/data KLIPKU_OUTPUT=/data/output \
    KLIPKU_PROFILE=cloud-cpu HOME=/data/.home XDG_CACHE_HOME=/data/.cache TMPDIR=/tmp
WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl ffmpeg fonts-dejavu-core libgomp1 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=deno /deno /app/engine/bin/deno
RUN ln -s /usr/bin/ffmpeg /usr/bin/ffprobe /app/engine/bin/

COPY backend/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt "yt-dlp-ejs==0.8.0"

COPY ui/fonts /app/engine/fonts
COPY themes /app/engine/themes
ARG GFONTS_COMMIT=3be84ecb1cb6f259e6766badc72d86fcb28f5232
RUN mkdir -p engine/models \
    && curl -fsSL --retry 3 https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx \
      -o engine/models/face_detection_yunet_2023mar.onnx \
    && echo "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4  engine/models/face_detection_yunet_2023mar.onnx" | sha256sum -c - \
    && for font in poppins/Poppins-ExtraBold.ttf anton/Anton-Regular.ttf bebasneue/BebasNeue-Regular.ttf archivoblack/ArchivoBlack-Regular.ttf; do \
      curl -fsSL --retry 3 "https://raw.githubusercontent.com/google/fonts/${GFONTS_COMMIT}/ofl/$font" \
        -o "engine/fonts/${font##*/}" || exit 1; \
    done \
    && curl -fsSL --retry 3 "https://raw.githubusercontent.com/google/fonts/${GFONTS_COMMIT}/ofl/arimo/Arimo-Italic%5Bwght%5D.ttf" \
      -o "engine/fonts/Arimo-Italic.ttf" \
    && printf '%s\n' \
      "f2ab17c1a63a0ecc12c2461848fc8a469395e3cd2d641803e889c643d9f958e1  engine/fonts/Poppins-ExtraBold.ttf" \
      "a4ba3a92350ebb031da0cb47630ac49eb265082ca1bc0450442f4a83ab947cab  engine/fonts/Anton-Regular.ttf" \
      "08e4623805102d819f58601e46e345648846075e363b2ceb23313c2d1c83ec73  engine/fonts/BebasNeue-Regular.ttf" \
      "dd9a89a019b4849f66ab75455fe7bdf931311042cbb0f0f97acc061539703180  engine/fonts/ArchivoBlack-Regular.ttf" \
      "a80fc54fd0233c1dfe298577c4d00f5ae81d5bb83510975e473c47e699b7f4ed  engine/fonts/Arimo-Italic.ttf" \
      | sha256sum -c - \
    && useradd --create-home --uid 10001 klipku \
    && install -d -o klipku -g klipku /data /data/.home /data/.cache /data/output

COPY version.json assets.lock.json /app/
COPY backend /app/backend
COPY ui /app/ui
WORKDIR /app/backend
USER klipku
# Mode web hanya untuk 1 pengguna lokal; default bind 127.0.0.1.
# Di compose.yaml, port host tetap ketat 127.0.0.1:8765:8765 dan container memakai KLIPKU_WEB_HOST=0.0.0.0 + KLIPKU_WEB_DOCKER_BRIDGE=1.
ENV KLIPKU_WEB_HOST=127.0.0.1
EXPOSE 8765
CMD ["sh", "-c", "exec uvicorn web:app --host \"${KLIPKU_WEB_HOST:-127.0.0.1}\" --port 8765 --no-access-log"]
