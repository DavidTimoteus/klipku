FROM denoland/deno:bin-2.9.8 AS deno
FROM python:3.11-slim-bookworm

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    KLIPKU_ENGINE=/app/engine KLIPKU_DATA=/data KLIPKU_OUTPUT=/data/output
WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl ffmpeg fonts-dejavu-core libgomp1 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=deno /deno /app/engine/bin/deno
RUN ln -s /usr/bin/ffmpeg /usr/bin/ffprobe /app/engine/bin/

COPY backend/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt yt-dlp-ejs

COPY ui/fonts /app/engine/fonts
RUN mkdir -p engine/models \
    && curl -fsSL --retry 3 https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx \
      -o engine/models/face_detection_yunet_2023mar.onnx \
    && test "$(wc -c < engine/models/face_detection_yunet_2023mar.onnx)" -gt 100000 \
    && for font in poppins/Poppins-ExtraBold.ttf anton/Anton-Regular.ttf bebasneue/BebasNeue-Regular.ttf archivoblack/ArchivoBlack-Regular.ttf; do \
      curl -fsSL --retry 3 "https://raw.githubusercontent.com/google/fonts/main/ofl/$font" \
        -o "engine/fonts/${font##*/}" || exit 1; \
    done \
    && useradd --create-home --uid 10001 klipku \
    && install -d -o klipku -g klipku /data

COPY version.json /app/version.json
COPY backend /app/backend
COPY ui /app/ui
WORKDIR /app/backend
USER klipku
# Mode web hanya untuk 1 pengguna lokal; default bind 127.0.0.1.
# Untuk docker port-mapping lokal (-p 127.0.0.1:8765:8765), operator dapat eksplisit set KLIPKU_WEB_HOST=0.0.0.0 & KLIPKU_WEB_SECRET.
ENV KLIPKU_WEB_HOST=127.0.0.1
EXPOSE 8765
CMD ["sh", "-c", "exec uvicorn web:app --host \"${KLIPKU_WEB_HOST:-127.0.0.1}\" --port 8765 --no-access-log"]
