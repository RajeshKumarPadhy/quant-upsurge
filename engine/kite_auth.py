"""Daily Kite Connect login.

Kite access tokens expire every morning (around 6 AM IST), so you log in once a
day with ``python run.py login``. It opens the Kite login page; after you log
in, Kite redirects to http://127.0.0.1:<redirect_port>/ where this helper
catches the request_token and swaps it for an access token, saved to
``token_file``. If the redirect can't be caught, paste the redirected URL.
"""
from __future__ import annotations

import json
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

from kiteconnect import KiteConnect

from .clock import IST
from .config import Config


def _catch_request_token(port: int, timeout: int = 300) -> str | None:
    token: dict[str, str] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            qs = parse_qs(urlparse(self.path).query)
            if "request_token" in qs:
                token["value"] = qs["request_token"][0]
                body = b"<h3>Kite login captured. You can close this tab.</h3>"
            else:
                body = b"<h3>No request_token in this URL.</h3>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", port), Handler)
    server.timeout = timeout
    server.handle_request()
    server.server_close()
    return token.get("value")


def login(cfg: Config) -> None:
    if not cfg.api_key or not cfg.api_secret:
        raise SystemExit("Set kite.api_key and kite.api_secret in config.yaml (or KITE_API_KEY / KITE_API_SECRET).")
    kite = KiteConnect(api_key=cfg.api_key)
    url = kite.login_url()
    print(f"Opening Kite login: {url}")
    webbrowser.open(url)
    request_token = None
    try:
        print(f"Waiting for the redirect on http://127.0.0.1:{cfg.redirect_port}/ ...")
        request_token = _catch_request_token(cfg.redirect_port)
    except OSError as e:
        print(f"Could not listen on port {cfg.redirect_port}: {e}")
    if not request_token:
        pasted = input("Paste the full URL you were redirected to: ").strip()
        request_token = parse_qs(urlparse(pasted).query).get("request_token", [pasted])[0]
    session = kite.generate_session(request_token, api_secret=cfg.api_secret)
    cfg.token_file.write_text(
        json.dumps({"access_token": session["access_token"], "saved_at": datetime.now(IST).isoformat()})
    )
    try:
        cfg.token_file.chmod(0o600)
    except OSError:
        pass
    print(f"Logged in as {session.get('user_id')}. Token saved to {cfg.token_file}.")


def load_kite(cfg: Config) -> KiteConnect | None:
    """Return an authenticated client, or None if there's no valid token for today."""
    if not cfg.token_file.exists():
        return None
    data = json.loads(cfg.token_file.read_text())
    kite = KiteConnect(api_key=cfg.api_key)
    kite.set_access_token(data["access_token"])
    try:
        kite.profile()
    except Exception:
        return None
    return kite
