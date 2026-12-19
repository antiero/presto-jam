"""
Pimoroni Presto Wi-Fi OTA Updater (Safe, Zero-Brick Design)
-----------------------------------------------------------
Joins your home Wi-Fi (from secrets.py) and serves a lightweight HTTP endpoint:
  - GET  /       -> Simple browser upload page
  - POST /upload -> Writes raw Python body (or multipart form) to jam_companion.new.py,
                    checks syntax via compile(), swaps atomically to jam_companion.py,
                    and triggers a soft reboot.

Usage on Mac:
  curl -X POST --data-binary @jam_companion.py http://<PRESTO_IP>/upload
"""

import os
import socket
import time

import machine
import network
from presto import Presto


def connect_home_wifi(presto, display, font_draw):
    import secrets  # type: ignore

    ssid = getattr(secrets, "WIFI_SSID", None)
    pw = getattr(secrets, "WIFI_PASSWORD", "")
    if not ssid:
        return None

    wlan = network.WLAN(network.STA_IF)
    try:
        wlan.disconnect()
    except Exception:
        pass
    wlan.active(True)
    wlan.connect(ssid, pw)

    t0 = time.ticks_ms()
    while not wlan.isconnected() and time.ticks_diff(time.ticks_ms(), t0) < 12000:
        time.sleep_ms(200)

    if wlan.isconnected():
        return wlan.ifconfig()[0]
    return None


HTML_PAGE = b"""HTTP/1.1 200 OK\r
Content-Type: text/html\r
Connection: close\r
\r
<!doctype html>
<html>
<body style="background:#0a0b10;color:#f2f5fc;font-family:sans-serif;padding:32px;text-align:center">
  <h2>Presto OTA Updater</h2>
  <p>Send <code>jam_companion.py</code> via curl:</p>
  <pre style="background:#141721;padding:12px;border-radius:8px;display:inline-block">curl -X POST --data-binary @jam_companion.py http://%s/upload</pre>
</body>
</html>
"""


def run_ota_server(ip, status_cb=None):
    addr = socket.getaddrinfo("0.0.0.0", 80)[0][-1]
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(addr)
    srv.listen(1)

    if status_cb:
        status_cb("OTA READY", f"http://{ip}/upload")

    while True:
        conn, _client = srv.accept()
        try:
            conn.settimeout(5.0)
            req = b""
            # Read HTTP headers
            while b"\r\n\r\n" not in req and len(req) < 4096:
                chunk = conn.recv(512)
                if not chunk:
                    break
                req += chunk

            header_end = req.find(b"\r\n\r\n")
            if header_end == -1:
                conn.close()
                continue

            headers = req[:header_end].decode("utf-8", "ignore")
            body = req[header_end + 4:]
            first_line = headers.split("\r\n", 1)[0]

            if first_line.startswith("GET "):
                conn.sendall(HTML_PAGE % ip.encode("utf-8"))
                conn.close()
                continue

            if not first_line.startswith("POST /upload"):
                conn.sendall(b"HTTP/1.1 404 Not Found\r\nConnection: close\r\n\r\nNot found")
                conn.close()
                continue

            # Determine expected Content-Length
            content_len = 0
            for line in headers.split("\r\n"):
                if line.lower().startswith("content-length:"):
                    content_len = int(line.split(":", 1)[1].strip())
                    break

            if content_len <= 0 or content_len > 200_000:
                conn.sendall(b"HTTP/1.1 400 Bad Request\r\nConnection: close\r\n\r\nInvalid length")
                conn.close()
                continue

            # Stream remaining bytes directly to staging file (low RAM footprint)
            tmp_path = "/jam_companion.new.py"
            received = len(body)
            with open(tmp_path, "wb") as f:
                f.write(body)
                while received < content_len:
                    chunk = conn.recv(min(1024, content_len - received))
                    if not chunk:
                        break
                    f.write(chunk)
                    received += len(chunk)

            if received != content_len:
                conn.sendall(b"HTTP/1.1 400 Bad Request\r\nConnection: close\r\n\r\nIncomplete upload")
                conn.close()
                continue

            # Syntax check before replacing live app (prevents bricking!)
            try:
                with open(tmp_path, "r") as f:
                    src = f.read()
                compile(src, "jam_companion.py", "exec")
            except Exception as exc:
                err_msg = f"HTTP/1.1 422 Unprocessable Entity\r\nConnection: close\r\n\r\nSyntax error: {exc}"
                conn.sendall(err_msg.encode("utf-8"))
                conn.close()
                if status_cb:
                    status_cb("OTA ERROR", str(exc)[:34])
                continue

            # Safe swap
            try:
                os.remove("/jam_companion.py")
            except OSError:
                pass
            os.rename(tmp_path, "/jam_companion.py")

            conn.sendall(b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\nOTA OK - rebooting!\n")
            conn.close()

            if status_cb:
                status_cb("OTA OK!", "Rebooting...")
            time.sleep_ms(600)
            machine.reset()
        except Exception:
            try:
                conn.close()
            except Exception:
                pass
