"""„Optimierung abbrechen“ muss mitten in einer Messung sofort wirken."""

import socket
import subprocess
import sys
import time
import unittest
from unittest import mock

import support      # noqa: F401  (muss vor lacuna stehen)
from lacuna import hw, llama, optimize      # noqa: E402

# Nachgestellter llama-server: lädt sofort, antwortet erst nach einer Minute und überhört die Bitte, sich zu beenden
SERVER = r"""
import signal, sys, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
signal.signal(signal.SIGTERM, signal.SIG_IGN)
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        self.send_response(int(sys.argv[2])); self.send_header("Content-Length", "0"); self.end_headers()
    def do_POST(self):
        print("Anfrage", flush=True); time.sleep(60)
ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
"""
MODEL = {"id": "m", "path": "m", "name": "m", "size": 1, "blocks": 4, "experts": 0, "nextn": 0, "ctx_train": 0, "mmproj": None}


class CancelTests(unittest.TestCase):
    def cancel_during(self, health, marker):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        mgr = llama.Manager()
        self.addCleanup(mgr.kill)
        o = optimize.Optimizer(mgr)
        with mock.patch.object(mgr, "port", lambda: port), mock.patch.object(llama, "find_exe", lambda: sys.executable), \
                mock.patch.object(llama, "find_model", lambda _i: MODEL), mock.patch.object(hw, "graphics", lambda: None), \
                mock.patch.object(hw, "power", lambda: {"ac": True, "battery": None}), \
                mock.patch.object(llama, "build_cmd", lambda *_a: [sys.executable, "-c", SERVER, str(port), str(health)]):
            o.start("m", 0)
            end = time.time() + 20
            while time.time() < end and not marker(mgr):
                time.sleep(0.05)
            self.assertTrue(marker(mgr), "die Messung hat nicht begonnen")
            proc, began = mgr.proc, time.time()
            o.stop()
            o.thread.join(20)
            took = time.time() - began
        self.assertEqual(o.state, "cancelled")
        self.assertIsNotNone(proc.poll())
        self.assertLess(took, 5)
        self.assertFalse(o.status()["cancelling"])

    def test_during_a_measurement(self):
        # ganze Zeile: Die protokollierte Startzeile enthält den Quelltext des Servers und damit das Wort auch schon
        self.cancel_during(200, lambda m: "Anfrage" in m.log_tail().splitlines())

    def test_while_the_model_is_loading(self):
        self.cancel_during(503, lambda m: m.proc is not None and m._probe_health(1) == "loading")

    def test_does_not_touch_a_model_when_nothing_is_optimized(self):
        mgr = llama.Manager()
        mgr.proc = p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        optimize.Optimizer(mgr).stop()
        time.sleep(0.2)
        self.assertIsNone(p.poll())


if __name__ == "__main__":
    unittest.main()
