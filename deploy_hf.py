#!/usr/bin/env python3
"""Triển khai giao diện Dịch Phim Live lên Hugging Face Static Space (https://dquan169-dichphim.static.hf.space)."""
import io
import json
import os
import sys
from pathlib import Path
from huggingface_hub import CommitOperationAdd, HfApi

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from backend import config  # noqa: E402

STATIC_README = """---
title: Quân Học Giỏi
emoji: 🎬
colorFrom: yellow
colorTo: red
sdk: static
fullWidth: true
pinned: false
---

# Quân Học Giỏi (dquan169-dichphim)

Giao diện web dịch phim trực tiếp có phụ đề song ngữ, thuyết minh khớp khẩu hình, chỉ tách giọng nói giữ nguyên 100% âm thanh nền & nhạc hát gốc cùng 41 giọng dịch CapCut AI và 13 giọng Nam/Nữ.
"""


def deploy_static(api_url: str, space_repo: str = "dquan169/dichphim") -> str:
    token = os.getenv("HF_TOKEN")
    if not token:
        raise SystemExit("Thiếu biến môi trường HF_TOKEN.")
    api = HfApi(token=token)
    api.create_repo(repo_id=space_repo, repo_type="space", space_sdk="static", private=False, exist_ok=True)
    fe = ROOT / "frontend"
    ops = [
        CommitOperationAdd(path_in_repo="README.md", path_or_fileobj=io.BytesIO(STATIC_README.encode("utf-8"))),
        CommitOperationAdd(path_in_repo="index.html", path_or_fileobj=str(fe / "index.html")),
        CommitOperationAdd(path_in_repo="styles.css", path_or_fileobj=str(fe / "styles.css")),
        CommitOperationAdd(path_in_repo="app.js", path_or_fileobj=str(fe / "app.js")),
        CommitOperationAdd(path_in_repo="logo.png", path_or_fileobj=str(fe / "logo.png")),
        CommitOperationAdd(path_in_repo="favicon.png", path_or_fileobj=str(fe / "favicon.png")),
        CommitOperationAdd(path_in_repo="apple-touch-icon.png", path_or_fileobj=str(fe / "apple-touch-icon.png")),
        CommitOperationAdd(path_in_repo="manifest.webmanifest", path_or_fileobj=str(fe / "manifest.webmanifest")),
        CommitOperationAdd(path_in_repo="sw.js", path_or_fileobj=str(fe / "sw.js")),
        CommitOperationAdd(
            path_in_repo="backend.json",
            path_or_fileobj=io.BytesIO(json.dumps({"api": api_url}, indent=2).encode("utf-8")),
        ),
    ]
    icons_dir = fe / "icons"
    if icons_dir.is_dir():
        for icon in sorted(icons_dir.iterdir()):
            if icon.is_file():
                ops.append(CommitOperationAdd(path_in_repo=f"icons/{icon.name}", path_or_fileobj=str(icon)))
    assets_dir = fe / "assets"
    if assets_dir.is_dir():
        for asset in sorted(assets_dir.iterdir()):
            if asset.is_file():
                ops.append(CommitOperationAdd(path_in_repo=f"assets/{asset.name}", path_or_fileobj=str(asset)))
    api.create_commit(repo_id=space_repo, repo_type="space", operations=ops, commit_message="Sync Dịch Phim Live")
    info = api.space_info(space_repo)
    return getattr(info, "host", "https://dquan169-dichphim.static.hf.space")


if __name__ == "__main__":
    url = sys.argv[1] if len(sys.argv) > 1 else os.getenv("PUBLIC_API_URL", "")
    host = deploy_static(url)
    print("LIVE_HOST=", host)
