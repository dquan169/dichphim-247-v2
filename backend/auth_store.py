"""Quản lý tài khoản tuỳ chọn (đăng ký / đăng nhập hoặc dùng dạng Khách) và lịch sử xem bền vững."""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path

from . import config

USERS_FILE = config.DATA_DIR / "users.json"
HISTORY_FILE = config.DATA_DIR / "history.json"
SECRET_FILE = config.DATA_DIR / ".auth_secret"
_LOCK = threading.Lock()
_USERNAME_RE = re.compile(r"^[a-z0-9_.-]{3,32}$")


def _get_secret() -> bytes:
    env_sec = os.getenv("AUTH_SECRET")
    if env_sec:
        return env_sec.encode("utf-8")
    if SECRET_FILE.exists():
        raw = SECRET_FILE.read_text(encoding="utf-8").strip()
        if raw:
            return raw.encode("utf-8")
    gen = secrets.token_hex(32)
    SECRET_FILE.write_text(gen, encoding="utf-8")
    try:
        os.chmod(SECRET_FILE, 0o600)
    except OSError:
        pass
    return gen.encode("utf-8")


def _read_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _write_json(path: Path, data) -> None:
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _hash_password(password: str, salt_hex: str | None = None) -> tuple[str, str]:
    salt = bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 120_000)
    return salt.hex(), dk.hex()


def _sign_token(username: str) -> str:
    payload = {"u": username, "iat": int(time.time())}
    body = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")).decode("ascii").rstrip("=")
    sig = hmac.new(_get_secret(), body.encode("ascii"), hashlib.sha256).hexdigest()[:40]
    return f"{body}.{sig}"


def verify_token(token: str | None) -> dict | None:
    if not token or "." not in token:
        return None
    try:
        body, sig = token.strip().split(".", 1)
        expected = hmac.new(_get_secret(), body.encode("ascii"), hashlib.sha256).hexdigest()[:40]
        if not hmac.compare_digest(sig, expected):
            return None
        pad = "=" * (-len(body) % 4)
        payload = json.loads(base64.urlsafe_b64decode(body + pad).decode("utf-8"))
        uname = payload.get("u")
        if not uname:
            return None
        with _LOCK:
            users = _read_json(USERS_FILE, {})
            u = users.get(uname)
        if not u:
            return None
        return {
            "username": uname,
            "display_name": u.get("display_name") or uname,
            "created_at": u.get("created_at", 0),
        }
    except Exception:
        return None


def register(username: str, password: str, display_name: str = "") -> dict:
    uname = (username or "").strip().lower()
    if not _USERNAME_RE.fullmatch(uname):
        raise ValueError("Tên đăng nhập dài 3–32 ký tự, chỉ gồm chữ thường không dấu, số và . _ -")
    if len(password or "") < 4:
        raise ValueError("Mật khẩu tối thiểu 4 ký tự.")
    dname = (display_name or "").strip()[:48] or uname

    with _LOCK:
        users = _read_json(USERS_FILE, {})
        if uname in users:
            raise ValueError("Tên đăng nhập này đã tồn tại. Hãy chọn tên khác hoặc đăng nhập.")
        salt, h = _hash_password(password)
        now = time.time()
        users[uname] = {
            "display_name": dname,
            "salt": salt,
            "hash": h,
            "created_at": now,
        }
        _write_json(USERS_FILE, users)

    return {
        "token": _sign_token(uname),
        "user": {"username": uname, "display_name": dname, "created_at": now},
    }


def login(username: str, password: str) -> dict:
    uname = (username or "").strip().lower()
    with _LOCK:
        users = _read_json(USERS_FILE, {})
        u = users.get(uname)
    if not u:
        raise ValueError("Sai tên đăng nhập hoặc mật khẩu.")
    _, h = _hash_password(password or "", u.get("salt"))
    if not hmac.compare_digest(h, u.get("hash", "")):
        raise ValueError("Sai tên đăng nhập hoặc mật khẩu.")
    return {
        "token": _sign_token(uname),
        "user": {
            "username": uname,
            "display_name": u.get("display_name") or uname,
            "created_at": u.get("created_at", 0),
        },
    }


def _owner_key(user: dict | None, client_id: str | None) -> str:
    if user and user.get("username"):
        return f"user:{user['username']}"
    cid = re.sub(r"[^a-zA-Z0-9_-]", "", (client_id or "").strip())[:40]
    return f"guest:{cid}" if cid else "guest:default"


def list_history(user: dict | None, client_id: str | None) -> list[dict]:
    key = _owner_key(user, client_id)
    with _LOCK:
        data = _read_json(HISTORY_FILE, {})
        items = data.get(key) or []
    return sorted(items, key=lambda x: float(x.get("updated_at", 0)), reverse=True)[:80]


def upsert_history(user: dict | None, client_id: str | None, entry: dict) -> list[dict]:
    key = _owner_key(user, client_id)
    item_id = str(entry.get("id") or entry.get("job_id") or "").strip()
    url = str(entry.get("url") or "").strip()
    if not url:
        return list_history(user, client_id)
    if not item_id:
        item_id = hashlib.sha1(url.encode("utf-8")).hexdigest()[:10]

    clean = {
        "id": item_id,
        "job_id": str(entry.get("job_id") or item_id),
        "url": url,
        "title": str(entry.get("title") or "Video")[:180],
        "thumbnail": entry.get("thumbnail") or None,
        "extractor": str(entry.get("extractor") or "Web")[:40],
        "language": entry.get("language") or None,
        "target_lang": str(entry.get("target_lang") or "vi")[:12],
        "duration": entry.get("duration"),
        "published_duration": float(entry.get("published_duration") or 0),
        "last_time": float(entry.get("last_time") or 0),
        "cue_count": int(entry.get("cue_count") or 0),
        "updated_at": float(entry.get("updated_at") or time.time()),
    }

    with _LOCK:
        data = _read_json(HISTORY_FILE, {})
        cur: list[dict] = list(data.get(key) or [])
        cur = [x for x in cur if x.get("id") != item_id and x.get("url") != url]
        cur.insert(0, clean)
        data[key] = cur[:80]
        _write_json(HISTORY_FILE, data)
        return data[key]


def delete_history(user: dict | None, client_id: str | None, item_id: str | None = None) -> list[dict]:
    key = _owner_key(user, client_id)
    with _LOCK:
        data = _read_json(HISTORY_FILE, {})
        if item_id:
            data[key] = [x for x in (data.get(key) or []) if x.get("id") != item_id and x.get("job_id") != item_id]
        else:
            data[key] = []
        _write_json(HISTORY_FILE, data)
        return data[key]
