"""Oberfläche im echten Browser. Läuft nur, wenn Playwright und Edge oder Chrome vorhanden sind (sonst übersprungen)."""

import json
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import support      # noqa: F401  (muss vor lacuna stehen)
from support import make_agent
from lacuna import agent, app, store      # noqa: E402

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

GATE = threading.Event()      # hält die Antwort des nachgestellten Modells in der Mitte an


class Model(BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self.send_response(200)
        self.end_headers()
        for i in range(60):
            if i == 30:
                GATE.wait(20)
            self.wfile.write(b"data: " + json.dumps({"choices": [{"delta": {"content": "Absatz %d\n\n" % i}}]}).encode() + b"\n\n")
            self.wfile.flush()
        self.wfile.write(b"data: [DONE]\n\n")

    def log_message(self, *a):
        pass


def _launch(pw):
    for channel in ("msedge", "chrome", None):
        try:
            return pw.chromium.launch(channel=channel)
        except Exception:      # noqa: BLE001  (dieser Browser fehlt)
            continue
    return None


@unittest.skipUnless(sync_playwright, "Playwright fehlt")
class UiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.addClassCleanup(cls.pw.stop)
        cls.browser = _launch(cls.pw)
        if not cls.browser:
            raise unittest.SkipTest("kein Chromium-Browser")
        cls.addClassCleanup(cls.browser.close)
        store.load()
        cls.model, cls.web = ThreadingHTTPServer(("127.0.0.1", 0), Model), app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        for s in (cls.model, cls.web):
            s.daemon_threads = True
            threading.Thread(target=s.serve_forever, daemon=True).start()
            cls.addClassCleanup(s.server_close)
            cls.addClassCleanup(s.shutdown)
        import tempfile
        a = make_agent(2, tempfile.mkdtemp(prefix="la-ui-"), cls.model.server_address[1])
        cls.agent_id = a["id"] = "abcdefabcdef"

        def setup(c):
            c["language"] = "de"
            c["providers"] = [p for p in c["providers"] if p["id"] != "mock"]      # andere Testdateien hinterlassen einen gleichnamigen
            c["providers"].append({"id": "mock", "name": "Mock", "type": "openai", "api_key": "", "models": ["m"],
                                   "base_url": "http://127.0.0.1:%d" % cls.model.server_address[1]})
            c["agents"] = [dict(store.agent_defaults(), **a, provider="mock", model="m") if "provider" not in a else {**store.agent_defaults(), **a}]
        store.update(setup)
        cls.base = "http://127.0.0.1:%d/" % cls.web.server_address[1]

    def setUp(self):
        GATE.set()
        self.errors = []
        self.page = self.browser.new_page(viewport={"width": 1200, "height": 700})
        self.addCleanup(self.page.close)
        self.page.set_default_timeout(15000)
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))

    def chat(self, n=0):
        c = store.chat_new(self.agent_id, "Chat")
        for i in range(n):
            c["messages"] += [{"role": "user", "content": "Frage %d" % i},
                              {"role": "assistant", "content": "Antwort **%d**\n\n- a\n- b\n\n```python\nprint(%d)\n```" % (i, i)}]
        store.chat_save(c)
        return c["id"]

    def open(self, hash_):
        self.page.goto(self.base + hash_)
        self.page.wait_for_selector("#rail a")

    def until(self, expr, seconds=10):
        """Wartet auf einen Zustand der Seite (page.wait_for_function geht nicht: Die Inhaltsrichtlinie verbietet eval)."""
        end = time.time() + seconds
        while not self.page.evaluate(expr):
            self.assertLess(time.time(), end, "nicht eingetreten: " + expr)
            self.page.wait_for_timeout(40)

    def send(self, text="Los"):
        self.page.fill("#input", text)
        self.page.press("#input", "Enter")

    def idle(self):
        self.until("CH.messages.length > 0")
        self.until("!BUSY && !live")

    def test_every_page_opens(self):
        self.open("#/chat/" + self.chat(2))
        for view in ("chat", "agents", "agents/" + self.agent_id, "skills", "models", "web", "settings"):
            self.page.evaluate("v => { location.hash = '#/' + v; }", view)
            self.until("document.querySelector('#main').childElementCount > 0")
            self.page.wait_for_timeout(300)
            self.assertEqual(self.page.locator(".errbox").all_inner_texts(), [], view)
        self.assertEqual(self.errors, [])

    def test_markdown(self):
        self.open("#/settings")
        html = lambda s: self.page.evaluate("s => md(s).innerHTML", s)      # noqa: E731
        self.assertEqual(html("2 * 3 * 4"), "<p>2 * 3 * 4</p>")
        self.assertEqual(html("**`x`** und *y*"), "<p><strong><code>x</code></strong> und <em>y</em></p>")
        self.assertIn('href="https://a.de/b"', html("Siehe https://a.de/b."))
        self.assertIn("<blockquote><p>Zitat<br>zwei</p></blockquote>", html("> Zitat\n> zwei"))
        self.assertIn("<code>a\n  b</code>", html("- Punkt\n\n  ```py\n  a\n    b\n  ```"))
        self.assertIn("<code>```\nx\n```</code>", html("````\n```\nx\n```\n````"))
        self.assertNotIn("<img", html("<img src=x onerror=alert(1)>"))
        self.assertNotIn("href", html("[x](javascript:alert(1))"))

    def test_fast_switching_draws_one_chat(self):
        a, b = self.chat(3), self.chat(3)
        self.open("#/chat/" + a)
        self.page.wait_for_selector(".chathead")
        for _ in range(5):
            self.page.evaluate("([a, b]) => { location.hash = '#/chat/' + b; setTimeout(() => { location.hash = '#/chat/' + a; }, 3); }", [a, b])
            self.page.wait_for_timeout(150)
        self.assertEqual((self.page.locator(".chathead").count(), self.page.locator("#input").count()), (1, 1))
        self.assertEqual(self.page.evaluate("CH.id"), a)
        self.assertEqual(self.errors, [])

    def test_unsent_message_is_kept(self):
        self.open("#/chat/" + self.chat())
        self.page.route("**/send", lambda r: r.abort())
        self.send("Wichtiger Text")
        self.page.wait_for_selector(".toast.err")
        self.assertEqual(self.page.input_value("#input"), "Wichtiger Text")
        self.assertIn("antwortet nicht", self.page.inner_text(".toast.err"))

    def test_reader_stays_in_place_when_the_answer_ends(self):
        self.open("#/chat/" + self.chat(30))
        GATE.clear()
        self.send()
        self.until("document.querySelector('#msgs').innerText.includes('Absatz 29')")
        self.page.evaluate("document.querySelector('#msgs').scrollTop = 100")
        GATE.set()
        self.idle()
        self.page.wait_for_timeout(200)
        self.assertLess(abs(self.page.evaluate("document.querySelector('#msgs').scrollTop") - 100), 5)
        self.assertIn("Absatz 59", self.page.inner_text("#msgs"))

    def test_connection_loss_during_an_answer(self):
        cid = self.chat()
        self.open("#/chat/" + cid)
        GATE.clear()
        self.page.route("**/events*", lambda r: r.abort())
        self.send()
        self.until("live && live.retries >= 1")
        self.assertTrue(self.page.evaluate("BUSY"))
        self.page.unroute("**/events*")      # Verbindung wieder da: Es geht ohne Verlust weiter
        self.until("document.querySelector('#msgs').innerText.includes('Absatz 29')")
        GATE.set()
        self.idle()
        self.assertEqual(self.page.inner_text("#msgs").count("Absatz 7\n"), 1)

    def test_run_that_no_longer_exists_ends_cleanly(self):
        cid = self.chat()
        self.open("#/chat/" + cid)
        self.page.route("**/events*", lambda r: r.abort())
        self.send()
        end = time.time() + 10
        while agent.active_run(cid) and time.time() < end:      # Der Lauf ist zu Ende, die Oberfläche hat nichts davon mitbekommen
            time.sleep(0.05)
        self.idle()
        self.assertIn("Absatz 59", self.page.inner_text("#msgs"))

    def test_long_chat_opens_quickly(self):
        self.open("#/settings")
        t0 = time.time()
        self.page.evaluate("id => { location.hash = '#/chat/' + id; }", self.chat(500))
        self.page.wait_for_selector("#msgs .msg.user")
        took = time.time() - t0
        self.assertEqual(self.page.locator(".msg.user").count(), 500)
        self.assertLess(took, 4)


if __name__ == "__main__":
    unittest.main()
