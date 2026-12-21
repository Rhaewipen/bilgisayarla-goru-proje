# İleride bir bulut sunucusuna taşımak için (Docker kurulu herhangi bir makinede):
#   docker build -t satranc-sunucu .   &&   docker run -p 8000:8000 satranc-sunucu
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
EXPOSE 8000
CMD ["python", "sunucu.py"]
