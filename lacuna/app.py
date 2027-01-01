"""Webserver: Oberfläche, JSON-Schnittstelle, Fernzugriff über Tailscale.

Sicherheit:
- Standard: nur 127.0.0.1. Fremde Webseiten kommen nicht heran (Host-Prüfung gegen DNS-Rebinding,
  Pflicht-Kopfzeile bei Änderungen, Origin-Prüfung, strenge Content-Security-Policy).
- Fernzugriff nur auf Wunsch, nur über die Tailscale-Adresse und nur mit Zugangsschlüssel.
"""

import functools
import gzip
import hashlib
import hmac
import html
import ipaddress
import json
import os
import re
import socket
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer as _TServer

from . import __version__, backups, browser, download, hw, i18n, llama, plat, recommend, sandbox, store, updates
from .i18n import tr


class ThreadingHTTPServer(_TServer):
    # Unter Windows erlaubt SO_REUSEADDR, einen schon belegten Port ein zweites Mal zu binden:
    # dann liefen zwei Lacuna-Agent-Instanzen gleichzeitig. Daher dort abschalten.
    # Unter macOS und Linux ist es dagegen nötig (sonst scheitert ein Neustart kurz nach dem Beenden) und unschädlich.
    allow_reuse_address = os.name != "nt"
    daemon_threads = True

WEBDIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
DOCSDIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs")


# ---------------------------------------------------------------- Fernzugriff

class Remote:
    def __init__(self):
        self.server, self.ip, self.error = None, "", ""
        self._cache = (0.0, {})
        self._lock, self._asking = threading.Lock(), threading.Lock()

    def tailscale(self) -> dict:
        """Adresse und Name im Tailscale-Netz. Älter als 30 s: Der letzte Stand gilt weiter, während im Hintergrund neu gefragt
        wird. So wartet kein Seitenaufruf auf ein Tailscale, das gerade nicht antwortet."""
        at, info = self._cache
        if info and time.monotonic() - at > 30 and not self._asking.locked():
            threading.Thread(target=self.refresh, daemon=True).start()
        return info or self.refresh()

    def refresh(self) -> dict:
        began = time.monotonic()
        with self._asking:
            if self._cache[1] and self._cache[0] >= began:      # eine andere Anfrage war schneller
                return self._cache[1]
            info = self._ask_tailscale()
            self._cache = (time.monotonic(), info)
            return info

    @staticmethod
    def _ask_tailscale() -> dict:
        info = {"installed": False, "ip": "", "dns": ""}
        exe = plat.tailscale_exe()
        if exe:
            info["installed"] = True
            code, out = hw.run([exe, "ip", "-4"], 8)
            if code == 0 and out.strip():
                info["ip"] = out.split()[0]
            code, out = hw.run([exe, "status", "--json"], 8)
            try:
                info["dns"] = json.loads(out)["Self"]["DNSName"].rstrip(".").lower()
            except (ValueError, KeyError, TypeError):
                pass
        if not info["ip"]:
            try:
                for a in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                    if ipaddress.ip_address(a[4][0]) in ipaddress.ip_network("100.64.0.0/10"):
                        info["ip"] = a[4][0]
            except (OSError, ValueError):
                pass
        return info

    def watch(self, every: float = 60.0) -> None:
        """Holt den Fernzugriff nach, wenn Tailscale beim Start noch nicht bereit war (Autostart) oder die Adresse wechselt."""
        while True:
            time.sleep(every)
            try:
                if store.get()["remote"]["enabled"]:
                    ip = self.tailscale()["ip"]
                    if ip and (not self.server or ip != self.ip):
                        self.apply()
            except Exception:      # noqa: BLE001  (dieser Wächter darf nie enden)
                pass

    def host_ok(self, hostname: str) -> bool:
        """Darf diese Adresse in der Host-Kopfzeile stehen? (Schutz vor DNS-Rebinding fremder Webseiten.)
        Erlaubt: lokal, die eigene Tailscale-Adresse und -Namen (auch der kurze Rechnername) und eigene Zusatzadressen.
        Eine fremde Webseite kann keinen dieser Namen für sich beanspruchen."""
        hostname = hostname.lower().strip(".")
        if hostname in {"localhost", "127.0.0.1", "::1"} or hostname in self.allowed_hosts():
            return True
        try:
            ip = ipaddress.ip_address(hostname)
            return ip in ipaddress.ip_network("100.64.0.0/10") or ip in ipaddress.ip_network("fd7a:115c:a1e0::/48")
        except ValueError:
            pass
        if hostname.endswith(".ts.net"):
            return True       # Tailscale-Namen zeigen nur auf 100.x-Adressen; der Zugang ist ohnehin durch Passwort geschützt
        short = {socket.gethostname().lower()}
        dns = self.tailscale()["dns"]
        if dns:
            short.add(dns.split(".")[0])
        return hostname in short

    def allowed_hosts(self) -> set:
        hosts = {h.lower() for h in store.get()["remote"]["extra_hosts"]}
        ts = self.tailscale()
        return hosts | {x for x in (ts["ip"], ts["dns"]) if x}

    def apply(self) -> None:
        with self._lock:
            cfg = store.get()
            want, port = cfg["remote"]["enabled"], cfg["ui_port"]
            ip = (self.refresh() if want and not self.server else self.tailscale())["ip"] if want else ""
            if self.server and (not want or ip != self.ip):
                self.server.shutdown()
                self.server.server_close()
                self.server, self.ip = None, ""
            self.error = ""
            if want and not self.server:
                if not ip:
                    self.error = tr("Keine Tailscale-Adresse gefunden. Ist Tailscale installiert und angemeldet?")
                    return
                try:
                    self.server = ThreadingHTTPServer((ip, port), Handler)
                    self.server.daemon_threads = True
                except OSError as e:
                    self.error = tr("Port {0} auf {1} nicht verfügbar: {2}", port, ip, e)
                    return
                self.ip = ip
                threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def info(self, local: bool = True) -> dict:
        """Zustand des Fernzugriffs. Schlüssel und Adresse mit Schlüssel nur am Rechner selbst."""
        cfg = store.get()["remote"]
        ts = self.tailscale()
        host = ts["dns"] or ts["ip"]
        port = store.get()["ui_port"]
        return {"enabled": cfg["enabled"], "listening": bool(self.server), "error": self.error,
                "tailscale": ts, "downgrade_class3": cfg["downgrade_class3"], "extra_hosts": cfg["extra_hosts"],
                "token": cfg["token"] if local else "",
                "url": ("http://%s:%d/?token=%s" % (host, port, urllib.parse.quote(cfg["token"], safe=""))) if host and local else ""}


REMOTE = Remote()


# ---------------------------------------------------------------- HTTP

_REMOTE_WRITE = re.compile(r"/api/(groups|groups/\w+|chats|chats/\w+|chats/\w+/send|runs/\w+/approve|runs/\w+/stop|runs/\w+/answer|agents/\w+/browser/input)")
_REMOTE_DENY_GET = re.compile(r"/api/(audit|hf/.*|jobs|local/log|recommend)")


def _remote_allowed(method: str, path: str) -> bool:
    if method == "GET":
        return not _REMOTE_DENY_GET.fullmatch(path)
    return bool(_REMOTE_WRITE.fullmatch(path))


_FAILS: dict = {}        # IP -> Zeitpunkte falscher Eingaben
_OLD_COOKIES: dict = {}  # IP -> Prüfsummen falscher Cookies, die schon gezählt sind
_LOGIN_LOCK = threading.Lock()


def _failed(ip: str) -> None:
    _FAILS.setdefault(ip, []).append(time.time())


def _login(ip: str, given: str, cookie: bool = False) -> str:
    """„ok“, „falsch“ oder „gesperrt“. Prüfen und Zählen geschehen in einem Zug, damit gleichzeitige Anfragen die Sperre nicht umgehen.
    Ein altes Cookie nach einem Passwortwechsel zählt nur einmal, verschiedene Cookies zählen wie falsche Passwörter."""
    with _LOGIN_LOCK:
        if _locked(ip):
            return "gesperrt"
        if given and _eq(given, store.get()["remote"]["token"]):
            return "ok"
        if cookie:
            seen, mark = _OLD_COOKIES.setdefault(ip, set()), hashlib.sha256(given.encode("utf-8", "replace")).digest()[:8]
            if mark in seen:
                return "falsch"
            if len(seen) < 1000:
                seen.add(mark)
        _failed(ip)
    store.audit("remote_login_failed", client=ip)
    return "falsch"


def _locked(ip: str, limit: int = 5, window: float = 300.0) -> bool:
    now = time.time()
    _FAILS[ip] = [t for t in _FAILS.get(ip, []) if now - t < window]
    return len(_FAILS[ip]) >= limit


LOGIN_PAGE = """<!DOCTYPE html><html lang="{{lang}}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Lacuna Agent</title><link rel="icon" href="/icon.png"><style>
body{margin:0;min-height:100vh;display:grid;place-items:center;background:#f4f6f8;font:16px system-ui,sans-serif;color:#1c2430}
@media(prefers-color-scheme:dark){body{background:#16191d;color:#e8ecf1}form{background:#20252b!important;border-color:#2e353d!important}input{background:#16191d!important;color:inherit!important;border-color:#3a424b!important}}
form{background:#fff;border:1px solid #e3e7ec;border-radius:18px;padding:28px;width:min(360px,88vw);box-shadow:0 8px 30px rgba(16,24,40,.08)}
img{width:56px;height:56px;border-radius:14px}h1{font-size:20px;margin:12px 0 4px}p{margin:0 0 16px;color:#6b7683;font-size:14px}
input{width:100%;box-sizing:border-box;padding:12px 14px;font-size:16px;border:1px solid #d5dbe2;border-radius:12px;margin-bottom:12px}
button{width:100%;padding:12px;font-size:16px;font-weight:600;color:#fff;background:#00b96b;border:0;border-radius:12px}
.err{color:#d6453d;font-size:14px;margin:-4px 0 12px}.err[hidden]{display:none}
</style></head><body><form method="post" action="/login" autocomplete="on">
<img src="/icon.png" alt=""><h1>Lacuna Agent</h1><p>{{sub}}</p>
<input type="password" name="password" placeholder="{{pw}}" autofocus required autocomplete="current-password">
<div class="err" {{hide}}>{{msg}}</div><button type="submit">{{btn}}</button></form></body></html>"""


_PROXY_HEADERS = ("X-Forwarded-For", "X-Forwarded-Host", "X-Forwarded-Proto", "X-Real-IP", "Forwarded", "Via",
                  "Tailscale-User-Login", "Tailscale-User-Name", "CF-Connecting-IP", "CF-Ray")


def _eq(a: str, b: str) -> bool:
    """Konstante Zeit, auch mit Nicht-ASCII-Zeichen (hmac.compare_digest wirft bei str mit Umlauten)."""
    return hmac.compare_digest((a or "").encode("utf-8", "replace"), (b or "").encode("utf-8", "replace"))


MAX_BODY, MAX_BODY_UNKNOWN = 12_000_000, 4096      # Bytes; Unbekannte schicken höchstens das Anmeldeformular


@functools.lru_cache(maxsize=64)
def _web_file(path: str, _mtime: int, _size: int) -> tuple:
    """(Inhalt, gepackt oder None, Kennung) einer Datei der Oberfläche. Neu gelesen wird sie erst nach einer Änderung."""
    with open(path, "rb") as f:
        raw = f.read()
    packed = gzip.compress(raw, 6, mtime=0) if path.endswith((".js", ".css", ".html")) else None
    return raw, packed, '"%s"' % hashlib.sha256(raw).hexdigest()[:20]


class Handler(BaseHTTPRequestHandler):
    timeout = 60         # s ohne ein Byte: Verbindung schließen, sonst binden hängende Gegenstellen für immer einen Thread
    _raw = None          # bereits gelesener Anfragetext (siehe dispatch)
    server_version = "LacunaAgent/" + __version__

    def log_message(self, fmt, *args):
        pass

    # --- Antworten
    def send_json(self, obj, code=200, headers=None):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8", "replace")
        self.send_bytes(body, "application/json; charset=utf-8", code, headers)

    def send_bytes(self, body: bytes, ctype: str, code=200, headers=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if "Cache-Control" not in (headers or {}):
            self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        # „same-origin“ statt „no-referrer“: Letzteres lässt Browser bei POST „Origin: null“ senden, und das scheitert an der Herkunftsprüfung.
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                         "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def json_body(self) -> dict:
        n = max(0, int(self.headers.get("Content-Length") or 0))      # negativ würde bis zum Verbindungsende lesen
        if n > 10_000_000:
            raise ApiError(tr("Anfrage zu groß"), 413)
        if not n:
            return {}
        try:
            data = json.loads(self._raw if self._raw is not None else self.rfile.read(n))
        except ValueError:
            raise ApiError(tr("Kein gültiges JSON"))
        return data if isinstance(data, dict) else {}

    # --- Zugriffsschutz
    @property
    def loopback(self) -> bool:
        ip = self.client_address[0]
        if any(self.headers.get(k) for k in _PROXY_HEADERS):
            return False                      # kommt über einen Proxy auf diesem Rechner: nicht vertrauen
        if ip in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
            return True
        # Aufruf der eigenen Tailscale-Adresse am selben Rechner: Quelle und Ziel sind dieselbe Adresse.
        # Das lässt sich von außen nicht vortäuschen, denn Antworten gingen sonst an den eigenen Rechner.
        # Ausnahme: Unter Linux erreicht auch eine Sandbox mit Internet diese Adresse. Gibt es so einen Agenten, gilt das nicht.
        if plat.IS_LINUX and any(a.get("sandbox") and a.get("sandbox_net") for a in store.get()["agents"]):
            return False
        try:
            return ip == self.request.getsockname()[0]
        except OSError:
            return False

    def _cookie_token(self) -> str:
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "la_token":
                return v
        return ""

    def _given_token(self) -> tuple:
        """(Schlüssel der Anfrage, ausdrücklich angegeben statt aus dem Cookie)"""
        explicit = self.query.get("token") or (self.headers.get("Authorization") or "").removeprefix("Bearer ").strip()
        return explicit or self._cookie_token(), bool(explicit)

    def _known(self) -> bool:
        given, _ = self._given_token()
        return self.loopback or bool(given) and not _locked(self.client_address[0]) and _eq(given, store.get()["remote"]["token"])

    def check_access(self, method: str, query: dict) -> bool:
        host = (self.headers.get("Host") or "").lower()
        hostname = host[1:host.index("]")] if host.startswith("[") and "]" in host else host.split(":")[0]
        if not REMOTE.host_ok(hostname):
            store.audit("host_denied", host=hostname[:80], where="access", client=self.client_address[0])
            self.send_json({"error": tr("Host nicht erlaubt: {0}. Erlaubt sind localhost, die Tailscale-Adresse und der Tailscale-Name dieses Rechners.", hostname[:80])}, 403)
            return False
        if method != "GET":
            if self.headers.get("X-Lacuna") != "1":
                self.send_json({"error": tr("Kopfzeile X-Lacuna fehlt")}, 403)
                return False
            origin = self.headers.get("Origin")
            if origin and urllib.parse.urlparse(origin).netloc.lower() != host:
                self.send_json({"error": tr("Fremder Ursprung")}, 403)
                return False
        if self.loopback:
            return True
        if method == "GET" and urllib.parse.urlparse(self.path).path == "/icon.png":
            return True                          # Symbol für die Anmeldeseite
        given, explicit = self._given_token()
        result = _login(self.client_address[0], given, cookie=not explicit) if given else "falsch"
        if result == "gesperrt":
            self.send_bytes(tr("Zu viele Versuche. Bitte in ein paar Minuten erneut probieren.").encode(), "text/plain; charset=utf-8", 429)
            return False
        if result != "ok":
            if method == "GET" and not urllib.parse.urlparse(self.path).path.startswith("/api/"):
                self.send_login()               # im Browser: Eingabemaske statt nackter Fehlermeldung
            else:
                self.send_bytes(tr("Zugriff nur mit Zugangsschlüssel.").encode(), "text/plain; charset=utf-8", 401)
            return False
        if query.get("token"):       # Schlüssel einmal übergeben, danach Cookie
            self.give_cookie(given)
            return False
        return True

    def give_cookie(self, token: str):
        store.audit("remote_login", client=self.client_address[0])
        self.send_response(302)
        self.send_header("Location", "/")
        self.send_header("Set-Cookie", "la_token=%s; HttpOnly; SameSite=Strict; Path=/; Max-Age=31536000" % token)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def send_login(self, message: str = "", code: int = 401):
        page = LOGIN_PAGE.replace("{{lang}}", i18n.lang()).replace("{{sub}}", html.escape(tr("Zugang nur mit Passwort.")))
        page = page.replace("{{pw}}", html.escape(tr("Passwort"))).replace("{{btn}}", html.escape(tr("Anmelden")))
        page = page.replace("{{msg}}", html.escape(message)).replace("{{hide}}", "" if message else "hidden")
        self.send_bytes(page.encode("utf-8"), "text/html; charset=utf-8", code)

    def do_login(self):
        """Eingabemaske: Passwort per Formular senden, bei Erfolg Cookie setzen."""
        ip = self.client_address[0]
        if _locked(ip):                       # vor dem Lesen des Formulars
            return self.send_login(tr("Zu viele Versuche. Bitte in ein paar Minuten erneut probieren."), 429)
        n = min(int(self.headers.get("Content-Length") or 0), 4096)
        raw = self._raw if self._raw is not None else self.rfile.read(n)
        form = urllib.parse.parse_qs(raw[:4096].decode("utf-8", "replace"))
        given = (form.get("password") or [""])[0].strip()
        if _login(ip, given) == "ok":
            return self.give_cookie(given)
        self.send_login(tr("Das Passwort stimmt nicht."), 401)

    # --- Verteilung
    def dispatch(self, method: str):
        try:
            u = urllib.parse.urlparse(self.path)
        except ValueError:
            return self.send_error(400)
        query = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        self.query = query
        # Anfragetext sofort ganz lesen: Antwortet der Server (zum Beispiel mit 403), ohne ihn gelesen zu haben, bricht Windows
        # die Verbindung ab, bevor der Client die Antwort liest.
        self._raw = None
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if method != "GET" and 0 < n <= (MAX_BODY if n <= MAX_BODY_UNKNOWN or self._known() else MAX_BODY_UNKNOWN):
            self._raw = self.rfile.read(n)
        if u.path == "/login" and method == "POST" and not self.loopback:
            host = (self.headers.get("Host") or "").lower().split(":")[0]
            origin = self.headers.get("Origin")
            if not REMOTE.host_ok(host):
                store.audit("host_denied", host=host[:80], where="login", client=self.client_address[0])
                return self.send_json({"error": tr("Anmeldung: Adresse nicht erlaubt ({0}).", host[:80])}, 403)
            if origin and urllib.parse.urlparse(origin).netloc.lower() != (self.headers.get("Host") or "").lower():
                store.audit("origin_denied", origin=origin[:80], host=host[:80], where="login", client=self.client_address[0])
                return self.send_json({"error": tr("Anmeldung: Herkunft der Seite stimmt nicht ({0}).", origin[:80])}, 403)
            return self.do_login()
        if not self.check_access(method, query):
            return
        path = u.path
        if not self.loopback and not _remote_allowed(method, path):
            # Fernzugriff darf chatten und Freigaben erteilen, aber keine Einstellungen ändern
            # (Agenten, Modelle, Programmpfade, Autostart, Protokoll).
            return self.send_json({"error": tr("Das geht nur am Rechner selbst.")}, 403)
        try:
            if path.startswith("/api/"):
                for m, rx, fn in ROUTES:
                    mt = rx.fullmatch(path) if m == method else None
                    if mt:
                        return fn(self, *[urllib.parse.unquote(g) for g in mt.groups()])
                raise ApiError(tr("Nicht gefunden"), 404)
            if method != "GET":
                raise ApiError(tr("Nicht erlaubt"), 405)
            self.static(path)
        except ApiError as e:
            self.send_json({"error": str(e)}, e.code)
        except (ConnectionError, TimeoutError):
            pass
        except (ValueError, TypeError) as e:
            self.send_json({"error": tr("Ungültige Eingabe: {0}", e)}, 400)
        except Exception as e:      # noqa: BLE001
            traceback.print_exc(file=sys.stderr) if sys.stderr else None
            try:
                self.send_json({"error": "%s: %s" % (type(e).__name__, e)}, 500)
            except OSError:
                pass

    do_GET = lambda self: self.dispatch("GET")        # noqa: E731
    do_POST = lambda self: self.dispatch("POST")      # noqa: E731
    do_PUT = lambda self: self.dispatch("PUT")        # noqa: E731
    do_DELETE = lambda self: self.dispatch("DELETE")  # noqa: E731

    def static(self, path: str):
        base, headers = WEBDIR, None
        if path == "/handbuch":        # mit Schrägstrich, sonst finden die Bilder ihren Pfad nicht
            return self.send_bytes(b"", "text/plain", 301, {"Location": "/handbuch/"})
        if path.startswith("/handbuch/"):
            # Handbuch aus dem Ordner „docs“ neben dem Programm: nur HTML, PDF und PNG-Bilder
            base = DOCSDIR
            # ohne Dateiname: das Handbuch in der Sprache der Oberfläche (Deutsch oder Englisch)
            rel = path[len("/handbuch/"):] or ("LacunaAgent-Manual.html" if i18n.lang() == "en" else "LacunaAgent-Handbuch.html")
            if not rel.lower().endswith((".html", ".pdf", ".png")):
                raise ApiError(tr("Nicht gefunden"), 404)
            if rel.lower().endswith(".pdf"):
                headers = {"Content-Disposition": 'attachment; filename="%s"' % os.path.basename(rel)}
        else:
            rel = "index.html" if path in ("", "/") else path.lstrip("/")
        if "\\" in rel or ":" in rel:            # Netzwerk- und Laufwerkspfade gar nicht erst ansehen
            raise ApiError(tr("Nicht gefunden"), 404)
        full = os.path.realpath(os.path.join(base, rel))
        if not full.startswith(os.path.realpath(base) + os.sep) or not os.path.isfile(full):
            raise ApiError(tr("Nicht gefunden"), 404)
        st = os.stat(full)
        raw, packed, tag = _web_file(full, st.st_mtime_ns, st.st_size)
        headers = {**(headers or {}), "Cache-Control": "no-cache", "ETag": tag, "Vary": "Accept-Encoding"}      # vor jeder Nutzung nachfragen
        if self.headers.get("If-None-Match") == tag:
            return self.send_bytes(b"", plat.content_type(full), 304, headers)
        if packed and "gzip" in (self.headers.get("Accept-Encoding") or ""):
            raw, headers["Content-Encoding"] = packed, "gzip"
        self.send_bytes(raw, plat.content_type(full), headers=headers)


# Die Teile der Schnittstelle stehen in api/. Sie kommen erst hier, weil sie REMOTE von oben brauchen.
from . import api      # noqa: E402,F401
from .api.base import ApiError, ROUTES, WINDOW_GONE, _HEARTBEAT      # noqa: E402
from .api.system import _stop_heavy, busy      # noqa: E402


# ---------------------------------------------------------------- Start

def _window_open(proc) -> bool:
    return proc.poll() is None or time.time() - _HEARTBEAT[0] < WINDOW_GONE


def _show(url: str, window: bool):
    """Öffnet Programmfenster oder Browser. Gibt den Fensterprozess zurück, falls es einen gibt."""
    import webbrowser
    from . import winicon
    from . import window as win
    if window:
        proc = win.open_window(url)
        if proc:
            winicon.apply()
            return proc
    webbrowser.open(url)
    return None


def serve(port: int = 0, open_browser: bool = True, window: bool = False) -> None:
    threading.Thread(target=sandbox.net_status, daemon=True).start()      # Linux: Proben vorab, nicht erst im ersten Seitenaufruf
    cfg = store.load()
    port = port or cfg["ui_port"]
    url = "http://127.0.0.1:%d/" % port
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except OSError:
        try:
            with urllib.request.urlopen(url + "api/ping", timeout=3):
                if open_browser:
                    started = time.time()
                    proc = _show(url, window)    # läuft schon: nur ein Fenster dazu öffnen
                    if proc:
                        proc.wait()
                        if time.time() - started > 3:     # echtes Fenster (kein Übergeben an ein offenes): nach Schließen beenden
                            req = urllib.request.Request(url + "api/window-closed", data=b"{}", method="POST",
                                                         headers={"X-Lacuna": "1", "Content-Type": "application/json"})
                            try:
                                urllib.request.urlopen(req, timeout=5).close()
                            except OSError:
                                pass
                        from . import winicon
                        winicon.finish()      # Läuft das Programm schon, endet dieser Aufruf sofort: vorher das Symbol setzen
                return
        except OSError:
            raise SystemExit(tr("Port {0} ist belegt. In {1} lässt sich ein anderer Port einstellen.", port, store.CONFIG_PATH))
    srv.daemon_threads = True
    threading.Thread(target=hw.graphics_once, daemon=True).start()      # Grafikkarte: einmal beim Start lesen
    threading.Thread(target=REMOTE.refresh, daemon=True).start()          # Tailscale fragen, bevor die Einstellungen es brauchen
    recommend.preload(download.hf_trending)     # Modell-Empfehlungen: nur hier, einmal je Programmstart
    browser.OWN_PORTS.add(port)            # auch mit --port: Dort hat kein Agentenbrowser etwas zu suchen
    if threading.current_thread() is threading.main_thread():
        import signal

        def _term(*_a):            # kill / Abmelden / Schließen des Terminals: llama-server nicht verwaist zurücklassen
            llama.MANAGER.stop()
            browser.stop_all()
            os._exit(0)
        for sig in ("SIGTERM", "SIGHUP"):
            if hasattr(signal, sig):
                try:
                    signal.signal(getattr(signal, sig), _term)
                except (ValueError, OSError):
                    pass
    REMOTE.apply()
    threading.Thread(target=REMOTE.watch, daemon=True).start()
    if sys.stdout:
        print(tr("Lacuna Agent läuft auf {0} (Beenden: Strg+C)", url))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    threading.Thread(target=llama.devices, daemon=True).start()      # Grafikkarten vorab abfragen, sonst wartet die erste Seite darauf
    threading.Thread(target=llama.MANAGER.preload, daemon=True).start()      # Modell beim Start laden, wenn eingestellt
    backups.prune()                                                          # abgelaufene Sicherungen löschen
    updates.start_background()                                               # Update-Prüfung nur, wenn eingeschaltet (höchstens täglich)
    proc = _show(url, window) if open_browser else None
    try:
        if window and proc:
            # Edge übergibt ein neues Fenster manchmal an einen noch laufenden Prozess und beendet sich sofort.
            # Daher zählt nicht nur der Prozess: Solange die Oberfläche sich meldet, ist das Fenster offen.
            _HEARTBEAT[0] = time.time()
            while _window_open(proc):
                time.sleep(1)
                if _window_open(proc):
                    continue
                # Fenster zu: Optimierung und Modellserver sofort stoppen; beenden, sobald sonst nichts mehr läuft
                # (Fernzugriff an, Agent aktiv oder Download hält es offen). Öffnet jemand das Fenster wieder, geht es weiter.
                _stop_heavy()
                while busy() and not _window_open(proc):
                    time.sleep(2)
        else:
            while True:
                time.sleep(3600)
    except KeyboardInterrupt:
        pass
    finally:
        llama.MANAGER.stop()
        browser.stop_all()
        srv.shutdown()
