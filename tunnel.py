#!/usr/bin/env python3
"""
Encrypted API Tunnel — run once, make unlimited plain curl requests.

Setup:
  pip install requests        (only dependency)
  Edit the 4 credentials below (given by admin)

Start:
  python3 tunnel.py

Then make plain POST requests (no encryption needed, no api-key needed):
  curl -X POST http://127.0.0.1:5000/php_gateway/api/mob_to_full/ \\
    -H "Content-Type: application/json" --data-raw '{"mobile_number":"9876543210"}'
  curl -X POST http://127.0.0.1:5000/php_gateway/api/mob_to_upi/ \\
    -H "Content-Type: application/json" --data-raw '{"mobile_number":"9876543210"}'
  curl -X POST http://127.0.0.1:5000/php_gateway/api/mob_to_name/ \\
    -H "Content-Type: application/json" --data-raw '{"mobile_number":"9876543210"}'
  curl -X POST http://127.0.0.1:5000/php_gateway/api/upi_to_bank/ \\
    -H "Content-Type: application/json" --data-raw '{"vpa":"9876543210@ybl"}'

Bulk:
  for phone in 9876543210 9123456789 8765432100; do
    curl -s -X POST http://127.0.0.1:5000/php_gateway/api/mob_to_full/ \\
      -H "Content-Type: application/json" \\
      --data-raw "{\"mobile_number\":\"$phone\"}"
    echo
  done

Everything is encrypted on the wire. The hosting provider sees only ciphertext.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac as hmac_mod
import json
import secrets
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn
from urllib.parse import parse_qs, urlparse

import requests as http

# Cloudflare publishes AAAA records. Broken IPv6 / hanging getaddrinfo
# shows up as ~20–25s "API" time. Force every DNS lookup to IPv4.
_orig_getaddrinfo = socket.getaddrinfo

def _ipv4_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
    return _orig_getaddrinfo(host, port, socket.AF_INET, type, proto, flags)

socket.getaddrinfo = _ipv4_getaddrinfo

_http = http.Session()
_http.mount("https://", http.adapters.HTTPAdapter(pool_connections=8, pool_maxsize=16, max_retries=0))
_http.mount("http://", http.adapters.HTTPAdapter(pool_connections=8, pool_maxsize=16, max_retries=0))

_pinned_ip: str | None = None


def _pin_working_ipv4(host: str, port: int = 443) -> None:
    """Cloudflare has multiple A records; some POPs black-hole this network
    (~8–20s TCP timeout) while others answer in <200ms. Probe and pin the
    first address that accepts a TCP connection so every API call stays fast."""
    global _pinned_ip
    hostname = urlparse(host).hostname or host
    try:
        ips = [ai[4][0] for ai in _orig_getaddrinfo(hostname, port, socket.AF_INET, socket.SOCK_STREAM)]
    except OSError:
        return
    seen = []
    for ip in ips:
        if ip in seen:
            continue
        seen.append(ip)
        try:
            s = socket.create_connection((ip, port), timeout=2.0)
            s.close()
            _pinned_ip = ip
            break
        except OSError:
            continue
    if not _pinned_ip:
        return

    def _port_num(p):
        if p is None or p == "":
            return port
        try:
            return int(p)
        except (TypeError, ValueError):
            try:
                return socket.getservbyname(str(p))
            except OSError:
                return port

    def _pinned_getaddrinfo(h, p, family=0, type=0, proto=0, flags=0):
        host_s = h.decode() if isinstance(h, (bytes, bytearray)) else h
        if host_s in (hostname, _pinned_ip):
            socktype = type or socket.SOCK_STREAM
            return [(socket.AF_INET, socktype, 6, "", (_pinned_ip, _port_num(p)))]
        return _orig_getaddrinfo(h, p, socket.AF_INET, type, proto, flags)

    socket.getaddrinfo = _pinned_getaddrinfo

# ═══════════════════════════════════════════════════════════
# ── CREDENTIALS (given by admin) ──
# ═══════════════════════════════════════════════════════════
SERVER      = "https://byteinfralabs.com"
API_KEY     = "p32h31DSMkTdvW4YuMwF42XzaujLwW_itH9sU5lAsT4"
ENC_KEY     = "uXx7w1kmtnYTKw2qCV-w_dy4iDaCvBgD"
HMAC_SECRET = "D1QebBVpfNsQk6z2r61UhW5y5_bzow67"
LOCAL_PORT  = 5001
# ═══════════════════════════════════════════════════════════


# ── Stats ──
_lock = threading.Lock()
_stats = {"requests": 0, "success": 0, "errors": 0, "started": time.time()}


def _inc(key):
    with _lock:
        _stats[key] += 1


# ── XOR + HMAC Encryption ──

def _xor(data: bytes, key: str) -> bytes:
    k = key.encode()
    klen = len(k)
    return bytes(b ^ k[i % klen] for i, b in enumerate(data))


def encrypt_body(plain_json: str) -> str:
    encrypted_hex = _xor(plain_json.encode(), ENC_KEY).hex()
    iv = secrets.token_hex(16)
    auth_tag = hashlib.sha256((encrypted_hex + iv).encode()).hexdigest()[:32]
    ts = int(time.time() * 1000)
    nonce = secrets.token_hex(8)
    sig_input = f"{encrypted_hex}:{iv}:{auth_tag}:{ts}:{nonce}"
    sig = hmac_mod.new(HMAC_SECRET.encode(), sig_input.encode(), hashlib.sha256).hexdigest()
    return json.dumps({
        "encrypted": encrypted_hex,
        "iv": iv,
        "authTag": auth_tag,
        "requestSignature": sig,
        "timestamp": ts,
        "nonce": nonce,
    })


def decrypt_body(resp_text: str) -> str:
    try:
        data = json.loads(resp_text)
    except (json.JSONDecodeError, TypeError):
        return resp_text
    if not isinstance(data, dict) or "encrypted" not in data:
        return resp_text
    try:
        raw = bytes.fromhex(data["encrypted"])
        return _xor(raw, ENC_KEY).decode()
    except Exception:
        return resp_text


def _normalize_plain_body(raw: str, content_type: str) -> str:
    """Accept JSON or form-urlencoded and always forward valid JSON.

    curl -d without --data-raw sends application/x-www-form-urlencoded.
    FastAPI then returns json_invalid / Expecting value. Convert here.
    """
    raw = (raw or "").strip()
    if not raw:
        return "{}"
    if raw[:1] in "{[":
        json.loads(raw)  # raise JSONDecodeError if truncated/invalid
        return raw
    parsed = parse_qs(raw, keep_blank_values=True)
    obj = {k: (v[-1] if v else "") for k, v in parsed.items()}
    if obj and ("mobile_number" in obj or "vpa" in obj or "upi_id" in obj):
        return json.dumps(obj)
    raise json.JSONDecodeError("Expecting JSON object", raw, 0)


# ── Tunnel HTTP Handler ──

class TunnelHandler(BaseHTTPRequestHandler):
    """Accepts plain HTTP on localhost, encrypts, forwards to remote server."""

    def do_POST(self):
        _inc("requests")
        t0 = time.time()

        length = int(self.headers.get("Content-Length", 0))
        raw_body = self.rfile.read(length).decode() if length > 0 else "{}"
        try:
            plain_body = _normalize_plain_body(raw_body, self.headers.get("Content-Type", ""))
        except json.JSONDecodeError:
            _inc("errors")
            self._respond(400, json.dumps({
                "status": "error",
                "message": (
                    "Body must be JSON. Example: "
                    '{"mobile_number":"9876543210"}  '
                    "Use: curl -X POST ... -H 'Content-Type: application/json' "
                    "--data-raw '{\"mobile_number\":\"9876543210\"}'"
                ),
            }))
            return

        url = f"{SERVER}{self.path}"
        enc_body = encrypt_body(plain_body)

        try:
            t_http = time.time()
            r = _http.post(
                url,
                data=enc_body,
                headers={
                    "Content-Type": "application/json",
                    "api-key": API_KEY,
                },
                timeout=(8, 90),
            )
            http_ms = int((time.time() - t_http) * 1000)
            decrypted = decrypt_body(r.text)
            ms = int((time.time() - t0) * 1000)

            # Parse status for logging
            try:
                status = json.loads(decrypted).get("status", "?")
            except Exception:
                status = "?"

            _inc("success")
            self._log_req(self.path, plain_body, status, r.status_code, ms, http_ms)
            self._respond(r.status_code, decrypted)

        except http.Timeout:
            _inc("errors")
            self._respond(504, json.dumps({"status": "error", "message": "Server timeout"}))
        except http.ConnectionError as e:
            _inc("errors")
            self._respond(502, json.dumps({"status": "error", "message": f"Connection failed: {e}"}))
        except Exception as e:
            _inc("errors")
            self._respond(502, json.dumps({"status": "error", "message": str(e)}))

    def do_GET(self):
        if "/php_gateway/" in self.path or self.path.rstrip("/").endswith((
            "mob_to_name", "mob_to_upi", "mob_to_full", "upi_to_bank",
        )):
            _inc("requests")
            _inc("errors")
            self._respond(405, json.dumps({
                "status": "error",
                "message": (
                    "Use POST with a JSON body, not GET. Example: "
                    "curl -X POST http://127.0.0.1:%s%s "
                    "-H 'Content-Type: application/json' "
                    "--data-raw '{\"mobile_number\":\"9876543210\"}'"
                    % (LOCAL_PORT, self.path)
                ),
            }))
            return
        _inc("requests")
        t0 = time.time()
        url = f"{SERVER}{self.path}"
        try:
            r = _http.get(url, headers={"api-key": API_KEY}, timeout=(8, 30))
            ms = int((time.time() - t0) * 1000)
            _inc("success")
            self._log_req(self.path, "", "ok", r.status_code, ms)
            self._respond(r.status_code, r.text)
        except Exception as e:
            _inc("errors")
            self._respond(502, json.dumps({"status": "error", "message": str(e)}))

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, api-key")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _respond(self, code: int, body: str):
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        raw = body.encode()
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _log_req(self, path, body, status, http_code, ms, http_ms=None):
        # Extract the key value from the body for display
        try:
            d = json.loads(body)
            item = d.get("mobile_number", d.get("vpa", ""))
        except Exception:
            item = ""
        endpoint = path.rstrip("/").split("/")[-1]
        sym = "✓" if status in ("success", "ok") else "✗" if status == "error" else "·"
        with _lock:
            total = _stats["requests"]
        extra = f" http={http_ms}ms" if http_ms is not None else ""
        print(
            f"  {sym} [{total:>5}] {endpoint:15s} {item:20s} → {status:10s} {http_code} ({ms}ms{extra})",
            flush=True,
        )

    def log_message(self, format, *args):
        pass  # Suppress default access log


class ThreadedHTTPServer(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


# ── Banner ──

BANNER = """
╔══════════════════════════════════════════════════════════════╗
║                 🔐 Encrypted API Tunnel                     ║
╠══════════════════════════════════════════════════════════════╣
║                                                              ║
║  Local:   http://127.0.0.1:{port:<5}                            ║
║  Remote:  {server:48s} ║
║  Mode:    XOR + HMAC-SHA256 (all traffic encrypted)          ║
║                                                              ║
╠══════════════════════════════════════════════════════════════╣
║                                                              ║
║  Make plain curl requests — tunnel encrypts automatically:   ║
║                                                              ║
║  curl -X POST 127.0.0.1:{port}/php_gateway/api/mob_to_full/     ║
║    -H Content-Type:application/json                           ║
║    --data-raw '{{"mobile_number":"9876543210"}}'                ║
║                                                              ║
║  Same for /mob_to_upi/  /mob_to_name/  /upi_to_bank/          ║
║  (upi_to_bank body: {{"vpa":"9876543210@ybl"}})                ║
║                                                              ║
║  Press Ctrl+C to stop                                        ║
╚══════════════════════════════════════════════════════════════╝
"""


def main():
    global SERVER, LOCAL_PORT

    try:
        sys.stdout.reconfigure(line_buffering=True)
        sys.stderr.reconfigure(line_buffering=True)
    except Exception:
        pass

    ap = argparse.ArgumentParser(description="Encrypted API tunnel")
    ap.add_argument("-p", "--port", type=int, default=LOCAL_PORT, help="Local port")
    ap.add_argument("-s", "--server", default=SERVER, help="Remote server URL")
    args = ap.parse_args()

    SERVER = args.server.rstrip("/")
    LOCAL_PORT = args.port

    _pin_working_ipv4(SERVER)
    if _pinned_ip:
        print(f"Pinned Cloudflare IPv4: {_pinned_ip}")

    if "__" in API_KEY or "__" in ENC_KEY or "__" in HMAC_SECRET:
        print("ERROR: Edit tunnel.py and fill in your credentials first:")
        print("  API_KEY     = your api key")
        print("  ENC_KEY     = your encryption key")
        print("  HMAC_SECRET = your hmac secret")
        sys.exit(1)

    # Quick connectivity check
    print("Checking server connectivity...", end=" ", flush=True)
    try:
        r = _http.get(f"{SERVER}/health", timeout=(8, 10))
        if r.ok:
            print(f"OK ({r.json().get('status', '?')})")
        else:
            print(f"Warning: HTTP {r.status_code}")
    except Exception as e:
        print(f"Warning: {e}")
        print("Tunnel will start anyway — requests will fail if server is unreachable.\n")

    print(BANNER.format(port=LOCAL_PORT, server=SERVER))

    server = ThreadedHTTPServer(("127.0.0.1", LOCAL_PORT), TunnelHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        elapsed = int(time.time() - _stats["started"])
        print(f"\n\nTunnel stopped. {_stats['requests']} requests in {elapsed}s "
              f"({_stats['success']} ok, {_stats['errors']} errors)")
        server.shutdown()


if __name__ == "__main__":
    main()
