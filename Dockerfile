FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY scripts ./scripts
COPY streamlit_app.py start.sh ./

RUN chmod +x start.sh

ENV API_BASE_URL="http://127.0.0.1:8080"
EXPOSE 10000

CMD ["./start.sh"]
