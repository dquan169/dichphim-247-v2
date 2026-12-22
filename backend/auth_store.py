"""Quản lý tài khoản (Google, Facebook, đăng ký/đăng nhập thường hoặc Khách), token Quản trị chủ web,
và lịch sử xem tách riêng hoàn toàn theo từng IP (Khách) và từng Tài khoản.
"""
import base64
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

from . import config

USERS_FILE = config.DATA_DIR / "users.json"
HISTORY_FILE = config.DATA_DIR / "history.json"
SECRET_FILE = config.DATA_DIR / ".auth_secret"
_LOCK = threading.Lock()
_USERNAME_RE = re.compile(r"^[a-z0-9_.-]{3,32}$")
_RESERVED_USERNAMES = {
    "admin", "administrator", "root", "owner", "system", "support",
    "dquan169", "dquan169-dichphim", "dichphim",
}


def _read_disk_secret() -> bytes | None:
    if SECRET_FILE.exists():
        raw = SECRET_FILE.read_text(encoding="utf-8").strip()
        if raw:
            return raw.encode("utf-8")
    return None


def _get_or_create_disk_secret() -> bytes:
    disk = _read_disk_secret()
    if disk:
        return disk
    gen = secrets.token_hex(32)
    SECRET_FILE.write_text(gen, encoding="utf-8")
    try:
        os.chmod(SECRET_FILE, 0o600)
    except OSError:
        pass
    return gen.encode("utf-8")


def _get_secret() -> bytes:
    """Khoá ký ổn định xuyên suốt các lần Render nghỉ/khởi động lại hoặc deploy mới.
    Ưu tiên AUTH_SECRET -> dẫn xuất ổn định từ biến môi trường Render/Admin -> file cục bộ."""
    env_sec = (os.getenv("AUTH_SECRET") or "").strip()
    if env_sec:
        return env_sec.encode("utf-8")
    render_id = (os.getenv("RENDER_SERVICE_ID") or "").strip()
    admin_env = (os.getenv("ADMIN_PASSWORD") or "").strip()
    if render_id or admin_env:
        seed = f"dpl-stable-v2:{render_id}:{admin_env}:{config.ADMIN_USERNAME}:{config.SITE_SLUG}"
        return hashlib.sha256(seed.encode("utf-8")).hexdigest().encode("ascii")
    return _get_or_create_disk_secret()


def _get_admin_secret() -> bytes:
    """Khoá ký riêng cho phiên Quản trị chủ sở hữu."""
    env_sec = (os.getenv("AUTH_SECRET") or "").strip()
    if env_sec:
        return hashlib.sha256(f"admin:{env_sec}".encode("utf-8")).hexdigest().encode("ascii")
    admin_env = (os.getenv("ADMIN_PASSWORD") or "").strip()
    render_id = (os.getenv("RENDER_SERVICE_ID") or "").strip()
    if admin_env or render_id:
        seed = f"dpl-admin-v2:{render_id}:{admin_env}:{config.ADMIN_USERNAME}"
        return hashlib.sha256(seed.encode("utf-8")).hexdigest().encode("ascii")
    return _get_or_create_disk_secret()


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


def _sign_payload(payload: dict, secret: bytes | None = None) -> str:
    sec = secret or _get_secret()
    body = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")).decode("ascii").rstrip("=")
    sig = hmac.new(sec, body.encode("ascii"), hashlib.sha256).hexdigest()[:40]
    return f"{body}.{sig}"


def _verify_payload(token: str | None, secret: bytes | None = None) -> dict | None:
    if not token or "." not in token:
        return None
    try:
        body, sig = token.strip().split(".", 1)
        candidates = [secret] if secret is not None else [_get_secret()]
        if secret is None:
            disk = _read_disk_secret()
            if disk and disk not in candidates:
                candidates.append(disk)
        matched = False
        for sec in candidates:
            expected = hmac.new(sec, body.encode("ascii"), hashlib.sha256).hexdigest()[:40]
            if hmac.compare_digest(sig, expected):
                matched = True
                break
        if not matched:
            return None
        pad = "=" * (-len(body) % 4)
        payload = json.loads(base64.urlsafe_b64decode(body + pad).decode("utf-8"))
        if not isinstance(payload, dict):
            return None
        exp = payload.get("exp")
        if exp is not None and float(exp) < time.time():
            return None
        return payload
    except Exception:
        return None


def _sign_token(username: str, pub: dict | None = None) -> str:
    """Ký token đăng nhập vĩnh viễn kèm hồ sơ công khai để tự khôi phục khi máy chủ Render khởi động lại."""
    payload: dict = {"u": username, "role": "user", "iat": int(time.time())}
    if pub:
        payload["dn"] = (pub.get("display_name") or username)[:48]
        payload["p"] = pub.get("provider") or "local"
        if pub.get("email"):
            payload["em"] = str(pub["email"])[:120]
        if pub.get("avatar"):
            payload["av"] = str(pub["avatar"])[:500]
        if pub.get("created_at"):
            payload["ca"] = int(float(pub["created_at"]))
    return _sign_payload(payload)


def _public_user(uname: str, u: dict) -> dict:
    return {
        "username": uname,
        "display_name": u.get("display_name") or uname,
        "provider": u.get("provider") or "local",
        "email": u.get("email") or None,
        "avatar": u.get("avatar") or None,
        "created_at": u.get("created_at", 0),
    }


def verify_token(token: str | None) -> dict | None:
    payload = _verify_payload(token)
    if not payload or payload.get("role") == "admin":
        return None
    uname = str(payload.get("u") or "").strip().lower()
    if not uname:
        return None
    with _LOCK:
        users = _read_json(USERS_FILE, {})
        u = users.get(uname)
        if not u:
            # Ổ đĩa tạm Render có thể vừa bị làm mới sau khi nghỉ/deploy -> khôi phục hồ sơ từ token đã ký hợp lệ.
            u = {
                "display_name": str(payload.get("dn") or uname)[:48],
                "provider": str(payload.get("p") or "local"),
                "email": payload.get("em") or None,
                "avatar": payload.get("av") or None,
                "created_at": float(payload.get("ca") or payload.get("iat") or time.time()),
                "rehydrated": True,
            }
            users[uname] = u
            try:
                _write_json(USERS_FILE, users)
            except OSError:
                pass
    return _public_user(uname, u)


# ---------- Xác thực Quản trị chủ sở hữu (Admin-only) ----------
def issue_admin_token() -> dict:
    now = int(time.time())
    exp = now + 7 * 86400
    tok = _sign_payload({"role": "admin", "u": config.ADMIN_USERNAME, "iat": now, "exp": exp}, secret=_get_admin_secret())
    return {
        "admin_token": tok,
        "admin_username": config.ADMIN_USERNAME,
        "expires_at": exp,
    }


def verify_admin_token(token: str | None) -> dict | None:
    payload = _verify_payload(token, secret=_get_admin_secret())
    if not payload or payload.get("role") != "admin":
        return None
    return {
        "admin_username": payload.get("u") or config.ADMIN_USERNAME,
        "expires_at": payload.get("exp", 0),
    }


# ---------- OAuth state chống CSRF & chống Open Redirect ----------
def is_allowed_return_url(url: str) -> bool:
    try:
        p = urlparse(url)
        if p.scheme not in ("http", "https") or not p.netloc:
            return False
        origin = f"{p.scheme}://{p.netloc}".rstrip("/")
        return origin in config.ALLOWED_ORIGINS
    except Exception:
        return False


def create_oauth_state(provider: str, return_to: str) -> str:
    safe_return = return_to if is_allowed_return_url(return_to) else config.PUBLIC_SITE_URL
    return _sign_payload({
        "kind": "oauth_state",
        "p": provider,
        "ret": safe_return,
        "nonce": secrets.token_hex(8),
        "exp": int(time.time()) + 600,
    })


def verify_oauth_state(state: str | None, provider: str) -> str | None:
    payload = _verify_payload(state)
    if not payload or payload.get("kind") != "oauth_state" or payload.get("p") != provider:
        return None
    ret = str(payload.get("ret") or "")
    return ret if is_allowed_return_url(ret) else config.PUBLIC_SITE_URL


# ---------- Đăng ký / Đăng nhập thường & OAuth Google / Facebook ----------
def register(username: str, password: str, display_name: str = "") -> dict:
    uname = (username or "").strip().lower()
    if not _USERNAME_RE.fullmatch(uname):
        raise ValueError("Tên đăng nhập dài 3–32 ký tự, chỉ gồm chữ thường không dấu, số và . _ -")
    if uname in _RESERVED_USERNAMES or uname == config.ADMIN_USERNAME:
        raise ValueError("Tên đăng nhập này thuộc quyền quản trị hệ thống, hãy chọn tên khác.")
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
            "provider": "local",
            "salt": salt,
            "hash": h,
            "created_at": now,
        }
        _write_json(USERS_FILE, users)
        pub = _public_user(uname, users[uname])

    return {"token": _sign_token(uname, pub), "user": pub}


def login(username: str, password: str) -> dict:
    uname = (username or "").strip().lower()
    with _LOCK:
        users = _read_json(USERS_FILE, {})
        u = users.get(uname)
    if not u:
        raise ValueError("Sai tên đăng nhập hoặc mật khẩu.")
    if u.get("provider") in ("google", "facebook") and not u.get("hash"):
        prov = "Google" if u.get("provider") == "google" else "Facebook"
        raise ValueError(f"Tài khoản này đăng ký bằng {prov}. Vui lòng bấm nút đăng nhập {prov}.")
    _, h = _hash_password(password or "", u.get("salt"))
    if not hmac.compare_digest(h, u.get("hash", "")):
        raise ValueError("Sai tên đăng nhập hoặc mật khẩu.")
    pub = _public_user(uname, u)
    return {"token": _sign_token(uname, pub), "user": pub}


def upsert_oauth_user(
    provider: str,
    provider_id: str,
    display_name: str = "",
    email: str = "",
    avatar: str = "",
) -> dict:
    """Tạo mới hoặc đăng nhập lại tài khoản Google / Facebook (tự gán lịch sử riêng biệt cho tài khoản đó)."""
    prov = provider.strip().lower()
    pid = str(provider_id or "").strip()
    if prov not in ("google", "facebook") or not pid:
        raise ValueError("Thiếu thông tin xác thực từ nhà cung cấp đăng nhập.")

    clean_email = (email or "").strip().lower()[:120]
    clean_name = (display_name or "").strip()[:48]
    clean_avatar = (avatar or "").strip()[:500]
    now = time.time()

    with _LOCK:
        users = _read_json(USERS_FILE, {})
        found_uname = None
        for uname, u in users.items():
            if u.get("provider") == prov and str(u.get("provider_id") or "") == pid:
                found_uname = uname
                break

        if found_uname:
            u = users[found_uname]
            if clean_name:
                u["display_name"] = clean_name
            if clean_email:
                u["email"] = clean_email
            if clean_avatar:
                u["avatar"] = clean_avatar
            u["last_login_at"] = now
            _write_json(USERS_FILE, users)
            pub = _public_user(found_uname, u)
            return {"token": _sign_token(found_uname, pub), "user": pub}

        prefix = "gg" if prov == "google" else "fb"
        if clean_email:
            seed = clean_email.split("@")[0]
        else:
            # Không bắt buộc email: dùng định danh dự phòng ổn định theo ID nhà cung cấp (vd: fb_<facebook_id>)
            pid_slug = re.sub(r"[^a-z0-9_.-]+", "", pid.lower())[:18].strip("._-")
            seed = pid_slug or clean_name or pid
        slug = re.sub(r"[^a-z0-9_.-]+", "", seed.lower())[:18].strip("._-")
        if not slug or len(slug) < 2:
            slug = hashlib.sha1(f"{prov}:{pid}".encode("utf-8")).hexdigest()[:8]
        base = f"{prefix}_{slug}"[:26]
        cand = base
        suffix = 1
        while cand in users or cand in _RESERVED_USERNAMES or cand == config.ADMIN_USERNAME:
            cand = f"{base[:22]}_{suffix}"
            suffix += 1

        users[cand] = {
            "display_name": clean_name or (clean_email.split("@")[0] if clean_email else cand),
            "provider": prov,
            "provider_id": pid,
            "email": clean_email or None,
            "avatar": clean_avatar or None,
            "created_at": now,
            "last_login_at": now,
        }
        _write_json(USERS_FILE, users)
        pub = _public_user(cand, users[cand])

    return {"token": _sign_token(cand, pub), "user": pub}


# ---------- Lịch sử xem tách riêng tuyệt đối theo từng IP (Khách) & từng Tài khoản ----------
def normalize_ip(raw_ip: str | None) -> str:
    ip = (raw_ip or "").strip()
    if "," in ip:
        ip = ip.split(",", 1)[0].strip()
    if ip.startswith("[") and "]" in ip:
        ip = ip[1:ip.index("]")]
    elif ip.count(":") == 1 and "." in ip:
        ip = ip.split(":", 1)[0]
    try:
        addr = ipaddress.ip_address(ip)
        if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
            addr = addr.ipv4_mapped
        return str(addr)
    except ValueError:
        return "0.0.0.0"


def mask_ip(raw_ip: str | None) -> str:
    ip = normalize_ip(raw_ip)
    if "." in ip:
        parts = ip.split(".")
        return f"{parts[0]}.{parts[1]}.{parts[2]}.*"
    if ":" in ip:
        parts = ip.split(":")
        return ":".join(parts[:3]) + ":*"
    return "thiết bị hiện tại"


def _ip_bucket(raw_ip: str | None) -> str:
    ip = normalize_ip(raw_ip)
    return hmac.new(_get_secret(), f"ip-history:{ip}".encode("utf-8"), hashlib.sha256).hexdigest()[:20]


def _owner_key(user: dict | None, client_ip: str | None) -> str:
    if user and user.get("username"):
        return f"user:{user['username']}"
    return f"ip:{_ip_bucket(client_ip)}"


def history_scope_info(user: dict | None, client_ip: str | None) -> dict:
    if user and user.get("username"):
        prov = user.get("provider") or "local"
        prov_lbl = "Google" if prov == "google" else ("Facebook" if prov == "facebook" else "tài khoản")
        return {
            "scope": "account",
            "scope_label": f"Lịch sử riêng của {prov_lbl} @{user['username']}",
        }
    return {
        "scope": "ip",
        "scope_label": f"Lịch sử riêng theo IP hiện tại ({mask_ip(client_ip)})",
    }


def list_history(user: dict | None, client_ip: str | None) -> list[dict]:
    key = _owner_key(user, client_ip)
    with _LOCK:
        data = _read_json(HISTORY_FILE, {})
        items = data.get(key) or []
    return sorted(items, key=lambda x: float(x.get("updated_at", 0)), reverse=True)[:80]


def upsert_history(user: dict | None, client_ip: str | None, entry: dict) -> list[dict]:
    key = _owner_key(user, client_ip)
    item_id = str(entry.get("id") or entry.get("job_id") or "").strip()
    url = str(entry.get("url") or "").strip()
    if not url:
        return list_history(user, client_ip)
    if not item_id:
        item_id = hashlib.sha1(url.encode("utf-8")).hexdigest()[:10]

    raw_title = str(entry.get("title") or "").strip()
    is_placeholder_title = not raw_title or raw_title in ("Video", "Đang lấy thông tin…") or raw_title == url
    raw_ext = str(entry.get("extractor") or "").strip()

    with _LOCK:
        data = _read_json(HISTORY_FILE, {})
        cur: list[dict] = list(data.get(key) or [])
        prev = next((x for x in cur if x.get("id") == item_id or x.get("url") == url), None)
        prev_title = str((prev or {}).get("title") or "").strip()
        final_title = (
            prev_title
            if (is_placeholder_title and prev_title and prev_title not in ("Video", "Đang lấy thông tin…"))
            else (raw_title or prev_title or "Video")
        )[:180]
        final_title_tr = (
            (str(entry.get("title_tr")).strip()[:220] or None)
            if entry.get("title_tr")
            else (prev or {}).get("title_tr")
        )
        final_ext = (
            raw_ext
            if (raw_ext and raw_ext != "Web")
            else (str((prev or {}).get("extractor") or raw_ext or "Web"))
        )[:40]
        incoming_time = float(entry.get("last_time") or 0)
        prev_time = float((prev or {}).get("last_time") or 0)
        clean = {
            "id": item_id,
            "job_id": str(entry.get("job_id") or item_id),
            "url": url,
            "title": final_title,
            "title_tr": final_title_tr,
            "thumbnail": entry.get("thumbnail") or (prev or {}).get("thumbnail") or None,
            "extractor": final_ext,
            "language": entry.get("language") or (prev or {}).get("language") or None,
            "target_lang": str(entry.get("target_lang") or (prev or {}).get("target_lang") or "vi")[:12],
            "duration": entry.get("duration") or (prev or {}).get("duration"),
            "published_duration": max(float(entry.get("published_duration") or 0), float((prev or {}).get("published_duration") or 0)),
            "last_time": incoming_time if incoming_time > 0.5 else prev_time,
            "cue_count": max(int(entry.get("cue_count") or 0), int((prev or {}).get("cue_count") or 0)),
            "updated_at": float(entry.get("updated_at") or time.time()),
        }
        cur = [x for x in cur if x.get("id") != item_id and x.get("url") != url]
        cur.insert(0, clean)
        data[key] = cur[:80]
        _write_json(HISTORY_FILE, data)
        return data[key]


def delete_history(user: dict | None, client_ip: str | None, item_id: str | None = None) -> list[dict]:
    key = _owner_key(user, client_ip)
    with _LOCK:
        data = _read_json(HISTORY_FILE, {})
        if item_id:
            data[key] = [x for x in (data.get(key) or []) if x.get("id") != item_id and x.get("job_id") != item_id]
        else:
            data[key] = []
        _write_json(HISTORY_FILE, data)
        return data[key]
