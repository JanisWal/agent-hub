FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
# The ping keeps a quiet console open behind Cloudflare (it closes a websocket after about 100 s without data);
# set here so a new uvicorn can not change it silently.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--ws-ping-interval", "20"]
