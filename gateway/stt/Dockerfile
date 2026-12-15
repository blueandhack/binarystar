# Speech to text for the chat page (server.py): Cohere Transcribe 2 on the CPU through transcribe.cpp's
# published wheels, and ffmpeg to read what the browser records. The model file comes from the models
# folder (models/pull.sh stt). The base is pinned by digest and shared with llm/comfyui, so Renovate moves
# both; transcribe-cpp is pinned to the version tested against Whisper (docs/pages/knowledge/decisions.md).
FROM python:3.15-slim@sha256:b70a7fb3e60ceaf202ec9643be7d05cfddd334840ec58c54cda64242d743e41d
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg \
 && apt-get install -y --only-upgrade --no-install-recommends \
      $(apt-get -s upgrade | awk '/^Inst / && / \([^ ]+ Debian[-:]/ {print $2}') \
 && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir --root-user-action=ignore "pip>=26.2.0,<27" "transcribe-cpp==0.6.0" \
 && pip check
COPY server.py /app/server.py
USER nobody
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"
CMD ["python3", "/app/server.py"]
