
#!/usr/bin/env bash
set -e

uvicorn app.api.main:app --host 127.0.0.1 --port 8080 &

exec streamlit run streamlit_app.py \
  --server.port "${PORT:-10000}" \
  --server.address 0.0.0.0 \
  --server.headless true
