"""Browser der Agenten mit echtem Chromium: Adressregeln, Steuerung gesperrt, Downloads. Ohne Playwright oder Browser übersprungen."""

import support      # noqa: F401  (eigener Datenordner, vor lacuna)
import os
import shutil
import tempfile
import threading
import unittest
import unittest.mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from lacuna import browser, store

HITS = []      # (Server, Pfad)


def _serve(test, name, pages):
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            HITS.append((name, self.path))
            code, head, body = pages.get(self.path, (404, {}, b""))
            self.send_response(code)
            for k, v in {"Content-Type": "text/html; charset=utf-8", "Content-Length": str(len(body)), **head}.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    test.addCleanup(srv.server_close)
    test.addCleanup(srv.shutdown)
    return srv.server_address[1]


@unittest.skipUnless(browser.installed() and any(browser.engine()), "Playwright oder Chromium-Browser fehlt")
class AgentBrowserTests(unittest.TestCase):
    def setUp(self):
        HITS.clear()
        store.load()
        own = {"/": (200, {}, "<h1>STEUERUNG</h1>".encode()), "/bild.png": (200, {}, b"x"),
               "/geheim.txt": (200, {"Content-Type": "text/plain"}, b"GEHEIM")}
        self.own = _serve(self, "eigen", own)
        o = "http://127.0.0.1:%d" % self.own
        links = '<button onclick="document.title=1">Bestellen</button> ' + "".join('<a href="%s">%s</a> ' % (h, h.strip("/")) for h in ("/datei", "/umweg", "/programm"))
        self.port = _serve(self, "fremd", {
            "/": (200, {}, ('<h1>Startseite</h1><img src="%s/bild.png"><iframe src="%s/"></iframe>%s' % (o, o, links)).encode()),
            "/weiter": (302, {"Location": o + "/"}, b""),
            "/datei": (200, {"Content-Type": "application/pdf", "Content-Disposition": 'attachment; filename="../../a b.pdf"'}, b"%PDF-1"),
            "/umweg": (302, {"Location": o + "/geheim.txt"}, b""),
            "/programm": (200, {"Content-Type": "application/octet-stream", "Content-Disposition": "attachment; filename=x.exe"}, b"MZ")})
        old = store.get()["ui_port"]
        store.update(lambda c: c.update(ui_port=self.own))
        self.addCleanup(lambda: store.update(lambda c: c.update(ui_port=old)))
        self.s = browser.Session("abcdef123456", headless=True)
        self.addCleanup(self.s.kill)
        self.dest = tempfile.mkdtemp(prefix="la-br-")
        self.addCleanup(shutil.rmtree, self.dest, True)

    def test_control_page_stays_closed_and_downloads_are_checked(self):
        base = "http://127.0.0.1:%d" % self.port
        snap = self.s.call({"op": "open", "url": base + "/"}, None, ["*"])      # „*“ gibt alles frei, nur die Steuerung nicht
        self.assertIn("Startseite", snap["text"])
        self.assertNotIn("STEUERUNG", snap["text"])
        self.assertEqual([p for n, p in HITS if n == "eigen"], [])

        with self.subTest("Downloads"):
            ids = {e["label"]: e["id"] for e in snap["els"]}
            get = lambda label: self.s.call({"op": "download", "id": ids[label], "dest": self.dest}, None, ["*"])      # noqa: E731
            res = get("datei")
            self.assertEqual((os.path.dirname(res["path"]), os.path.basename(res["path"]), res["size"]), (self.dest, "a b.pdf", 6))
            self.assertEqual(os.path.basename(get("datei")["path"]), "a b (2).pdf")
            with self.assertRaisesRegex(RuntimeError, "Steuerung"):
                get("umweg")
            with self.assertRaisesRegex(RuntimeError, "Programme"):
                get("programm")
            self.assertEqual(sorted(os.listdir(self.dest)), ["a b (2).pdf", "a b.pdf"])

        if os.name == "nt":
            with open(os.path.join(self.dest, "a b.pdf") + ":Zone.Identifier", encoding="ascii") as f:
                self.assertIn("ZoneId=3", f.read())
        with self.assertRaisesRegex(RuntimeError, "browser_click"):      # Tippen auf einen Knopf wäre ein Klick ohne Rückfrage
            self.s.call({"op": "type", "id": {e["label"]: e["id"] for e in snap["els"]}["Bestellen"], "text": ""}, None, ["*"])

        for url in ("http://127.0.0.1:%d/" % self.own, "http://localhost:%d/" % self.own):
            with self.assertRaises(RuntimeError):
                self.s.call({"op": "open", "url": url}, None, ["*"])
        snap = self.s.call({"op": "open", "url": base + "/weiter"}, None, ["*"])      # Weiterleitung des Servers
        self.assertNotIn("STEUERUNG", snap["text"])
        self.assertTrue(snap["blocked"])

        with self.assertRaises(RuntimeError):      # nicht freigegebene Adresse
            self.s.call({"op": "open", "url": base + "/"}, None, ["example.org"])

    def test_addresses_of_the_control_page_are_refused_before_asking(self):
        with self.assertRaises(ValueError):
            browser.url_host("http://irgendwer.example:%d/" % self.own)
        with unittest.mock.patch.object(browser, "OWN_PORTS", {9000}), self.assertRaises(ValueError):      # Start mit --port 9000
            browser.url_host("http://127.0.0.1:9000/")
        self.assertEqual(browser.url_host("https://example.org/a"), "example.org")


if __name__ == "__main__":
    unittest.main()
