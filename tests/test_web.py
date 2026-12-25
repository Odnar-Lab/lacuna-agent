"""Websuche, Abruf und Browser-Werkzeug."""

import os
import tempfile
import threading
import unittest
import unittest.mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import support      # noqa: F401  (muss vor lacuna stehen)
from lacuna import agent, app, store, tools      # noqa: E402
from lacuna.api import agents as api_agents      # noqa: E402


class WebRuleTests(unittest.TestCase):
    def test_web_rule_only_with_web_tools(self):
        ctx = tools.Ctx({"workspace": tempfile.mkdtemp(prefix="la-ws-")}, 2)
        ag = {"system_prompt": ""}
        with_web = agent.system_prompt(ag, ctx, ["read_file", "web_search"])
        self.assertIn("SICHERE WEBSUCHE", with_web)
        self.assertNotIn("SICHERE WEBSUCHE", agent.system_prompt(ag, ctx, ["read_file"]))
        self.assertIn("SICHERE WEBSUCHE", agent.system_prompt(ag, ctx, ["web_fetch"]))


class TestBrowserTool(unittest.TestCase):
    """Browser-Werkzeug: Rechte, Adressliste, Ausgabe und (wenn Playwright und Edge oder Chrome da sind) ein echter Lauf."""

    def ctx(self, perm=2, allow=("127.0.0.1", "example.com")):
        agent = {"id": "abcdef012345", "workspace": tempfile.mkdtemp(), "browser_allow": list(allow)}
        return tools.Ctx(agent, perm)

    def test_off_by_default(self):
        self.assertFalse(any(n.startswith("browser_") for n in store.agent_defaults()["tools"]))
        cleaned = api_agents._clean_agent({"tools": None}, store.agent_defaults())
        self.assertFalse(any(n.startswith("browser_") for n in cleaned["tools"]))
        self.assertTrue("read_file" in cleaned["tools"])

    def test_schemas_by_class(self):
        names = tools.BROWSER_TOOLS
        self.assertEqual(tools.schemas(names, 1), [])
        sch = {s["function"]["name"]: s["function"]["parameters"] for s in tools.schemas(names, 2)}
        self.assertIn("purpose", sch["browser_click"]["required"])
        self.assertIn("purpose", sch["browser_type"]["required"])
        self.assertNotIn("purpose", sch["browser_open"]["required"])

    def test_classify(self):
        c2, c3 = self.ctx(2), self.ctx(3)
        self.assertEqual(tools.classify("browser_open", {"url": "https://www.example.com/x"}, c2), ("auto", ""))
        verdict, why = tools.classify("browser_open", {"url": "https://fremd.de/"}, c3)
        self.assertEqual(verdict, "ask")                  # auch in Klasse 3
        self.assertIn("fremd.de", why)                    # mit Grund: kein „Immer erlauben“
        self.assertEqual(tools.classify("browser_click", {"id": 1}, c2), ("ask", ""))
        self.assertEqual(tools.classify("browser_click", {"id": 1}, c3), ("auto", ""))
        self.assertEqual(tools.classify("browser_read", {}, c2), ("auto", ""))
        self.assertEqual(tools.classify("browser_open", {"url": "https://example.com"}, self.ctx(1))[0], "deny")

    def test_host_matching(self):
        from lacuna import browser
        allow = browser.hosts_of({"browser_allow": ["https://SAP.example.de/irgendwas", " shop.test:8080 ", ""]})
        self.assertEqual(allow, ["sap.example.de", "shop.test"])
        self.assertTrue(browser.host_allowed("a.sap.example.de", allow))
        self.assertFalse(browser.host_allowed("evilsap.example.de", allow))
        self.assertFalse(browser.host_allowed("sap.example.de.evil.com", allow))
        self.assertTrue(browser.host_allowed("irgendwas.de", ["*"]))
        with self.assertRaises(ValueError):
            browser.url_host("file:///C:/Windows/win.ini")

    def test_render_marks_untrusted_and_hides_password(self):
        from lacuna import browser
        text = browser.render({"title": "T", "url": "https://x", "text": "Hallo", "total": 5, "offset": 0, "blocked": ["fremd.de"],
                               "els": [{"id": 1, "tag": "input", "type": "password", "label": "Passwort", "secret": True},
                                       {"id": 2, "tag": "a", "type": "", "label": "Weiter", "href": "https://x/y"}]})
        self.assertIn("nicht vertrauenswürdig", text)
        self.assertIn("füllt der Agent nie aus", text)
        self.assertIn("fremd.de", text)
        self.assertIn('[2] Link "Weiter"', text)

    def test_profile_dir_is_validated(self):
        from lacuna import browser
        with self.assertRaises(ValueError):
            browser.profile_dir("../../x")

    def test_free_search_bing_parser_and_fallback(self):
        import base64
        from lacuna import websearch
        enc = base64.urlsafe_b64encode(b"https://www.cp.de/produkt?a=1&b=2").decode().rstrip("=")
        page = ('<ul><li class="b_algo"><h2><a href="https://www.bing.com/ck/a?!&amp;&amp;p=x&amp;u=a1%s&amp;ntb=1">C&amp;P Schrank</a></h2>'
                '<p class="b_lineclamp2">Stahl &#252;berall</p></li>'
                '<li class="b_algo"><h2><a href="https://www.bing.com/search?q=x">Eigenwerbung</a></h2></li></ul>') % enc
        res = websearch._bing_parse(page)
        self.assertEqual(res, [{"title": "C&P Schrank", "url": "https://www.cp.de/produkt?a=1&b=2", "snippet": "Stahl überall"}])
        # Schlüsselanbieter fällt aus (zum Beispiel HTTP 422): die kostenlosen Quellen übernehmen mit Hinweis
        old = store.get()["websearch"].copy()
        store.update(lambda c: c["websearch"].update(provider="brave", api_key=store.seal("BSAx")))
        try:
            with unittest.mock.patch.object(websearch, "_brave", side_effect=RuntimeError("abgelehnt")), \
                    unittest.mock.patch.object(websearch, "_ddg", return_value=[{"title": "T", "url": "https://a.de", "snippet": "s"}]), \
                    unittest.mock.patch.dict(websearch._IMPL, {"brave": websearch._brave}):
                out = websearch.search("x")
            self.assertIn("Hinweis", out)
            self.assertIn("https://a.de", out)
        finally:
            store.update(lambda c: c["websearch"].update(old))

    def test_download_always_asks(self):
        from lacuna import browser
        for perm in (2, 3):
            v, why = tools.classify("browser_download", {"id": 4}, self.ctx(perm))
            self.assertEqual(v, "ask")
            self.assertTrue(why)                      # mit Grund: kein "Immer erlauben"
        self.assertEqual(tools.classify("browser_download", {"id": 4}, self.ctx(1))[0], "deny")
        sch = {s["function"]["name"]: s["function"]["parameters"] for s in tools.schemas(tools.BROWSER_TOOLS, 2)}
        self.assertIn("purpose", sch["browser_download"]["required"])

    def test_download_helpers(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("bw", os.path.join(os.path.dirname(os.path.abspath(app.__file__)), "browser_worker.py"))
        bw = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bw)
        self.assertEqual(bw.safe_name("../../Windows/evil:name?.pdf"), "evil_name_.pdf")
        self.assertEqual(bw.safe_name("CON.txt"), "_CON.txt")
        self.assertEqual(bw.safe_name(""), "download")
        self.assertEqual(bw.disposition_name("attachment; filename*=UTF-8''B%C3%BCro.pdf"), "B%C3%BCro.pdf")
        self.assertEqual(bw.safe_name(bw.disposition_name("attachment; filename*=UTF-8''B%C3%BCro.pdf")), "Büro.pdf")
        d = tempfile.mkdtemp()
        open(os.path.join(d, "a.pdf"), "w").close()
        self.assertTrue(bw.unique_path(d, "a.pdf").endswith("a (2).pdf"))

    @unittest.skipUnless(os.environ.get("LACUNA_BROWSER_TEST") == "1", "Echter Browser: LACUNA_BROWSER_TEST=1 setzen")
    def test_real_download(self):
        from lacuna import browser
        if not browser.installed() or not browser.channel():
            self.skipTest("Playwright oder Edge/Chrome fehlt")
        page = (b"<title>D</title><a href='/a.pdf'>Plan</a><a href='/prog.exe'>Programm</a><a href='/login'>Weg</a>"
                b"<a href='http://localhost:%d/fremd.pdf'>Fremd</a>")

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                code, ctype, body = 200, "text/html", page % self.server.server_address[1]
                if self.path == "/a.pdf":
                    ctype, body = "application/pdf", b"%PDF-1.4 inhalt"
                elif self.path == "/prog.exe":
                    ctype, body = "application/octet-stream", b"MZ"
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d/" % srv.server_address[1]
        c = self.ctx(2, allow=("127.0.0.1",))
        real = browser._session
        try:
            with unittest.mock.patch.object(browser, "_session", lambda aid, headless=False: real(aid, True)):
                ok, out = tools.execute("browser_open", {"url": base}, c)
                self.assertTrue(ok, out)
                import re as _re
                num = lambda label: int(_re.search(r'\[(\d+)\] Link "%s"' % label, out).group(1))
                ok, res = tools.execute("browser_download", {"id": num("Plan")}, c)
                self.assertTrue(ok, res)
                path = os.path.join(c.roots[0], "Downloads", "a.pdf")
                self.assertEqual(open(path, "rb").read(), b"%PDF-1.4 inhalt")
                ok, res = tools.execute("browser_download", {"id": num("Programm")}, c)
                self.assertFalse(ok)                                           # Programme nie
                self.assertFalse(os.path.exists(os.path.join(c.roots[0], "Downloads", "prog.exe")))
                ok, res = tools.execute("browser_download", {"id": num("Weg")}, c)
                self.assertFalse(ok)                                           # Webseite statt Datei
                ok, res = tools.execute("browser_download", {"id": num("Fremd")}, c)
                self.assertFalse(ok)                                           # fremder Host nicht freigegeben
                ok, res = tools.execute("browser_download", {"id": num("Plan")}, c)
                self.assertTrue(ok and os.path.exists(os.path.join(c.roots[0], "Downloads", "a (2).pdf")), res)
        finally:
            browser.stop_all()
            srv.shutdown()
    @unittest.skipUnless(os.environ.get("LACUNA_BROWSER_TEST") == "1", "Echter Browser: LACUNA_BROWSER_TEST=1 setzen")
    def test_real_browser_roundtrip(self):
        from lacuna import browser
        if not browser.installed() or not browser.channel():
            self.skipTest("Playwright oder Edge/Chrome fehlt")
        page = ("<title>Test</title><p>Preis 5&#8239;EUR &#8729; Nicht&#8209;trennbar &#8226;  </p>"      # Zeichen, die cp1252 nicht kennt
                "<a href='http://localhost:%d/x'>Fremd</a><input type=text aria-label=Suche>"
                "<input type=password aria-label=Passwort><button>Los</button>"
                "<div role=menuitem onclick=\"document.title='geklickt'\">Menue</div>"
                "<button id=b onclick=\"document.title='ueberdeckt-ok'\">Unten</button>"
                "<div style=\"position:fixed;left:0;top:0;width:100%%;height:100%%;pointer-events:auto;background:#0001\"></div>")

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                b = (page % self.server.server_address[1]).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d/" % srv.server_address[1]
        c = self.ctx(2, allow=("127.0.0.1",))
        real = browser._session
        try:
            with unittest.mock.patch.object(browser, "_session", lambda aid, headless=False: real(aid, True)):
                ok, out = tools.execute("browser_open", {"url": base}, c)
                self.assertTrue(ok, out)
                self.assertIn('[2] Eingabe (text) "Suche"', out)
                ok, out = tools.execute("browser_type", {"id": 2, "text": "Säge"}, c)
                self.assertTrue(ok and '= "Säge"' in out, out)
                ok, out = tools.execute("browser_type", {"id": 3, "text": "geheim"}, c)
                self.assertFalse(ok)                                  # Passwortfelder nie
                ok, out = tools.execute("browser_click", {"id": 1}, c)  # anderer Host: blockiert
                self.assertIn("Blockiert", out)
                ok, out = tools.execute("browser_open", {"url": "file:///C:/Windows/win.ini"}, c)
                self.assertFalse(ok)
                ok, out = tools.execute("browser_open", {"url": base}, c)
                self.assertIn("Unten", out)
                ok, out = tools.execute("browser_read", {"find": "menue"}, c)       # gezielte Suche nach Elementen
                self.assertIn('Schaltfläche "Menue"', out); self.assertNotIn('Schaltfläche "Unten"', out)
                ok, out = tools.execute("browser_read", {"offset": 99999}, c)      # über das Ende hinaus: klare Meldung
                self.assertIn("Ende der Seite", out)
                import re as _re
                nb = int(_re.search(r"\[(\d+)\] Schaltfl\S+ \"Unten\"", out).group(1))
                ok, out = tools.execute("browser_click", {"id": nb}, c)      # von Overlay verdeckt
                self.assertTrue(ok, out)
                self.assertIn("ueberdeckt-ok", out)
                nm = int(_re.search(r"\[(\d+)\] \S* ?\"?Menue", out).group(1)) if _re.search(r"\[(\d+)\] \S* ?\"?Menue", out) else None
                browser.start_login(c.agent["id"])                 # Fenster des Agenten nach vorn, Sitzung bleibt dieselbe
                ok, out = tools.execute("browser_close", {}, c)    # schließt nur die Seite, nicht den Browser
                self.assertTrue(ok and browser.SESSIONS[c.agent["id"]].alive(), out)
                ok, out = tools.execute("browser_open", {"url": base}, c)
                self.assertTrue(ok, out)
                s = browser.SESSIONS[c.agent["id"]]
                s.call({"op": "close"})       # Browser weg: der nächste Aufruf muss neu starten
                ok, out = tools.execute("browser_open", {"url": base}, c)
                self.assertTrue(ok, out)
        finally:
            browser.stop_all()
            srv.shutdown()


class BrowserSafety0313(unittest.TestCase):
    def test_risky_click_asks_even_in_class_3(self):
        from lacuna import browser
        class S:                       # nachgebildete Browsersitzung mit der letzten Ansicht
            labels = {1: "Jetzt kaufen", 2: "Weiter lesen", 3: "Nachricht senden", 4: "Konto löschen", 5: "Suche"}
        browser.SESSIONS["agT"] = S()
        try:
            ctx = tools.Ctx({"id": "agT", "workspace": tempfile.mkdtemp()}, 3)
            v = lambda i: tools.classify("browser_click", {"id": i}, ctx)[0]
            self.assertEqual([v(i) for i in (1, 2, 3, 4, 5)], ["ask", "auto", "ask", "ask", "auto"])
        finally:
            browser.SESSIONS.pop("agT", None)

    def test_engine_uses_any_chromium(self):
        from lacuna import browser, window
        with unittest.mock.patch.object(window, "default_browser", return_value="/usr/bin/firefox"), \
             unittest.mock.patch.object(window, "fallback_browser", return_value="/usr/bin/chromium"), \
             unittest.mock.patch("os.path.isfile", return_value=True):
            self.assertEqual(browser.engine(), ("", "/usr/bin/chromium"))
        with unittest.mock.patch.object(window, "default_browser", return_value="C:\\Program Files\\Microsoft\\Edge\\msedge.exe"):
            self.assertEqual(browser.engine(), ("msedge", ""))
        with unittest.mock.patch.object(window, "default_browser", return_value="/usr/bin/firefox"), \
             unittest.mock.patch.object(window, "fallback_browser", return_value=None):
            self.assertEqual(browser.engine(), ("", ""))
            with self.assertRaises(RuntimeError):
                browser._worker_cmd("agT", "agent")


class SearchClean0328(unittest.TestCase):
    def test_clean_query_removes_quant_and_stray_spaces(self):
        from lacuna import download
        self.assertEqual(download.clean_query("qwen35b-a3b-q4_ k _m"), "qwen35b-a3b")
        self.assertEqual(download.clean_query("Qwen3.5-35B-A3B UD-Q4_K_XL"), "Qwen3.5-35B-A3B")
        self.assertEqual(download.clean_query("llama 3 8b iq4_xs"), "llama 3 8b")
        self.assertEqual(download.clean_query("gemma"), "gemma")

    def test_search_falls_back_to_pieces(self):
        from lacuna import download
        calls = []
        def fake(url, timeout=30):
            calls.append(url)
            if "limit=20" in url:
                return []
            return [{"id": "x/Qwen3.5-35B-A3B-GGUF", "downloads": 5}, {"id": "x/Qwen3-8B-GGUF", "downloads": 9}]
        with unittest.mock.patch.object(download, "_get_json", fake):
            r = download.hf_search("qwen35b-a3b-q4_ k _m")
        self.assertEqual([m["id"] for m in r], ["x/Qwen3.5-35B-A3B-GGUF"])


class FetchErrors0313(unittest.TestCase):
    def test_fetch_error_messages(self):
        import socket, urllib.error, ssl
        from lacuna import websearch as w
        u = "https://example.invalid/x"
        self.assertIn("nicht gefunden", w._fetch_error(urllib.error.HTTPError(u, 404, "x", {}, None), u))
        self.assertIn("aufl", w._fetch_error(urllib.error.URLError(socket.gaierror(11001, "x")), u))
        self.assertIn("Zertifikat", w._fetch_error(urllib.error.URLError(ssl.SSLError("x")), u))
        self.assertIn("Zeit", w._fetch_error(urllib.error.URLError(TimeoutError()), u))

    def test_read_file_image_and_pdf(self):
        import tempfile, os
        from lacuna import tools
        d = tempfile.mkdtemp()
        p = os.path.join(d, "a.png")
        open(p, "wb").write(b"\x89PNG\r\n\x1a\n\0\0")
        with self.assertRaises(ValueError) as c:
            tools.read_text(p)
        self.assertIn("Bild", str(c.exception))


class LiveView0314(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("LACUNA_BROWSER_TEST") == "1", "Echter Browser: LACUNA_BROWSER_TEST=1 setzen")
    def test_live_view_screenshot_click_type(self):
        from lacuna import browser
        if not browser.installed() or not browser.channel():
            self.skipTest("Playwright oder Edge/Chrome fehlt")
        page = (b"<title>Live</title><input id=i style='position:absolute;left:20px;top:20px;width:300px;height:40px'>"
                b"<p id=o style='position:absolute;top:100px'>leer</p>"
                b"<script>i.oninput=()=>o.textContent='Text:'+i.value</script>")

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(page)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        aid = "abcdef012399"
        self.addCleanup(browser.stop, aid)
        self.addCleanup(srv.shutdown)
        self.assertFalse(browser.live_shot(aid)["open"])
        agent = {"id": aid, "workspace": tempfile.mkdtemp(), "browser_allow": ["127.0.0.1"]}
        ctx = tools.Ctx(agent, 2)
        browser.run(ctx, "browser_open", {"url": "http://127.0.0.1:%d/" % srv.server_address[1]})
        r = browser.live_shot(aid)
        self.assertTrue(r["img"].startswith("data:image/jpeg;base64,"))
        self.assertEqual(browser.live_shot(aid, r["key"]).get("img"), None)      # unverändert: kein neues Bild
        r2 = browser.live_shot(aid, "", 700, 500)                                # Seite passt sich der Größe der Ansicht an
        self.assertEqual((r2["w"], r2["h"]), (700, 500))
        browser.live_input(aid, {"kind": "click", "x": 60, "y": 40})
        browser.live_input(aid, {"kind": "text", "text": "Hallo \u00e4"})
        out = browser.run(ctx, "browser_read", {})
        self.assertIn("Text:Hallo \u00e4", out)
        browser.SESSIONS[aid].user_until = 0
        self.assertTrue(browser.live_input(aid, {"kind": "wheel", "x": 10, "y": 10, "dy": 120}, remote=True)["ok"])
        self.assertEqual(browser.SESSIONS[aid].user_until, 0)      # Scrollen aus der Ferne verlängert keine Freigabe
        with self.assertRaises(ValueError):
            browser.live_input(aid, {"kind": "evil"})


class DownloadOverride0314(unittest.TestCase):
    def test_override_asks_with_warning_never_always(self):
        agent = {"id": "abcdef012377", "workspace": tempfile.mkdtemp(), "browser_allow": ["example.com"]}
        for perm in (2, 3):
            ctx = tools.Ctx(agent, perm)
            plain = tools.classify("browser_download", {"id": 1, "purpose": "x"}, ctx)
            self.assertEqual(plain[0], "ask")
            for ov, word in (("size", "100 MB"), ("host", "Server"), ("html", "Phishing")):
                kind, why = tools.classify("browser_download", {"id": 1, "purpose": "x", "override": ov}, ctx)
                self.assertEqual(kind, "ask")
                self.assertIn("AUSNAHME", why)
                self.assertIn(word, why)
                self.assertIn("gesperrt", why)
        spec = [s for s in tools.schemas(["browser_download"], 2)][0]["function"]["parameters"]["properties"]
        self.assertEqual(spec["override"]["enum"], ["size", "host", "html"])

    def test_worker_hints_mention_override(self):
        from lacuna import browser_worker as w
        for hint in (w.HINT_SIZE % 100, w.HINT_HOST % "x.de", w.HINT_HTML):
            self.assertIn("override=", hint)
        self.assertIn(".deb", w.BAD_EXT)


class StreamDownload0315(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("LACUNA_BROWSER_TEST") == "1", "Echter Browser: LACUNA_BROWSER_TEST=1 setzen")
    def test_big_file_streams_and_override(self):
        from lacuna import browser
        if not browser.installed() or not browser.channel():
            self.skipTest("Playwright oder Edge/Chrome fehlt")
        SIZE = 101 * 1024 * 1024

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                self.send_response(200)
                if self.path == "/big.dat":
                    self.send_header("Content-Type", "application/octet-stream")      # ohne Content-Length: Grenze greift beim Lesen
                    self.end_headers()
                    blk = b"x" * (1 << 20)
                    try:
                        for _ in range(SIZE >> 20):
                            self.wfile.write(blk)
                    except OSError:
                        pass
                    return
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(b"<title>G</title><a href='/big.dat'>Gross</a>")
        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        aid = "abcdef012355"
        self.addCleanup(browser.stop, aid)
        self.addCleanup(srv.shutdown)
        ws = tempfile.mkdtemp()
        ctx = tools.Ctx({"id": aid, "workspace": ws, "browser_allow": ["127.0.0.1"]}, 2)
        view = browser.run(ctx, "browser_open", {"url": "http://127.0.0.1:%d/" % srv.server_address[1]})
        import re
        num = int(re.search(r"\[(\d+)\] Link \"Gross\"", view).group(1))
        with self.assertRaises(RuntimeError) as c:
            browser.run(ctx, "browser_download", {"id": num})
        self.assertIn('override="size"', str(c.exception))
        dl = os.path.join(ws, "Downloads")
        self.assertEqual([f for f in os.listdir(dl)] if os.path.isdir(dl) else [], [])      # keine Reste (.part)
        out = browser.run(ctx, "browser_download", {"id": num, "override": "size"})
        self.assertIn("Heruntergeladen", out)
        self.assertEqual(os.path.getsize(os.path.join(dl, "big.dat")), SIZE)


class BrowserHintTests(unittest.TestCase):
    def test_missing_hint_has_no_terminal_command(self):
        from lacuna import browser
        for lin in (True, False):
            with unittest.mock.patch.object(browser.plat, "IS_LINUX", lin), unittest.mock.patch.object(browser, "sandboxed_browsers", return_value=[]):
                h = browser.missing_hint()
                self.assertNotIn("apt", h)
                self.assertNotIn("sudo", h)
                self.assertIn("Erneut prüfen", h)

    def test_sandboxed_browser_is_named(self):
        from lacuna import browser
        with unittest.mock.patch.object(browser.plat, "IS_LINUX", True), unittest.mock.patch.object(browser, "sandboxed_browsers", return_value=["Snap"]):
            self.assertIn("Snap", browser.missing_hint())

    def test_status_carries_hint_only_without_browser(self):
        from lacuna import browser
        with unittest.mock.patch.object(browser, "engine", return_value=("", "")):
            self.assertTrue(browser.status()["hint"])
        with unittest.mock.patch.object(browser, "engine", return_value=("msedge", "")):
            self.assertEqual(browser.status()["hint"], "")


if __name__ == "__main__":
    unittest.main()
