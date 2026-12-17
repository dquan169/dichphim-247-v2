#!/usr/bin/env bash
# Khởi động Dịch Phim Live. Cần: ffmpeg, Node.js (cho YouTube), Python 3.10+
set -e
cd "$(dirname "$0")"
: "${PORT:=8000}"
exec python3 -m uvicorn backend.app:app --host 0.0.0.0 --port "$PORT"
