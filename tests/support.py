"""Gemeinsames für alle Tests: eigener Datenordner, nachgestelltes Modell und Basisklasse.

Jede Testdatei importiert dieses Modul zuerst, damit kein Test den echten Datenordner berührt."""

import os
import sys
import tempfile
import json
import threading
import time
import unittest
import unittest.mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

os.environ["LACUNA_LANG"] = "de"      # Tests prüfen deutsche Texte, unabhängig von der Systemsprache
HOME = tempfile.mkdtemp(prefix="lacuna-test-")
os.environ["LACUNA_HOME"] = HOME
os.environ["LACUNA_STARTUP_DIR"] = os.path.join(HOME, "startup")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lacuna import llama, store      # noqa: E402

store.load()
llama.devices = lambda: []      # Tests dürfen nicht davon abhängen, was in diesem Rechner steckt



# ---------------------------------------------------------------- Mock-Modell (OpenAI-kompatibel, Streaming)

class MockLLM(BaseHTTPRequestHandler):
    seen = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        body = json.dumps({"data": [{"id": "mock-1"}, {"id": "mock-2"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        MockLLM.seen.append(req)
        last = req["messages"][-1]
        if last["role"] == "tool":
            chunks = [{"choices": [{"delta": {"content": "Erledigt: " + last["content"][:40]}}]}]
        elif req.get("tools"):
            chunks = [
                {"choices": [{"delta": {"reasoning_content": "Ich schreibe die Datei."}}]},
                {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c1", "function": {
                    "name": "write_file", "arguments": '{"path":"hallo.txt",'}}]}}]},
                {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {
                    "arguments": '"content":"Hallo Welt","purpose":"Legt hallo.txt mit einem Gruß an, damit du die Funktion testen kannst."}'}}]}}]},
            ]
        else:
            chunks = [{"choices": [{"delta": {"content": "Ohne Werkzeuge."}}]}]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for c in chunks:
            self.wfile.write(b"data: " + json.dumps(c).encode() + b"\n\n")
        self.wfile.write(b"data: [DONE]\n\n")


def start_mock():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), MockLLM)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def wait_events(run, timeout=15):
    end, out, i = time.time() + timeout, [], 0
    while time.time() < end:
        evs, done = run.wait(i, 0.5)
        out += evs
        i += len(evs)
        if done and not evs:
            return out
    raise AssertionError("Lauf wurde nicht fertig: %s" % [e["type"] for e in out])


def make_agent(perm, ws, port, **kw):
    a = store.agent_defaults()
    a.update(id=store.new_id(), name="Test", provider="mock", model="mock-1", permission=perm, workspace=ws, **kw)
    return a


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mock = start_mock()
        cls.port = cls.mock.server_address[1]
        store.update(lambda c: c["providers"].append(
            {"id": "mock", "name": "Mock", "type": "openai", "base_url": "http://127.0.0.1:%d/v1" % cls.port,
             "api_key": store.seal("geheim"), "models": []}))
        cls.ws = tempfile.mkdtemp(prefix="la-ws-")


PNG_1PX = ("data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg==")


# ---------------------------------------------------------------- Optimierung und GGUF

class FakeMgr:
    def status(self):
        return {"state": "stopped"}

    def stop(self):
        pass
