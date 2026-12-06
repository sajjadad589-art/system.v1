#!/usr/bin/env python3
"""Temporary read-only browser preview. No public port, router or job routes."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import IPv4Address
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

PROJECT = "isp_maram_restore_v1"
NETWORK = PROJECT + "_default"
HOST = "127.0.0.1"
PORT = 18317
ORIGIN = f"http://{HOST}:{PORT}"
LIVE = "https://isp-weld.vercel.app/"
OLD = b"https://varccsjoydhlfazaizqs.supabase.co"
BLOB = "0cbea8d0af8df3a5ac76a3a677f064f8b3ab6305"
TABLES = frozenset("/rest/v1/" + x for x in (
    "packages subscribers subscriptions payments router_commands audit_logs routers "
    "settings profiles user_invites router_status_events"
).split())
RESOLVER = "/rest/v1/rpc/resolve_login_email"
LIMIT = 8 * 1024 * 1024

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_a, **_k):
        return None

client = build_opener(ProxyHandler({}), NoRedirect())

def docker(*args):
    out = subprocess.check_output(["docker", *args], stderr=subprocess.DEVNULL, timeout=10)
    return json.loads(out)[0]

def internal(service, port):
    d = docker("inspect", f"{PROJECT}-{service}-1")
    labels, net = d["Config"]["Labels"], d["NetworkSettings"]
    if (labels.get("com.docker.compose.project") != PROJECT
            or labels.get("com.docker.compose.service") != service
            or set(net["Networks"]) != {NETWORK}
            or any((net.get("Ports") or {}).values())
            or not d["State"]["Running"]):
        raise ValueError("Unexpected Docker container")
    ip = IPv4Address(net["Networks"][NETWORK]["IPAddress"])
    if not ip.is_private or ip.is_loopback:
        raise ValueError("Unexpected network address")
    return f"http://{ip}:{port}"

def patch_page(raw, key):
    digest = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\x00" + raw).hexdigest()
    if digest != BLOB:
        raise ValueError("The live page no longer matches the approved GitHub release")
    m = re.search(rb"const SUPABASE_KEY=['\"](sb_publishable_[A-Za-z0-9_-]+)['\"]", raw)
    if not m or OLD not in raw:
        raise ValueError("Expected browser configuration not found")
    html = raw.replace(OLD, ORIGIN.encode()).replace(m[1], key.encode())
    if b"varccsjoydhlfazaizqs.supabase.co" in html:
        raise ValueError("Old service address remains")
    return html

def route(method, parts):
    p = parts.path
    if method == "GET" and p in TABLES:
        return "rest", p[len("/rest/v1"):]
    if method == "POST" and p == RESOLVER and not parts.query:
        return "rest", p[len("/rest/v1"):]
    if method == "POST" and (
            (p == "/auth/v1/token" and parts.query in (
                "grant_type=password", "grant_type=refresh_token"))
            or (p == "/auth/v1/logout" and not parts.query)):
        return "auth", p[len("/auth/v1"):]
    return None

def handler(html, key, origins):
    class Preview(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(12)
            super().setup()
        def log_message(self, *_args):
            pass
        def send(self, status, payload, kind="application/json"):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy",
                "default-src 'self'; script-src 'self' 'unsafe-inline'; "
                "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
                "connect-src 'self'; worker-src 'none'; object-src 'none'; "
                "frame-ancestors 'none'; form-action 'self'; base-uri 'none'")
            self.end_headers()
            if payload:
                self.wfile.write(payload)
        def do_GET(self):
            self.dispatch()
        def do_POST(self):
            self.dispatch()
        def dispatch(self):
            if (self.headers.get_all("Host") != [f"{HOST}:{PORT}"]
                    or self.headers.get("Origin") not in (None, ORIGIN)
                    or self.headers.get("Sec-Fetch-Site") not in (None, "none", "same-origin")
                    or (self.command == "POST" and self.headers.get("Origin") != ORIGIN)):
                return self.send(403, b'{"message":"Local preview only"}')
            try:
                parts = urlsplit(self.path)
                if parts.scheme or parts.netloc or parts.fragment:
                    return self.send(400, b'{}')
                if self.command == "GET" and parts.path in ("/", "/index.html"):
                    return self.send(200, html, "text/html; charset=utf-8")
                target = route(self.command, parts)
                if not target:
                    return self.send(404, b'{"message":"Not available in the read-only preview"}')
                if self.headers.get("apikey") != key:
                    return self.send(401, b'{"message":"Invalid preview client key"}')
                service, path = target
                body = None
                headers = {"Accept": "application/json", "apikey": key,
                           "Authorization": self.headers.get("Authorization", "Bearer " + key)}
                if self.command == "POST":
                    if self.headers.get("Transfer-Encoding"):
                        return self.send(400, b'{}')
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 0 <= length <= 16384:
                        return self.send(413, b'{}')
                    body = self.rfile.read(length)
                    headers["Content-Type"] = "application/json"
                if parts.path == "/auth/v1/logout":
                    path += "?scope=local"
                elif parts.query:
                    path += "?" + parts.query
                req = Request(origins[service] + path, data=body,
                              method=self.command, headers=headers)
                try:
                    upstream = client.open(req, timeout=8)
                except HTTPError as err:
                    upstream = err
                with upstream as res:
                    status = res.code
                    payload = res.read(LIMIT + 1)
                if 300 <= status < 400 or len(payload) > LIMIT:
                    return self.send(502, b'{"message":"Preview response rejected"}')
                return self.send(status, payload)
            except (URLError, TimeoutError, ValueError, OSError):
                if not self.wfile.closed:
                    try:
                        self.send(502, b'{"message":"Private Maram service unavailable"}')
                    except OSError:
                        pass
    return Preview

def main():
    step = "original page check"
    try:
        with client.open(LIVE, timeout=15) as page:
            raw = page.read(1024 * 1024 + 1)
        step = "isolated Maram services"
        if docker("network", "inspect", NETWORK)["Internal"] is not True:
            raise ValueError("Missing private network")
        origins = {"auth": internal("auth", 9999), "rest": internal("rest", 3000)}
        lines = Path("/opt/isp-maram-restore-v1/.env").read_text().splitlines()
        keys = [s.split("=", 1)[1].strip() for s in lines if s.startswith("ANON_KEY=")]
        if len(keys) != 1 or not re.fullmatch(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", keys[0]):
            raise ValueError("Invalid public key")
        key = keys[0]
        p = key.split(".")[1]
        if json.loads(base64.urlsafe_b64decode(p + "=" * (-len(p) % 4))).get("role") != "anon":
            raise ValueError("Expected an anon key only")
        step = "pinned release binding"
        html = patch_page(raw, key)
        step = "local listener"
        uid, gid = int(os.environ["SUDO_UID"]), int(os.environ["SUDO_GID"])
        if uid == 0 or gid == 0:
            raise ValueError("Run under sudo from the Maram user")
        os.setgroups([])
        os.setgid(gid)
        os.setuid(uid)
        with ThreadingHTTPServer((HOST, PORT), handler(html, key, origins)) as server:
            server.timeout = 1
            print(f"ISP_PREVIEW_READY: {ORIGIN}/ (15 minutes; Ctrl+C closes it)", flush=True)
            stop = time.monotonic() + 900
            while time.monotonic() < stop:
                server.handle_request()
    except KeyboardInterrupt:
        return
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        raise SystemExit(f"ISP_PREVIEW_FAILED: {step}")

if __name__ == "__main__":
    main()
