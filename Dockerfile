# Python 3.11 memastikan fitur `max_tasks_per_child=100` pada ProcessPoolExecutor
# aktif otomatis untuk mencegah penumpukan RAM dari pustaka C (MuPDF/Tesseract).
FROM python:3.11-slim

# Environment variable dasar agar log tampil real-time dan thread Tesseract terkunci 1 per worker
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    OMP_THREAD_LIMIT=1 \
    OPENBLAS_NUM_THREADS=1 \
    MKL_NUM_THREADS=1 \
    MPLCONFIGDIR=/tmp/matplotlib

WORKDIR /app

# Instal Tesseract OCR + bahasa Indonesia & Inggris + font DejaVu untuk grafik Matplotlib
RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr \
    tesseract-ocr-ind \
    tesseract-ocr-eng \
    fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/* \
    && tesseract --version \
    && tesseract --list-langs

# Instal dependensi Python lebih dulu agar cache layer Docker tetap optimal
COPY requirements.txt .
RUN pip install --upgrade pip \
    && pip install -r requirements.txt

# Salin skrip sebagai cadangan (saat memakai docker-compose, folder scripts/ di-mount langsung)
COPY scripts/ ./scripts/

# Perintah bawaan: menjalankan ekstraksi & audit paralel 4 worker
CMD ["python", "scripts/02_extract_and_audit_parallel.py"]
