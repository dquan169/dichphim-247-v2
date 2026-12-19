#!/usr/bin/env python3
"""Duy trì đường hầm HTTPS công khai (ưu tiên localhost.run ổn định, tự dự phòng Cloudflare)
và chỉ đồng bộ backend.json lên https://dquan169-dichphim.static.hf.space sau khi xác nhận HTTP 200.
"""
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from backend import config  # noqa: E402
import deploy_hf  # noqa: E402

LHR_RE = re.compile(r"https://[a-z0-9.-]+\.lhr\.life")
CF_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")


def ensure_cloudflared() -> str:
    bin_path = Path("/tmp/cloudflared")
    if not bin_path.exists():
        subprocess.run(
            ["curl", "-fsSL", "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64", "-o", str(bin_path)],
            check=True,
        )
        bin_path.chmod(0o755)
    return str(bin_path)


def _wait_doh_ready(url: str, timeout: float = 28.0) -> bool:
    """Chờ bản ghi DNS của trycloudflare.com lan truyền qua Cloudflare DoH trước khi gọi DNS cục bộ
    (tránh lỗi negative-cache NXDOMAIN của bộ phân giải DNS trong VM).
    """
    host = urllib.parse.urlparse(url).hostname or ""
    if not host:
        return False
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            out = subprocess.check_output(
                [
                    "curl", "-4", "-fsS", "--max-time", "5",
                    "-H", "Accept: application/dns-json",
                    "-A", "DichPhimWatchdog/1.0",
                    f"https://cloudflare-dns.com/dns-query?name={host}&type=A",
                ],
                stderr=subprocess.DEVNULL,
            )
            ans = json.loads(out.decode("utf-8", errors="ignore"))
            if any(a.get("type") == 1 for a in ans.get("Answer", [])):
                return True
        except Exception:
            pass
        time.sleep(2.0)
    return False


def _probe_public(url: str) -> bool:
    """Kiểm tra đường hầm công khai qua IPv4 (tránh lỗi IPv6 Errno 101 trong VM làm khởi động lại oan)."""
    try:
        code = subprocess.check_output(
            [
                "curl", "-4", "-sS", "-o", "/dev/null", "-w", "%{http_code}",
                "--max-time", "10", "-A", "DichPhimWatchdog/1.0",
                f"{url}/api/health",
            ],
            stderr=subprocess.DEVNULL,
        ).decode().strip()
        return code == "200"
    except Exception:
        return False


def _sync_hf(url: str, last_synced: list[str | None]) -> None:
    if not url or url == last_synced[0] or not os.getenv("HF_TOKEN"):
        return
    for attempt in range(3):
        try:
            host = deploy_hf.deploy_static(url)
            last_synced[0] = url
            print(f"[synced] {host} -> {url}", flush=True)
            return
        except Exception as e:
            print(f"[sync-err] attempt {attempt + 1}: {e}", flush=True)
            time.sleep(2)


def _run_tunnel(provider: str, last_synced: list[str | None]) -> bool:
    if provider == "lhr":
        cmd = [
            "ssh", "-T",
            "-o", "StrictHostKeyChecking=no",
            "-o", "UserKnownHostsFile=/dev/null",
            "-o", "ServerAliveInterval=25",
            "-o", "ServerAliveCountMax=3",
            "-o", "ExitOnForwardFailure=yes",
            "-R", "80:127.0.0.1:8000",
            "nokey@localhost.run", "--", "--output", "json",
        ]
        pat = LHR_RE
        wait_dns = 12
    else:
        cf = ensure_cloudflared()
        cmd = [cf, "tunnel", "--protocol", "http2", "--no-autoupdate", "--url", "http://127.0.0.1:8000"]
        pat = CF_RE
        wait_dns = 28

    print(f"[tunnel] starting provider={provider}", flush=True)
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    state = {"url": None, "healthy": False, "stop": False}

    def watchdog(p: subprocess.Popen, st: dict) -> None:
        # Chờ URL xuất hiện
        t0 = time.time()
        while not st["stop"] and p.poll() is None and not st["url"] and (time.time() - t0) < 20:
            time.sleep(0.5)
        if st["stop"] or p.poll() is not None or not st["url"]:
            if p.poll() is None:
                p.terminate()
            return

        # Xác nhận DNS + đường hầm phản hồi 200 OK trước khi đẩy lên HF Space
        u = st["url"]
        if provider == "cf":
            _wait_doh_ready(u, timeout=wait_dns)
        ok = False
        deadline = time.time() + wait_dns
        while not st["stop"] and p.poll() is None and time.time() < deadline:
            if _probe_public(u):
                ok = True
                break
            time.sleep(2.5)
        if not ok:
            print(f"[watchdog] {provider} URL failed initial health check: {u}", flush=True)
            if p.poll() is None:
                p.terminate()
            return

        st["healthy"] = True
        print(f"[tunnel] verified 200 OK: {u}", flush=True)
        _sync_hf(u, last_synced)

        # Kiểm tra sức khoẻ định kỳ mỗi 15s + phát hiện tức thì khi VM tỉnh giấc sau khi ngủ
        while not st["stop"] and p.poll() is None:
            for _ in range(15):
                if st["stop"] or p.poll() is not None:
                    return
                t_before = time.time()
                time.sleep(1)
                if time.time() - t_before > 5:
                    print(f"[watchdog] VM wake detected, probing {u} immediately", flush=True)
                    break
            if _probe_public(u):
                continue
            print(f"[watchdog] health probe failed (1/2) for {u}, rechecking in 3s", flush=True)
            time.sleep(3)
            if st["stop"] or p.poll() is not None:
                return
            if not _probe_public(u):
                print(f"[watchdog] health probe failed (2/2) for {u}, restarting tunnel", flush=True)
                p.terminate()
                return

    wd = threading.Thread(target=watchdog, args=(proc, state), daemon=True)
    wd.start()

    assert proc.stdout is not None
    for line in proc.stdout:
        m = pat.search(line)
        if m and not state["url"]:
            state["url"] = m.group(0)
            print(f"[tunnel] assigned {state['url']}", flush=True)

    state["stop"] = True
    proc.wait()
    wd.join(timeout=2)
    return bool(state["healthy"])


def main() -> None:
    last_synced: list[str | None] = [None]
    cf_fails = 0
    while True:
        prov = "lhr" if cf_fails >= 2 else "cf"
        had_healthy = _run_tunnel(prov, last_synced)
        if prov == "cf":
            cf_fails = 0 if had_healthy else (cf_fails + 1)
        else:
            cf_fails = 0
        time.sleep(2)


if __name__ == "__main__":
    main()
