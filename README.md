---
title: Dịch Phim Live
emoji: 🎬
colorFrom: red
colorTo: yellow
sdk: docker
app_port: 7860
---

# Dịch Phim Live · Noel & Tết Đinh Mùi 2027

Ứng dụng web dịch phim, video và livestream **trực tiếp theo thời gian thực** (phụ đề song ngữ + tách nhạc nền Demucs AI + kết hợp giọng thuyết minh Nam/Nữ/Tiếng AI ngay trong lúc xem + trộn âm lượng độc lập + tài khoản tuỳ chọn & lịch sử xem), hỗ trợ YouTube, Facebook, Bilibili, TikTok, Douyin, Twitch, TED, Archive.org và hơn 1.000 nền tảng được `yt-dlp` hỗ trợ.

- **Tác giả**: Nguyễn Đình Quân
- **Facebook**: [Facebook.com/dquan169](https://facebook.com/dquan169)

## Tính năng chính

1. **Bắt luồng đa nền tảng ổn định (`backend/resolver.py`, `backend/media.py`)**: Tự động chuẩn hoá link YouTube/Facebook/Bilibili/TikTok, xử lý Referer thông minh và dự phòng luồng `yt-dlp | ffmpeg` tự động để không bị lỗi 403/đứt luồng.
2. **Nhận diện 100% lời thoại & dịch uyển chuyển (`backend/translator.py`)**: Xoay vòng đa mô hình **Gemini 3.5 AI** theo sắc thái cảm xúc (`normal`, `calm`, `excited`, `angry`, `sad`, `whisper`, `narrator`), kèm Whisper dự phòng miễn phí.
3. **Đổi giọng thuyết minh & Tiếng AI ngay khi đang xem (`backend/tts.py`, `backend/pipeline.py`)**:
   - 5 giọng Nữ + 5 giọng Nam + **4 giọng Tiếng AI chuyên dụng** (`AI Review Phim`, `AI Studio Nữ`, `AI Neural Đa vai`, `AI Kỹ thuật số`).
   - Đổi người thuyết minh trực tiếp ngay trong khung xem phim — hệ thống tự lồng lại ngay từ đoạn đang xem và đổi âm thanh mượt mà không gián đoạn video.
4. **Trộn âm lượng độc lập & Toàn màn hình thuần khiết (`frontend/app.js`, `frontend/styles.css`)**: Chỉnh riêng `0%–150%` cho **Thuyết minh** và **Âm thanh gốc**; bật toàn màn hình sẽ ẩn toàn bộ lề và thanh công cụ, chỉ hiện mỗi video (và phụ đề).
5. **Tài khoản tuỳ chọn & Lịch sử xem bền vững (`backend/auth_store.py`)**: Dùng ngay không cần tài khoản (chế độ Khách) hoặc tạo tài khoản để đồng bộ lịch sử xem; tải lại trang hay đổi cấu hình không làm mất video đang dịch.

## Triển khai Backend miễn phí 24/7 lên Render hoặc Koyeb từ GitHub

### Cách 1: Render (1 chạm qua `render.yaml`)
- Bấm triển khai nhanh: **[Deploy to Render](https://render.com/deploy?repo=https://github.com/dquan169/dichphim-live)**
1. Hoặc vào [Render Dashboard](https://dashboard.render.com/) → **New +** → **Blueprint** → chọn repo `dquan169/dichphim-live`.
2. Nhập biến môi trường `GEMINI_API_KEY` rồi bấm **Apply**.
3. Sau khi deploy xong, copy URL HTTPS của Render (VD: `https://dichphim-live.onrender.com`) và dán vào mục **Cấu hình & API → Địa chỉ máy chủ xử lý 24/7** trên web [dquan169-dichphim.static.hf.space](https://dquan169-dichphim.static.hf.space).
4. *(Mẹo giữ thức 24/7 trên Render Free)*: Tạo 1 cron miễn phí (cron-job.org / UptimeRobot) ping `GET https://<ten-app>.onrender.com/api/health` mỗi 10 phút.

### Cách 2: Koyeb (Free Tier Docker)
- Bấm triển khai nhanh: **[Deploy to Koyeb](https://app.koyeb.com/deploy?type=git&repository=github.com/dquan169/dichphim-live&branch=main&builder=dockerfile&name=dichphim-live&ports=7860;http;/&env[GEMINI_MODEL]=gemini-3.5-flash-lite&env[DISABLE_DEMUCS]=1&env[WARMUP_WHISPER]=0&env[WHISPER_MODEL]=tiny)**
1. Hoặc vào [Koyeb Dashboard](https://app.koyeb.com/) → **Create Web Service** → chọn **GitHub** → chọn repo `dquan169/dichphim-live`.
2. Chọn **Builder: Dockerfile**, **Instance: Free**, **Port: `7860`**, **Health check path: `/api/health`**.
3. Thêm Environment Variables:
   - `GEMINI_API_KEY`: khoá Gemini API của bạn
   - `GEMINI_MODEL`: `gemini-3.5-flash-lite`
   - `DISABLE_DEMUCS`: `1`
   - `WARMUP_WHISPER`: `0`
   - `WHISPER_MODEL`: `tiny`
4. Bấm **Deploy**, sau đó dán URL `.koyeb.app` vào mục **Cấu hình & API** trên web.

## Chạy cục bộ (có đầy đủ Demucs AI trên máy RAM >= 2GB)

```bash
export GEMINI_API_KEY="khoa_cua_ban"
./run.sh
```
