"""Webserver: Anmeldung, Fernzugriff, Oberfläche und Meldungen."""

import http.client
import json
import os
import re
import threading
import time
import unittest
import unittest.mock
from http.server import ThreadingHTTPServer

import support      # noqa: F401  (muss vor lacuna stehen)
from support import Base
from lacuna import app, plat, store, focuswin, toast      # noqa: E402


# ---------------------------------------------------------------- Server

class ServerTests(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        cls.srv.daemon_threads = True
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.sport = cls.srv.server_address[1]

    def req(self, method, path, body=None, headers=None, host=None):
        c = http.client.HTTPConnection("127.0.0.1", self.sport, timeout=20)
        h = {"Host": host or "127.0.0.1:%d" % self.sport}
        if method != "GET":
            h["X-Lacuna"] = "1"
            h["Content-Type"] = "application/json"
        h.update(headers or {})
        c.request(method, path, body=json.dumps(body) if body is not None else None, headers=h)
        r = c.getresponse()
        data = r.read()
        return r.status, (json.loads(data) if data[:1] in (b"{", b"[") else data)

    def test_security(self):
        self.assertEqual(self.req("GET", "/api/ping")[0], 200)
        self.assertEqual(self.req("GET", "/api/ping", host="evil.example.com")[0], 403)        # DNS-Rebinding
        self.assertEqual(self.req("POST", "/api/quit", {}, headers={"X-Lacuna": ""})[0], 403)   # ohne Kopfzeile
        self.assertEqual(self.req("POST", "/api/agents", {"name": "x"}, headers={"Origin": "http://evil.example.com"})[0], 403)
        s, body = self.req("GET", "/")
        self.assertEqual(s, 200)
        self.assertEqual(self.req("GET", "/..%5c..%5cconfig.json")[0], 404)

    def test_state_and_agents(self):
        s, st = self.req("GET", "/api/state")
        self.assertEqual(s, 200)
        self.assertIn("os", st["hw"])
        self.assertTrue(all(p["api_key"] == "" for p in st["config"]["providers"]))      # keine Schlüssel nach außen
        self.assertNotIn("geheim", json.dumps(st))
        s, a = self.req("POST", "/api/agents", {"name": "Bob", "permission": 9, "thinking": "xx"})
        self.assertEqual((a["permission"], a["thinking"]), (3, "default"))
        s, a2 = self.req("PUT", "/api/agents/" + a["id"], {"permission": 1, "tools": ["read_file", "bogus"]})
        self.assertEqual((a2["permission"], a2["tools"]), (1, ["read_file"]))
        self.assertEqual(self.req("DELETE", "/api/agents/" + a["id"])[0], 200)

    def test_chat_over_http(self):
        ag = store.get()["agents"][0]
        store.update(lambda c: c["agents"][0].update(provider="mock", model="mock-1", permission=1, workspace=self.ws))
        s, chat = self.req("POST", "/api/chats", {"agent_id": ag["id"]})
        s, r = self.req("POST", "/api/chats/%s/send" % chat["id"], {"text": "Hallo"})
        self.assertEqual(s, 200)
        c = http.client.HTTPConnection("127.0.0.1", self.sport, timeout=20)
        c.request("GET", "/api/runs/%s/events?from=0" % r["run_id"], headers={"Host": "127.0.0.1:%d" % self.sport})
        raw = c.getresponse().read().decode()
        types = [json.loads(x[6:])["type"] for x in raw.split("\n\n") if x.startswith("data: ")]
        self.assertIn("delta", types)
        self.assertEqual(types[-1], "done")
        s, full = self.req("GET", "/api/chats/" + chat["id"])
        # Klasse 1: Das Mock-Modell ruft write_file auf, obwohl es nicht angeboten wurde. Das wird abgewiesen.
        self.assertEqual([m["role"] for m in full["messages"]], ["user", "assistant", "tool", "assistant"])
        self.assertFalse(full["messages"][2]["ok"])
        self.assertIn("nicht verfügbar", full["messages"][2]["content"])
        self.assertFalse(os.path.exists(os.path.join(self.ws, "hallo.txt")))

    def test_models_fetch_and_secret_storage(self):
        s, r = self.req("POST", "/api/providers/mock/models", {})
        self.assertEqual(r["models"], ["mock-1", "mock-2"])
        raw = open(store.CONFIG_PATH, encoding="utf-8").read()
        self.assertNotIn("geheim", raw)
        self.assertIn("dpapi:" if plat.IS_WIN else "plain:", raw)
        s, r = self.req("POST", "/api/skills", {"name": "Hallo Welt", "description": "d", "body": "b"})
        self.assertEqual(r["slug"], "hallo-welt")
        s, md = self.req("GET", "/api/skills/hallo-welt/export")
        self.assertIn(b"name: Hallo Welt", md)
        self.assertEqual(self.req("POST", "/api/skills/import", {"text": "kein Kopf"})[0], 400)


# ---------------------------------------------------------------- Fernzugriff: Anmeldemaske

    def test_switching_guard_off_needs_confirmation(self):
        s, a = self.req("POST", "/api/agents", {"name": "Schutztest"})
        self.assertEqual(s, 200)
        self.assertIs(a["net_guard"], True)
        s, _ = self.req("PUT", "/api/agents/" + a["id"], {"net_guard": False})
        self.assertEqual(s, 400)
        s, b = self.req("PUT", "/api/agents/" + a["id"], {"net_guard": False, "net_guard_confirm": True})
        self.assertEqual(s, 200)
        self.assertIs(b["net_guard"], False)
        s, b = self.req("PUT", "/api/agents/" + a["id"], {"net_guard": True, "net_allow": ["docs.python.org", " "]})
        self.assertIs(b["net_guard"], True)
        self.assertEqual(b["net_allow"], ["docs.python.org"])


class LoginTests(unittest.TestCase):
    def test_login_page_and_password(self):
        import http.client, threading
        from lacuna import app, store

        class Remote(app.Handler):
            loopback = property(lambda self: False)          # so tun, als käme der Zugriff von außen

        srv = app.ThreadingHTTPServer(("127.0.0.1", 0), Remote)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        port = srv.server_address[1]
        store.update(lambda c: c["remote"].update(token="login-test-pw-123"))
        app._FAILS.clear()

        def call(method, path, body=None, headers=None):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            c.request(method, path, body=body, headers=headers or {})
            r = c.getresponse(); data = r.read(); h = dict(r.getheaders()); c.close()
            return r.status, h, data.decode("utf-8", "replace")
        try:
            st, _, page = call("GET", "/")
            self.assertEqual(st, 401); self.assertIn('name="password"', page)
            st, _, text = call("GET", "/api/state")
            self.assertEqual(st, 401); self.assertNotIn("<form", text)
            # eingeloggt: chatten ja, Einstellungen und Schlüssel nein
            ck = {"Cookie": "la_token=login-test-pw-123"}
            with unittest.mock.patch.object(app.hw, "snapshot", lambda: {}):
                st, _, text = call("GET", "/api/state", headers=ck)
            self.assertEqual(st, 200); self.assertNotIn("login-test-pw-123", text)
            self.assertNotIn("login-test-pw-123", call("GET", "/api/remote", headers=ck)[2])
            self.assertEqual(call("GET", "/api/audit", headers=ck)[0], 403)
            wr = dict(ck, **{"X-Lacuna": "1", "Content-Type": "application/json"})
            for method, path in (("PUT", "/api/local/settings"), ("POST", "/api/agents"), ("PUT", "/api/remote"),
                                 ("POST", "/api/autostart"), ("POST", "/api/quit"), ("PUT", "/api/websearch")):
                self.assertEqual(call(method, path, "{}", wr)[0], 403, path)
            self.assertNotEqual(call("POST", "/api/chats", "{}", wr)[0], 403)
            self.assertEqual(call("GET", "/icon.png")[0], 200)
            form = {"Content-Type": "application/x-www-form-urlencoded", "Origin": "http://127.0.0.1:%d" % port}
            st, _, page = call("POST", "/login", "password=falsch", form)
            self.assertEqual(st, 401); self.assertIn("stimmt nicht", page)
            self.assertEqual(call("GET", "/icon.png")[2] and "Referrer-Policy" in call("GET", "/icon.png")[1], True)
            self.assertEqual(call("GET", "/icon.png")[1]["Referrer-Policy"], "same-origin")
            st, h, _ = call("POST", "/login", "password=login-test-pw-123", form)
            self.assertEqual(st, 302); self.assertIn("la_token=login-test-pw-123", h["Set-Cookie"])
            st, _, _ = call("GET", "/api/ping", headers={"Cookie": "la_token=login-test-pw-123"})
            self.assertEqual(st, 200)
            for _ in range(5):
                call("POST", "/login", "password=falsch", form)
            st, _, page = call("POST", "/login", "password=login-test-pw-123", form)
            self.assertEqual(st, 429)
        finally:
            srv.shutdown(); app._FAILS.clear()


class RemoteAccessTests(unittest.TestCase):
    """Fernzugriff (app.py): Pfad-Whitelist, Zugangsschlüssel, Sperre, Einstellungen und Erkennung von Proxy-Anfragen."""

    def test_remote_whitelist_allows_only_chat_and_approvals(self):
        for method, path in (("POST", "/api/chats"), ("POST", "/api/chats/abc123/send"), ("POST", "/api/runs/r1/approve"),
                             ("POST", "/api/runs/r1/stop"), ("POST", "/api/agents/a1/browser/input"),
                             ("PUT", "/api/chats/abc"), ("DELETE", "/api/chats/abc")):      # eigene Chats umbenennen und löschen ist gewollt
            self.assertTrue(app._remote_allowed(method, path), (method, path))
        for method, path in (("PUT", "/api/remote"), ("PUT", "/api/websearch"), ("POST", "/api/agents"),
                             ("POST", "/api/agents/a1/browser/login"), ("POST", "/api/agents/a1/browser/reset"),
                             ("DELETE", "/api/agents/a1"), ("POST", "/api/quit"), ("POST", "/api/autostart"),
                             ("PUT", "/api/local/settings"), ("POST", "/api/jobs"),
                             ("POST", "/api/chats/abc/send/extra"), ("POST", "/api/chats/../agents"),
                             ("POST", "/api/runs/r1/approve/x"), ("POST", "/api/chats/abc/send?x=1"),
                             ("GET", "/api/audit")):
            self.assertFalse(app._remote_allowed(method, path), (method, path))

    def test_remote_get_denies_audit_logs_and_downloads(self):
        for path in ("/api/audit", "/api/jobs", "/api/local/log", "/api/recommend", "/api/hf/search", "/api/hf/files/x/y"):
            self.assertFalse(app._remote_allowed("GET", path), path)
        for path in ("/api/state", "/api/chats/abc", "/api/ping", "/api/runs/r1"):
            self.assertTrue(app._remote_allowed("GET", path), path)

    def test_lockout_after_five_failures_and_expiry(self):
        app._FAILS.clear()
        for _ in range(4):
            app._failed("9.9.9.9")
        self.assertFalse(app._locked("9.9.9.9"))
        app._failed("9.9.9.9")
        self.assertTrue(app._locked("9.9.9.9"))
        self.assertFalse(app._locked("8.8.8.8"))                      # andere Adressen sind nicht betroffen
        app._FAILS["9.9.9.9"] = [time.time() - 400] * 5               # Fehlversuche älter als 5 Minuten zählen nicht mehr
        self.assertFalse(app._locked("9.9.9.9"))
        app._FAILS.clear()

    def test_token_compare_handles_umlauts_and_empty(self):
        self.assertTrue(app._eq("pässwörd-123", "pässwörd-123"))
        self.assertFalse(app._eq("pässwörd-123", "passwoerd-123"))
        self.assertFalse(app._eq("", "x"))
        self.assertFalse(app._eq(None, "x"))

    def test_all_proxy_headers_make_a_request_non_local(self):
        class Hd(dict):
            def get(self, k, d=None):
                return dict.get(self, k, d)
        for name in app._PROXY_HEADERS:
            h = app.Handler.__new__(app.Handler)
            h.client_address = ("127.0.0.1", 1)
            h.headers = Hd({name: "x"})
            self.assertFalse(h.loopback, name)
        h = app.Handler.__new__(app.Handler)
        h.client_address = ("::ffff:127.0.0.1", 1)
        h.headers = Hd()
        self.assertTrue(h.loopback)
        h.client_address = ("192.168.1.20", 1)
        h.request = unittest.mock.Mock()
        h.request.getsockname.return_value = ("100.64.0.5", 8765)
        self.assertFalse(h.loopback)                                  # fremde Quelle bleibt fremd
        h.client_address = ("100.64.0.5", 1)
        self.assertTrue(h.loopback)                                   # Quelle gleich Ziel: derselbe Rechner

    def _remote_server(self):
        class Remote(app.Handler):
            loopback = property(lambda self: False)
        srv = app.ThreadingHTTPServer(("127.0.0.1", 0), Remote)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        port = srv.server_address[1]

        def call(method, path, body=None, headers=None, host=None):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            h = {"Host": host or "127.0.0.1:%d" % port}
            h.update(headers or {})
            c.request(method, path, body=body, headers=h)
            r = c.getresponse()
            data = r.read()
            out = (r.status, dict(r.getheaders()), data.decode("utf-8", "replace"))
            c.close()
            return out
        return call, port

    def test_token_via_header_and_link(self):
        old = store.get()["remote"]["token"]
        self.addCleanup(lambda: store.update(lambda c: c["remote"].update(token=old)))
        store.update(lambda c: c["remote"].update(token="remote-test-pw-456"))
        app._FAILS.clear()
        self.addCleanup(app._FAILS.clear)
        call, _ = self._remote_server()
        self.assertEqual(call("GET", "/api/ping", headers={"Authorization": "Bearer remote-test-pw-456"})[0], 200)
        self.assertEqual(call("GET", "/api/ping", headers={"Authorization": "Bearer falsch"})[0], 401)
        st, h, _ = call("GET", "/?token=remote-test-pw-456")          # Link mit Schlüssel: Cookie setzen und umleiten
        self.assertEqual(st, 302)
        self.assertEqual(h["Location"], "/")
        self.assertIn("HttpOnly", h["Set-Cookie"])
        self.assertIn("SameSite=Strict", h["Set-Cookie"])
        self.assertEqual(call("GET", "/api/ping")[0], 401)            # ohne Schlüssel kein Zugriff, auch nach dem Link

    def test_wrong_explicit_token_counts_but_stale_cookie_does_not(self):
        old = store.get()["remote"]["token"]
        self.addCleanup(lambda: store.update(lambda c: c["remote"].update(token=old)))
        store.update(lambda c: c["remote"].update(token="remote-test-pw-789"))
        app._FAILS.clear()
        self.addCleanup(app._FAILS.clear)
        call, _ = self._remote_server()
        for _ in range(8):
            call("GET", "/api/ping", headers={"Cookie": "la_token=altes-passwort"})
        self.assertEqual(call("GET", "/api/ping", headers={"Cookie": "la_token=remote-test-pw-789"})[0], 200)   # kein Fehlversuch gezählt
        for _ in range(5):
            call("GET", "/api/ping", headers={"Authorization": "Bearer falsch"})
        app._FAILS.clear()
        for i in range(5):                                            # Durchprobieren über das Cookie zählt
            call("GET", "/api/ping", headers={"Cookie": "la_token=versuch%d" % i})
        self.assertEqual(call("GET", "/api/ping", headers={"Cookie": "la_token=remote-test-pw-789"})[0], 429)
        st, _, _ = call("GET", "/api/ping", headers={"Authorization": "Bearer remote-test-pw-789"})
        self.assertEqual(st, 429)                                     # nach 5 falschen Schlüsseln ist die Adresse gesperrt, auch für den richtigen

    def test_post_from_foreign_origin_and_ipv6_host(self):
        old = store.get()["remote"]["token"]
        self.addCleanup(lambda: store.update(lambda c: c["remote"].update(token=old)))
        store.update(lambda c: c["remote"].update(token="remote-test-pw-000"))
        app._FAILS.clear()
        self.addCleanup(app._FAILS.clear)
        call, port = self._remote_server()
        ck = {"Cookie": "la_token=remote-test-pw-000", "X-Lacuna": "1", "Content-Type": "application/json"}
        st, _, _ = call("POST", "/api/chats", "{}", dict(ck, Origin="http://evil.example.com"))
        self.assertEqual(st, 403)                                     # fremder Ursprung
        st, _, _ = call("POST", "/api/chats", "{}", {k: v for k, v in ck.items() if k != "X-Lacuna"})
        self.assertEqual(st, 403)                                     # Pflicht-Kopfzeile fehlt
        self.assertEqual(call("GET", "/api/ping", headers={"Cookie": ck["Cookie"]}, host="[::1]:%d" % port)[0], 200)   # IPv6-Schreibweise
        self.assertEqual(call("GET", "/api/ping", headers={"Cookie": ck["Cookie"]}, host="[2001:db8::1]:%d" % port)[0], 403)

    def test_remote_settings_validation(self):
        old = dict(store.get()["remote"])
        self.addCleanup(lambda: store.update(lambda c: c["remote"].update(old)))

        class Local(app.Handler):
            loopback = property(lambda self: True)
        srv = app.ThreadingHTTPServer(("127.0.0.1", 0), Local)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        port = srv.server_address[1]

        def put(body):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            c.request("PUT", "/api/remote", json.dumps(body), {"Host": "127.0.0.1:%d" % port, "X-Lacuna": "1",
                                                              "Content-Type": "application/json"})
            r = c.getresponse()
            data = r.read()
            c.close()
            return r.status, json.loads(data)
        with unittest.mock.patch.object(app.REMOTE, "apply"):
            self.assertEqual(put({"password": "kurz"})[0], 400)                       # zu kurz
            for bad in ("mit leerzeichen1", "komma,komma1", "semi;kolon11", 'anf"uehrung1', "back\\slash11"):
                self.assertEqual(put({"password": bad})[0], 400, bad)
            self.assertNotIn(store.get()["remote"]["token"], ("kurz", "mit leerzeichen1"))
            self.assertEqual(put({"password": "  gutes-passwort-1  "})[0], 200)
            self.assertEqual(store.get()["remote"]["token"], "gutes-passwort-1")      # Leerraum außen wird entfernt
            before = store.get()["remote"]["token"]
            self.assertEqual(put({"new_token": True})[0], 200)
            new = store.get()["remote"]["token"]
            self.assertNotEqual(new, before)
            self.assertGreaterEqual(len(new), 24)
            self.assertEqual(put({"extra_hosts": [" Mein-PC.Example ", "", "  "]})[0], 200)
            self.assertEqual(store.get()["remote"]["extra_hosts"], ["mein-pc.example"])   # klein geschrieben, leere Einträge entfernt
            self.assertEqual(put({"enabled": True, "downgrade_class3": False})[0], 200)
            r = store.get()["remote"]
            self.assertTrue(r["enabled"])
            self.assertFalse(r["downgrade_class3"])

    def test_extra_host_is_accepted_by_host_check(self):
        old = list(store.get()["remote"]["extra_hosts"])
        self.addCleanup(lambda: store.update(lambda c: c["remote"].update(extra_hosts=old)))
        store.update(lambda c: c["remote"].update(extra_hosts=["mein-pc.example"]))
        with unittest.mock.patch.object(app.REMOTE, "tailscale", lambda: {"installed": False, "ip": "", "dns": ""}):
            self.assertTrue(app.REMOTE.host_ok("mein-pc.example"))
            self.assertFalse(app.REMOTE.host_ok("anderer.example"))


class ToastTests(unittest.TestCase):
    def test_xml_escapes_chat_title_and_stays_long(self):
        x = toast.xml("Lacuna Agent", 'A <b> & "c"\x07 · Fertig')
        self.assertIn("A &lt;b&gt; &amp; \"c\" · Fertig", x)
        self.assertIn('duration="long"', x)
        self.assertIn('launch="lacuna-focus:"', x)
        self.assertNotIn("\x07", x)

    def test_click_command_passes_nothing_from_the_message(self):
        cmd = toast.focus_command()
        self.assertIn(" -I ", cmd)
        self.assertNotIn("%1", cmd)

    def test_only_lacuna_windows_are_raised(self):
        chrome = "Chrome_WidgetWin_1"
        for title in ("Lacuna Agent", "⏸ Freigabe nötig · Lacuna Agent", "Lacuna Agent - Google Chrome", "Lacuna Agent — Mozilla Firefox"):
            self.assertTrue(focuswin.is_lacuna(title, chrome), title)
        for title, cls in (("Lacuna Agent", "CabinetWClass"), ("Lacuna-Agent-Repo - Google Chrome", chrome), ("lacuna/README · GitHub", chrome)):
            self.assertFalse(focuswin.is_lacuna(title, cls), title)


class SettingsGroupTests(unittest.TestCase):
    def test_every_settings_card_belongs_to_a_group(self):
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lacuna", "web", "view_settings.js"), encoding="utf-8") as f:
            js = f.read()
        page = js[js.index("t('Fernzugriff, Autostart, Protokoll und Datenschutz.')"):js.index("page.style.display = '';", js.index("const card = (name)"))]
        cards = set(re.findall(r"'data-card': '(\w+)'", page))
        grouped = [n for block in re.findall(r"\['((?:\w+)(?:', '\w+)*)'\]\]", page[page.index("const groups"):]) for n in block.split("', '")]
        self.assertEqual(sorted(grouped), sorted(cards))
        self.assertEqual(len(re.findall(r"class: 'card'", page)), len(cards))          # keine Karte ohne Namen


class ImportPathTests(unittest.TestCase):
    """Manche Funktionen laden Teile erst beim Aufruf. Ein falscher Verweis fiele dort erst im Betrieb auf."""

    def test_every_relative_import_points_to_something(self):
        import ast
        import glob
        import importlib.util
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        files = glob.glob(os.path.join(root, "lacuna", "**", "*.py"), recursive=True)
        self.assertGreater(len(files), 30)
        for path in files:
            package = os.path.relpath(path, root)[:-3].split(os.sep)[:-1]
            with open(path, encoding="utf-8-sig") as f:
                tree = ast.parse(f.read())
            for node in ast.walk(tree):
                if not (isinstance(node, ast.ImportFrom) and node.level):
                    continue
                base = package[:len(package) - node.level + 1] + ([node.module] if node.module else [])
                module = importlib.import_module(".".join(base))
                for alias in node.names:
                    with self.subTest(file=os.path.relpath(path, root), name=alias.name):
                        if not hasattr(module, alias.name):
                            # nur suchen, nicht laden: appcontainer.py läuft nur unter Windows
                            self.assertIsNotNone(importlib.util.find_spec(module.__name__ + "." + alias.name))


if __name__ == "__main__":
    unittest.main()
