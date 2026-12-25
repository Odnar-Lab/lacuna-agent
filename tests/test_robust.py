"""Störungen, mit denen das Programm zurechtkommen muss: überlastete Anbieter, kaputte Aufrufe, fremde Zeichensätze, böse Muster."""

import codecs
import hashlib
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

import support      # noqa: F401  (muss vor lacuna stehen)
from lacuna import agent, docs, download, grep, plat, store, tools, websearch      # noqa: E402


def provider(answers: list):
    """Kleiner Anbieter: antwortet der Reihe nach mit (Status, Kopfzeilen, Text) und merkt sich die Anfragen."""
    seen = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            code, head, body = answers[min(len(seen), len(answers)) - 1]
            self.send_response(code)
            for k, v in head.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(body.encode())))
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *a):
            pass
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, seen


def sse(**choice) -> str:
    return "data: %s\n\ndata: [DONE]\n\n" % json.dumps({"choices": [choice]})


OK = (200, {}, sse(delta={"content": "da"}, finish_reason="stop"))


class ProviderTests(unittest.TestCase):
    def ask(self, answers, run=None):
        srv, seen = provider(answers)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        with mock.patch.object(agent, "BUSY_WAIT", (0, 0, 0)):
            return agent.stream_completion("http://127.0.0.1:%d" % srv.server_address[1], {}, {"messages": []}, run or agent.Run("c", False)), seen

    def test_overloaded_provider_is_asked_again(self):
        res, seen = self.ask([(429, {"Retry-After": "0"}, "langsamer"), (503, {}, "voll"), OK])
        self.assertEqual((res["content"], len(seen)), ("da", 3))

    def test_gives_up_after_some_tries_and_never_waits_for_hours(self):
        with self.assertRaisesRegex(RuntimeError, "429"):
            self.ask([(429, {}, "langsamer")])
        t0 = time.time()
        with self.assertRaisesRegex(RuntimeError, "429"):
            self.ask([(429, {"Retry-After": "7200"}, "Tageslimit")])
        self.assertLess(time.time() - t0, 5)

    def test_empty_account_is_reported_at_once(self):
        srv, seen = provider([(429, {}, '{"error":{"code":"insufficient_quota"}}')])
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        with self.assertRaises(RuntimeError):
            agent.stream_completion("http://127.0.0.1:%d" % srv.server_address[1], {}, {"messages": []}, agent.Run("c", False))
        self.assertEqual(len(seen), 1)

    def test_stop_ends_the_waiting(self):
        srv, _ = provider([(429, {"Retry-After": "50"}, "x")])
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        run = agent.Run("c", False)
        threading.Timer(0.5, run.stop.set).start()
        t0 = time.time()
        res = agent.stream_completion("http://127.0.0.1:%d" % srv.server_address[1], {}, {"messages": []}, run)
        self.assertEqual(res["content"], "")
        self.assertLess(time.time() - t0, 5)

    def loop(self, answers):
        chat = {"id": "0" * 12, "agent_id": "a", "title": "t", "messages": [{"role": "user", "content": "hi"}]}
        ag = {"permission": 2, "tools": ["read_file"], "provider": "x", "model": "m", "name": "A", "context": 8000, "temperature": 0.9}
        srv, seen = provider(answers)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        with mock.patch.object(agent, "provider_for", return_value=({"type": "x"}, "http://127.0.0.1:%d" % srv.server_address[1], {})), \
                mock.patch.object(store, "chat_save"):
            agent._loop(agent.Run("c1", False), chat, ag)
        return chat["messages"], seen

    def test_cut_off_answer_is_reported(self):
        msgs, _ = self.loop([(200, {}, sse(delta={"content": "Der Anfang"}, finish_reason="length"))])
        self.assertEqual([m["role"] for m in msgs], ["user", "assistant", "error"])
        self.assertIn("abgeschnitten", msgs[-1]["content"])

    def test_malformed_tool_call_is_repeated_once_with_less_randomness(self):
        bad = (200, {}, sse(delta={"tool_calls": [{"index": 0, "id": "a", "function": {"name": "read_file", "arguments": '{"path": "a'}}]}))
        msgs, seen = self.loop([bad, OK])
        self.assertEqual([m["role"] for m in msgs], ["user", "assistant"])      # der missglückte Aufruf steht nicht im Verlauf
        self.assertEqual([b["temperature"] for b in seen], [0.9, 0.2])


class DownloadTests(unittest.TestCase):
    def test_interrupted_download_continues_with_the_running_checksum(self):
        data, seen = os.urandom(3_000_000), []

        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                at = int((self.headers.get("Range") or "bytes=0-")[6:-1])
                seen.append(at)
                self.send_response(206 if at else 200)
                self.send_header("Content-Length", str(len(data) - at))
                self.end_headers()
                self.wfile.write(data[at:at + 1_200_000])      # bricht jedes Mal ab

            def log_message(self, *a):
                pass
        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        d = tempfile.mkdtemp(prefix="la-dl-")
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        dest, url = os.path.join(d, "m.gguf"), "http://127.0.0.1:%d/m" % srv.server_address[1]
        job = {"done": 0, "total": 0, "cancel": mock.Mock(is_set=lambda: False, wait=lambda s: False)}
        download._download_retry(job, url, dest, hashlib.sha256(data).hexdigest())
        with open(dest, "rb") as f:
            self.assertEqual(f.read(), data)
        self.assertEqual((len(seen), job["done"], job["total"]), (3, len(data), len(data)))

        part = os.path.join(d, "n.gguf.part")      # nach einem Neustart des Programms: Das Vorhandene wird nachgelesen
        with open(part, "wb") as f:
            f.write(data[:2_000_000])
        job = {"done": 0, "total": 0, "cancel": job["cancel"]}
        download._download_retry(job, url, part[:-5], hashlib.sha256(data).hexdigest())
        self.assertEqual((os.path.getsize(part[:-5]), job["done"]), (len(data), len(data)))


class PageTests(unittest.TestCase):
    def text(self, page: str) -> str:
        p = websearch._Text()
        p.feed(page)
        return " ".join("".join(p.parts).split())

    def test_pages_without_head_end_or_inside_a_form_are_readable(self):
        self.assertEqual(self.text("<html><head><title>T</title><body><p>Inhalt"), "Inhalt")
        self.assertEqual(self.text("<body><form><p>Amt</p><select><option>1</select></form><script>x</script>"), "Amt")

    def test_dripping_server_and_strange_charset(self):
        r = mock.Mock(read1=lambda n: time.sleep(0.05) or b"x")
        t0 = time.time()
        self.assertTrue(websearch._read_all(r, 1000, seconds=0.5))
        self.assertLess(time.time() - t0, 2)
        r.headers.get_content_charset = lambda: "erfunden-1"
        self.assertEqual(websearch._decode(r, "ä".encode()), "ä")


class ScriptTests(unittest.TestCase):
    def test_program_name_with_a_space_is_quoted(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "installieren.sh"), encoding="utf-8") as f:
            self.assertNotRegex(f.read(), r"(--title[ =]|notify-send )Lacuna")


class FitTests(unittest.TestCase):
    def test_long_history_is_shortened_quickly(self):
        msgs = [{"role": "system", "content": "s"}]
        for i in range(3000):
            msgs += [{"role": "user", "content": "Frage %d " % i + "x" * 300}, {"role": "assistant", "content": "y" * 300}]
        t0 = time.time()
        out = agent.fit_messages(msgs, 16000)
        self.assertLess(time.time() - t0, 2)
        self.assertLessEqual(agent.est_tokens(out), 16000 * 0.85)
        self.assertEqual((out[0]["role"], out[-1]["content"]), ("system", "y" * 300))
        self.assertIn("Ältere Nachrichten", out[1]["content"])


class FileTests(unittest.TestCase):
    def setUp(self):
        self.ws = tempfile.mkdtemp(prefix="la-ws-")
        self.addCleanup(shutil.rmtree, self.ws, ignore_errors=True)
        a = store.agent_defaults()
        a.update(workspace=self.ws)
        self.ctx = tools.Ctx(a, 3)

    def put(self, name, raw):
        with open(os.path.join(self.ws, name), "wb") as f:
            f.write(raw)

    def get(self, name):
        with open(os.path.join(self.ws, name), "rb") as f:
            return f.read()

    def test_edit_keeps_the_encoding_of_the_file(self):
        for enc in ("utf-8", "utf-8-sig", "cp1252", "utf-16"):
            self.put("a.txt", "Größe\r\nalt\r\n".encode(enc))
            tools.t_edit_file({"path": "a.txt", "old": "alt", "new": "Maß"}, self.ctx)
            self.assertEqual(self.get("a.txt"), "Größe\r\nMaß\r\n".encode(enc), enc)
        self.put("a.txt", "Größe alt".encode("cp1252"))
        tools.t_edit_file({"path": "a.txt", "old": "alt", "new": "→"}, self.ctx)      # passt nicht in die Windows-Codepage
        self.assertEqual(self.get("a.txt").decode("utf-8"), "Größe →")

    def test_unknown_bytes_survive_an_edit(self):
        self.put("a.txt", b"\x81\x8d\xff alt")
        tools.t_edit_file({"path": "a.txt", "old": "alt", "new": "neu"}, self.ctx)
        self.assertEqual(self.get("a.txt"), b"\x81\x8d\xff neu")

    @unittest.skipUnless(plat.IS_WIN, "nur Windows PowerShell")
    def test_powershell_script_with_umlauts_runs(self):
        tools.t_write_file({"path": "s.ps1", "content": "Write-Output 'Größe'"}, self.ctx)
        self.assertTrue(self.get("s.ps1").startswith(codecs.BOM_UTF8))
        self.assertIn("Größe", tools.t_run_command({"command": "powershell -ExecutionPolicy Bypass -File .\\s.ps1"}, self.ctx))
        tools.t_write_file({"path": "s.py", "content": "print('Größe')"}, self.ctx)
        self.assertFalse(self.get("s.py").startswith(codecs.BOM_UTF8))

    def test_utf16_file_is_readable(self):
        self.put("log.txt", "Zeile mit Größe\r\n".encode("utf-16"))
        self.assertIn("Größe", tools.t_read_file({"path": "log.txt"}, self.ctx))

    def test_search_with_and_without_own_process(self):
        self.put("a.txt", "eins\nzwei Größe\n".encode())
        self.put("b.md", "zwei drei\n".encode())
        for pattern in ("zwei", "zwei?.*", "ZWEI \\w+"):
            out = tools.t_search_files({"pattern": pattern}, self.ctx)
            self.assertIn("a.txt:2: zwei Größe", out, pattern)
            self.assertIn("b.md:1:", out, pattern)
        self.assertNotIn("b.md", tools.t_search_files({"pattern": "zwei.*", "glob": "*.txt"}, self.ctx))
        self.assertEqual(tools.t_search_files({"pattern": "vier+"}, self.ctx), "Keine Treffer.")

    def test_a_malicious_pattern_neither_freezes_the_program_nor_loses_hits(self):
        self.put("a.txt", b"aaaa\n")
        self.put("b.txt", b"a" * 60 + b"!\n")
        ticks, end = [], threading.Event()

        def tick():
            while not end.wait(0.05):
                ticks.append(time.time())
        threading.Thread(target=tick, daemon=True).start()
        t0 = time.monotonic()
        files = [os.path.join(self.ws, n) for n in ("a.txt", "b.txt")]
        hits, why = grep.scan_apart("(a+)+$", files, time.monotonic() + 2)
        end.set()
        self.assertEqual((len(hits), why), (1, "time"))
        self.assertLess(time.monotonic() - t0, 25)      # 2 s Suche und höchstens 20 s Start auf einem ausgelasteten Rechner
        self.assertGreater(len(ticks), 15)      # die übrigen Threads liefen weiter

    def test_stop_ends_the_search(self):
        self.put("b.txt", b"a" * 60 + b"!\n")
        stop = threading.Event()
        threading.Timer(0.7, stop.set).start()
        hits, why = grep.scan_apart("(a+)+$", [os.path.join(self.ws, "b.txt")], time.monotonic() + 20, stop)
        self.assertEqual(why, "stop")

    def test_attachments_in_windows_encoding_and_broken_documents(self):
        for enc in ("cp1252", "utf-8", "utf-16"):
            self.put("a.txt", "Größe".encode(enc))
            self.assertEqual(docs.extract(os.path.join(self.ws, "a.txt"))[0], "Größe", enc)
        self.put("lang.txt", ("Größe ä\n" * 40000).encode())      # am Schnitt darf kein halbes Zeichen den Zeichensatz verfälschen
        self.assertNotIn("Ã", docs.extract(os.path.join(self.ws, "lang.txt"))[0])
        self.put("a.docx", b"PK\x03\x04kaputt")
        text, note = docs.extract(os.path.join(self.ws, "a.docx"))
        self.assertIsNone(text)
        self.assertTrue(note)

    def test_risky_patterns(self):
        for p in ("(a+)+", "(x*)*", ".*a.*b.*c.*d"):
            self.assertTrue(grep.is_risky(p), p)
        for p in ("abc", "def \\w+\\(", "a.*b"):
            self.assertFalse(grep.is_risky(p), p)


if __name__ == "__main__":
    unittest.main()
