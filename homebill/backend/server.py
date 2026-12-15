"""Ingress-only HTTP entrypoint. No tokens, user selectors, or open host ports."""
from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen
from urllib.error import URLError
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .store import Problem, Store

STATIC = Path(__file__).resolve().parent.parent / "static"
LOG = logging.getLogger("homebill")


def own_persons(actor):
    token = os.getenv("SUPERVISOR_TOKEN")
    if not token:
        raise Problem("לא ניתן להתחבר ל־Home Assistant כדי לקרוא ישויות Person", 503)
    try:
        request = Request("http://supervisor/core/api/states", headers={"Authorization":"Bearer " + token})
        with urlopen(request, timeout=8) as response:
            states = json.load(response)
    except (URLError, OSError, ValueError):
        raise Problem("לא ניתן לקרוא את ישויות Person מ־Home Assistant", 503) from None
    return [{"entity_id":s["entity_id"],"name":s.get("attributes",{}).get("friendly_name",s["entity_id"]),"user_id":s.get("attributes",{}).get("user_id")}
            for s in states if isinstance(s,dict) and isinstance(s.get("entity_id"),str)
            and s["entity_id"].startswith("person.")]


def decode_name(value):
    try:
        return value.encode("latin-1").decode("utf-8")
    except (UnicodeError, AttributeError):
        return value


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, store, *, trusted_proxy="172.30.32.2", development_user=None, timezone="Asia/Jerusalem"):
        self.store, self.trusted_proxy = store, trusted_proxy
        self.development_user = development_user
        self.timezone = ZoneInfo(timezone)
        if development_user and (address[0] != "127.0.0.1" or os.getenv("SUPERVISOR_TOKEN")):
            raise RuntimeError("Development identity is only allowed on localhost outside Supervisor")
        super().__init__(address, Handler)


class Handler(BaseHTTPRequestHandler):
    server_version = "HomeBill/0.5.10"
    sys_version = ""

    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    def actor(self):
        if self.server.development_user:
            if self.client_address[0] != "127.0.0.1":
                raise Problem("אין גישה", 403)
            identity, name = self.server.development_user, "מפתח מקומי"
        else:
            if self.client_address[0] != self.server.trusted_proxy:
                raise Problem("יש לפתוח את HomeBill מתוך Home Assistant", 403)
            identity = self.headers.get("X-Remote-User-Id", "")
            name = decode_name(self.headers.get("X-Remote-User-Display-Name") or self.headers.get("X-Remote-User-Name", ""))
        return self.server.store.login(identity, name)

    def send(self, status, data, mime="application/json; charset=utf-8"):
        payload = json.dumps(data, ensure_ascii=False).encode() if mime.startswith("application/json") else data
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'self'")
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        self.dispatch("GET")

    def do_POST(self):
        self.dispatch("POST")

    def dispatch(self, method):
        try:
            actor = self.actor()
            url = urlsplit(self.path)
            path = url.path
            store = self.server.store
            if method == "GET" and path == "/api/bootstrap":
                data = store.bootstrap(actor)
                data.update(timezone=str(self.server.timezone), today=datetime.now(self.server.timezone).date().isoformat(), development=bool(self.server.development_user))
                return self.send(200, data)
            if method == "GET" and path == "/api/profile/persons":
                return self.send(200, [{"entity_id":p["entity_id"],"name":p["name"],"linked":bool(p["user_id"]),"own":p["user_id"]==actor} for p in own_persons(actor)])
            if method == "GET" and path.startswith("/api/receipts/"):
                parts = path.strip("/").split("/")
                if len(parts) == 3:
                    image, mime = store.receipt(actor, parts[2])
                    return self.send(200, image, mime)
            if method == "GET" and path.startswith("/api/groups/"):
                parts = path.strip("/").split("/")
                if len(parts) == 4 and parts[3] == "audit":
                    return self.send(200, store.audit(actor, parts[2]))
                if len(parts) == 3:
                    query = parse_qs(url.query)
                    return self.send(200, store.detail(actor, parts[2], query.get("month", [""])[0]))
            if method == "POST" and path in ("/api/command", "/api/profile"):
                if self.headers.get("X-HomeBill") != "1" or self.headers.get("Sec-Fetch-Site") == "cross-site":
                    raise Problem("בקשה לא מורשית", 403)
                if self.headers.get_content_type() != "application/json":
                    raise Problem("נדרש תוכן JSON", 415)
                try:
                    size = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    raise Problem("גודל בקשה לא תקין") from None
                if not 0 < size <= 7_100_000:
                    raise Problem("בקשה ריקה או גדולה מדי", 413)
                try:
                    body = json.loads(self.rfile.read(size))
                except (UnicodeError, json.JSONDecodeError):
                    raise Problem("בקשה לא תקינה") from None
                if path == "/api/profile":
                    if not isinstance(body,dict):
                        raise Problem("נתוני פרופיל לא תקינים")
                    if body.get("kind") == "guest":
                        raise Problem("אורחים נוצרים מתוך הקבוצה בלבד", 400)
                    if body.get("kind") == "person":
                        entities = own_persons(actor)
                        entity = body.get("person_entity")
                        matches=[p for p in entities if p["entity_id"]==entity]
                        if len(matches)!=1:
                            raise Problem("ישות Person לא נמצאה",404)
                        if not matches[0]["user_id"]:
                            raise Problem("לישות Person הזו לא מקושר חשבון Home Assistant")
                        return self.send(200, store.profile_save(actor,body.get("nickname"),entity,matches[0]["user_id"]))
                    raise Problem("סוג פרופיל לא תקין")
                return self.send(200, store.command(actor, body))
            files = {"/": ("index.html", "text/html; charset=utf-8"), "/index.html": ("index.html", "text/html; charset=utf-8"),
                     "/app.js": ("app.js", "text/javascript; charset=utf-8"), "/style.css": ("style.css", "text/css; charset=utf-8")}
            if method == "GET" and path in files:
                file, mime = files[path]
                return self.send(200, (STATIC / file).read_bytes(), mime)
            raise Problem("העמוד לא נמצא", 404)
        except Problem as error:
            self.send(error.status, {"error": error.message})
        except sqlite3.OperationalError:
            LOG.exception("Database operation failed")
            self.send(503, {"error": "השמירה אינה זמינה כרגע. נסו שוב עם אותה פעולה"})
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass
        except Exception:
            LOG.exception("Unexpected request failure")
            self.send(500, {"error": "אירעה תקלה. לא ניתן לאשר שהפעולה הושלמה; נסו שוב עם אותה פעולה"})

    def log_message(self, format, *args):
        LOG.info("%s %s", self.command, args[1] if len(args) > 1 else "")


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    options_path = Path("/data/options.json")
    options = json.loads(options_path.read_text()) if options_path.exists() else {}
    zone = os.getenv("HOMEBILL_TZ") or options.get("timezone", "Asia/Jerusalem")
    development = os.getenv("HOMEBILL_DEV_USER")
    host = "127.0.0.1" if development else "0.0.0.0"
    store = Store(os.getenv("HOMEBILL_DB", "/data/homebill.db"))
    try:
        server = Server((host, int(os.getenv("HOMEBILL_PORT", "8099"))), store, development_user=development, timezone=zone)
    except ZoneInfoNotFoundError:
        raise SystemExit("Invalid timezone in HomeBill options") from None
    LOG.info("HomeBill 0.5.10 listening on %s:%d; timezone=%s", host, server.server_port, zone)
    stop_cleanup = threading.Event()
    def cleanup_loop():
        while not stop_cleanup.is_set():
            try:
                store.cleanup_receipts()
            except Exception:
                LOG.exception("Receipt cleanup failed; will retry")
            stop_cleanup.wait(3600)
    cleaner = threading.Thread(target=cleanup_loop, name="receipt-cleanup", daemon=True)
    cleaner.start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop_cleanup.set()
        cleaner.join(timeout=5)
        server.server_close()


if __name__ == "__main__":
    main()
