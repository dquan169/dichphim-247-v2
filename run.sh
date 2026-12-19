#!/usr/bin/env bash
# Khởi động Dịch Phim Live. Cần: ffmpeg, Node.js (cho YouTube), Python 3.10+
set -e
cd "$(dirname "$0")"
: "${PORT:=8000}"
export MALLOC_ARENA_MAX="${MALLOC_ARENA_MAX:-2}"
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-1}"
export OPENBLAS_NUM_THREADS="${OPENBLAS_NUM_THREADS:-1}"
export MKL_NUM_THREADS="${MKL_NUM_THREADS:-1}"
export NUMEXPR_NUM_THREADS="${NUMEXPR_NUM_THREADS:-1}"
export VECLIB_MAXIMUM_THREADS="${VECLIB_MAXIMUM_THREADS:-1}"
exec python3 -m uvicorn backend.app:app --host 0.0.0.0 --port "$PORT" --workers 1 --limit-concurrency 48 --timeout-keep-alive 15
