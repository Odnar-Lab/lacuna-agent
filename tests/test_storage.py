"""Speicherung und Server: gleichzeitige Zugriffe, unvollständige Daten, Fensterende, Auslieferung der Oberfläche."""

import gzip
import http.client
import json
import os
import socket
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from unittest import mock

import support      # noqa: F401  (muss vor lacuna stehen)
from support import Base
from lacuna import app, groups, plat, privmark, store      # noqa: E402
from lacuna.api import system      # noqa: E402


class StoreTests(unittest.TestCase):
    def test_half_emoji_does_not_prevent_saving(self):
        c = store.chat_new("agent", "Emoji")
        self.addCleanup(store.chat_delete, c["id"])
        c["messages"].append({"role": "assistant", "content": "kaputt \ud83d da"})
        store.chat_save(c)
        self.assertEqual(store.chat_get(c["id"])["messages"][0]["content"], "kaputt ? da")

    def test_failed_write_keeps_the_old_file(self):
        path = os.path.join(store.APPDIR, "probe.json")
        self.addCleanup(os.remove, path)
        store.write_json(path, {"a": 1})
        with mock.patch.object(store, "_replace", side_effect=OSError), self.assertRaises(OSError):
            store.write_json(path, {"a": 2})
        with open(path, encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"a": 1})
        self.assertEqual([n for n in os.listdir(store.APPDIR) if n.endswith(".tmp")], [])

    def test_many_threads_at_once(self):
        errors, end = [], time.time() + 1.5

        def work(n):
            try:
                while time.time() < end:
                    c = store.chat_new("agent", "T%d" % n)
                    store.chat_list()
                    store.audit("probe", n=n)
                    store.get()
                    store.chat_delete(c["id"])
            except Exception as e:      # noqa: BLE001
                errors.append(repr(e))
        ts = [threading.Thread(target=work, args=(n,)) for n in range(6)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(errors, [])
        with open(store.AUDIT_PATH, encoding="utf-8") as f:
            for line in f:
                json.loads(line)

    def test_keys_are_found_with_and_without_websearch(self):
        prov, web = {"api_key": "keyring:a"}, {"api_key": "keyring:b"}
        self.assertEqual(store._keyring_refs({"providers": [prov]}), {"keyring:a"})
        self.assertEqual(store._keyring_refs({"providers": [prov], "websearch": web}), {"keyring:a", "keyring:b"})

    def test_cached_files_follow_changes_and_survive_damage(self):
        privmark.set_lifted("c1", ["x"])
        self.assertEqual(privmark.record("c1")["lifted"], ["x"])
        with mock.patch("builtins.open", side_effect=AssertionError("unnötig gelesen")):
            self.assertEqual(privmark.record("c1")["lifted"], ["x"])
        privmark.forget("c1")
        self.assertEqual(privmark.record("c1")["lifted"], [])
        g = groups.create("folder", "Ablage")
        groups.all_groups()[0]["name"] = "verändert"
        self.assertEqual(groups.get(g["id"])["name"], "Ablage")
        groups.dissolve(g["id"])
        with open(groups._file.path, "w", encoding="utf-8") as f:
            f.write("{kaputt")
        self.assertEqual(groups.all_groups(), [])
        os.remove(groups._file.path)


class WebTests(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        cls.srv.daemon_threads = True
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.sport = cls.srv.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        super().tearDownClass()

    def get(self, path, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.sport, timeout=20)
        c.request("GET", path, headers={k.replace("_", "-"): v for k, v in headers.items()})
        r = c.getresponse()
        return r, r.read()

    def test_scripts_are_packed_and_only_sent_after_a_change(self):
        r, plain = self.get("/app.js")
        self.assertEqual((r.status, r.headers["Content-Type"]), (200, "text/javascript; charset=utf-8"))
        r2, packed = self.get("/app.js", Accept_Encoding="gzip, br")
        self.assertEqual(gzip.decompress(packed), plain)
        self.assertLess(len(packed), len(plain) / 2)
        r3, body = self.get("/app.js", If_None_Match=r2.headers["ETag"])
        self.assertEqual((r3.status, body), (304, b""))

    def test_types_do_not_come_from_the_registry(self):
        for name, kind in (("a.js", "text/javascript; charset=utf-8"), ("a.PNG", "image/png"), ("a.xyz", "application/octet-stream")):
            self.assertEqual(plat.content_type(name), kind)

    def raw(self, text: bytes) -> bytes:
        with socket.create_connection(("127.0.0.1", self.sport), timeout=5) as s:
            s.sendall(text)
            return s.recv(4096)

    def test_unknown_clients_cannot_send_large_bodies(self):
        """Ohne Anmeldung antwortet der Server sofort, statt auf 10 MB zu warten."""
        head = b"POST /api/chats HTTP/1.1\r\nHost: 127.0.0.1\r\nX-Lacuna: 1\r\nX-Real-IP: 1.2.3.4\r\nContent-Length: 10000000\r\n\r\n"
        self.assertIn(b" 401 ", self.raw(head).split(b"\r\n")[0])

    def test_strange_requests_get_an_answer(self):
        self.assertIn(b" 400 ", self.raw(b"GET http://[ HTTP/1.1\r\nHost: localhost\r\n\r\n").split(b"\r\n")[0])
        self.assertIn(b" 400 ", self.raw(b"POST /api/chats HTTP/1.1\r\nHost: localhost\r\nX-Lacuna: 1\r\nContent-Length: x\r\n\r\n").split(b"\r\n")[0])

    def test_silent_client_is_dropped(self):
        with mock.patch.object(app.Handler, "timeout", 0.5), socket.create_connection(("127.0.0.1", self.sport), timeout=5) as s:
            s.sendall(b"GET / HTTP/1.1\r\n")
            self.assertEqual(s.recv(100), b"")

    def test_window_reports_its_end(self):
        proc = mock.Mock(poll=lambda: 0)
        self.addCleanup(app._HEARTBEAT.__setitem__, 0, app._HEARTBEAT[0])
        self.get("/api/ping?ui=1")
        self.assertTrue(app._window_open(proc))
        self.get("/api/ping?ui=0")
        self.assertTrue(app._window_open(proc))      # könnte ein Neuladen sein: ein paar Sekunden abwarten
        with mock.patch.object(app.time, "time", return_value=time.time() + 10):
            self.assertFalse(app._window_open(proc))
        self.get("/api/ping?ui=1")
        self.assertTrue(app._window_open(proc))


class QuitTests(unittest.TestCase):
    def quit(self, reopened):
        self.addCleanup(system._HEARTBEAT.__setitem__, 0, system._HEARTBEAT[0])
        system._HEARTBEAT[0] = 0
        left = [3]

        def busy():
            left[0] -= 1
            if reopened:
                system._HEARTBEAT[0] = time.time() + 10
            return "Download" if left[0] else ""
        with mock.patch.object(system, "busy", busy), mock.patch.object(system, "_stop_heavy"), \
                mock.patch.object(system.llama.MANAGER, "stop"), mock.patch.object(system.browser, "stop_all"), \
                mock.patch.object(system.os, "_exit") as end:
            system._quit_when_idle(0.01)
        return end.called

    def test_quits_after_the_work(self):
        self.assertTrue(self.quit(False))

    def test_stays_when_the_window_is_open_again(self):
        self.assertFalse(self.quit(True))


class TailscaleTests(unittest.TestCase):
    def test_slow_tailscale_does_not_block_pages(self):
        r = app.Remote()
        answers = iter([{"installed": True, "ip": "100.64.0.1", "dns": ""}, {"installed": True, "ip": "100.64.0.2", "dns": ""}])
        slow = threading.Event()

        def ask():
            a = next(answers)
            if a["ip"].endswith("2"):
                slow.wait(5)
            return a
        with mock.patch.object(r, "_ask_tailscale", ask):
            self.assertEqual(r.tailscale()["ip"], "100.64.0.1")
            r._cache = (time.monotonic() - 60, r._cache[1])
            t0 = time.time()
            self.assertEqual([r.tailscale()["ip"] for _ in range(20)], ["100.64.0.1"] * 20)
            self.assertLess(time.time() - t0, 1)
            slow.set()
            end = time.time() + 5
            while r.tailscale()["ip"] != "100.64.0.2" and time.time() < end:
                time.sleep(0.02)
            self.assertEqual(r.tailscale()["ip"], "100.64.0.2")

    def test_remote_access_starts_later(self):
        """Autostart: Tailscale hat beim Start noch keine Adresse."""
        r = app.Remote()
        with mock.patch.object(app.store, "get", return_value={"remote": {"enabled": True}}), \
                mock.patch.object(r, "tailscale", return_value={"ip": "100.64.0.1"}), \
                mock.patch.object(r, "apply") as apply, mock.patch.object(app.time, "sleep", side_effect=[None, SystemExit]):
            with self.assertRaises(SystemExit):
                r.watch()
        apply.assert_called_once()


if __name__ == "__main__":
    unittest.main()
