# Sternbasis auf der NAS. Bauen aus dem Hauptordner: docker build -f nas/Dockerfile -t the-brain .
# Claude Code und Codex stecken nicht im Abbild, der Container holt das Programm der gewählten KI selbst (thebrain/laden.py).
FROM python:3.13-slim-trixie

# Text aus PDFs und Scans (thebrain/hilfsprogramm.py). MIT_TEXTERKENNUNG=nein baut ohne, nur zum Ausprobieren.
ARG MIT_TEXTERKENNUNG=ja
RUN if [ "$MIT_TEXTERKENNUNG" = ja ]; then \
      apt-get update \
      && apt-get install -y --no-install-recommends poppler-utils tesseract-ocr tesseract-ocr-deu tesseract-ocr-osd \
      && rm -rf /var/lib/apt/lists/*; \
    fi

COPY LICENSE DRITTANBIETER.md nas/lebt.py /app/
COPY thebrain /app/thebrain
RUN python3 -m compileall -q /app/thebrain

ENV PYTHONPATH=/app PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    THEBRAIN_ORT=nas THEBRAIN_HOME=/daten THEBRAIN_ABSTAND=60 \
    THEBRAIN_PDF_HELPER=/app/thebrain/hilfsprogramm.py THEBRAIN_TRASH_HELPER=/app/thebrain/hilfsprogramm.py \
    THEBRAIN_PAPIERKORB=/papierkorb \
    HOME=/daten/heim TMPDIR=/daten/tmp DISABLE_UPDATES=1

WORKDIR /daten
USER 1000:10
EXPOSE 27246 27247
HEALTHCHECK --interval=60s --timeout=10s --start-period=30s CMD ["python3", "-I", "/app/lebt.py"]
CMD ["python3", "-m", "thebrain", "nas"]
