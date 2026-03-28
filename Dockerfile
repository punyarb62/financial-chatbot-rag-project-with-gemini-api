FROM python:3.11-slim

WORKDIR /app

# Install Thai fonts for matplotlib charts
RUN apt-get update && apt-get install -y fonts-thai-tlwg && rm -rf /var/lib/apt/lists/*

# Install PyTorch CPU-only first (skip CUDA bloat)
RUN pip install --no-cache-dir torch torchvision --index-url https://download.pytorch.org/whl/cpu

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Pre-download EasyOCR models so first request is fast
RUN python -c "import easyocr; easyocr.Reader(['th', 'en'], gpu=False)"

# Clear matplotlib font cache so it picks up Thai fonts
RUN python -c "import matplotlib.font_manager; matplotlib.font_manager._load_fontmanager(try_read_cache=False)"

COPY . .

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
