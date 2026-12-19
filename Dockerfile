FROM python:3.11-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/backend \
    STORAGE_DIR=/data/storage \
    MODELS_DIR=/app/models \
    REFERENCE_LIBRARY_DIR=/app/backend/Reference_Images \
    OMP_NUM_THREADS=1 \
    MKL_NUM_THREADS=1 \
    OPENBLAS_NUM_THREADS=1 \
    TORCH_NUM_THREADS=1 \
    MALLOC_ARENA_MAX=2

RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && pip install --no-cache-dir torch torchvision open-clip-torch --extra-index-url https://download.pytorch.org/whl/cpu

COPY backend ./backend
COPY frontend ./frontend
COPY models ./models

RUN mkdir -p /data/storage/uploads /data/storage/annotated /data/storage/references /data/storage/avatars /app/models

EXPOSE 8000

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
