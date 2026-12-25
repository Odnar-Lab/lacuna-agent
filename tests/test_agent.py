"""Ablauf der Agenten: Werkzeugschleife, Abbruch, Verlauf und Skills."""

import json
import os
import tempfile
import threading
import time
import unittest
import unittest.mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import support      # noqa: F401  (muss vor lacuna stehen)
from support import Base, MockLLM, make_agent, wait_events
from lacuna import agent, plat, skills, store, tools      # noqa: E402


# ---------------------------------------------------------------- Fähigkeiten

class SkillTests(Base):
    def test_roundtrip_and_slash(self):
        s = skills.save("Wochenbericht Büro", "Erstellt den Wochenbericht", "1. Lies die Notizen.\n2. Schreibe Bericht.")
        self.assertEqual(s["slug"], "wochenbericht-buero")
        self.assertIn("Erstellt den Wochenbericht", [x["description"] for x in skills.list_skills()])
        text, shown = agent.expand_skill("/wochenbericht-buero für KW 12")
        self.assertIn("Lies die Notizen", text)
        self.assertIn("KW 12", text)
        self.assertEqual(shown, "/wochenbericht-buero für KW 12")
        self.assertEqual(agent.expand_skill("/gibtsnicht x")[0], "/gibtsnicht x")
        p = skills.parse(skills.render(s["name"], s["description"], s["body"]))
        self.assertEqual((p["name"], p["body"]), (s["name"], s["body"]))
        skills.delete(s["slug"])
        self.assertIsNone(skills.get(s["slug"]))

    def test_tools(self):
        c = tools.Ctx({"workspace": self.ws}, 2)
        ok, _ = tools.execute("save_skill", {"name": "Test X", "description": "d", "instructions": "tu das"}, c)
        self.assertTrue(ok)
        self.assertIn("tu das", tools.execute("use_skill", {"name": "Test X"}, c)[1])
        self.assertFalse(tools.execute("use_skill", {"name": "nix"}, c)[0])
        self.assertIsNone(skills.get("../x"))


# ---------------------------------------------------------------- Agenten-Ablauf

class AgentTests(Base):
    def run_agent(self, perm, decide=None, **kw):
        MockLLM.seen.clear()
        a = make_agent(perm, self.ws, self.port, **kw)
        chat = store.chat_new(a["id"])
        run = agent.start(chat, a, "Schreibe hallo.txt", remote=False)
        if decide is not None:
            end = time.time() + 10
            while time.time() < end and not run.pending:
                time.sleep(0.05)
            self.assertTrue(run.pending, "keine Freigabe angefragt")
            cid = next(iter(run.pending))
            self.assertTrue(agent.approve(run.id, cid, decide))
        return wait_events(run), chat

    def test_class2_approve(self):
        p = os.path.join(self.ws, "hallo.txt")
        if os.path.exists(p):
            os.remove(p)
        evs, chat = self.run_agent(2, True)
        types = [e["type"] for e in evs]
        self.assertIn("approval", types)
        self.assertEqual(types[-1], "done")
        self.assertEqual(open(p, encoding="utf-8").read(), "Hallo Welt")
        self.assertTrue(any(e["type"] == "delta" and "Erledigt" in e["text"] for e in evs))
        roles = [m["role"] for m in store.chat_get(chat["id"])["messages"]]
        self.assertEqual(roles, ["user", "assistant", "tool", "assistant"])
        self.assertEqual(MockLLM.seen[0]["messages"][0]["role"], "system")
        self.assertNotIn("reasoning", json.dumps(MockLLM.seen[1]["messages"]))   # Denken wird nicht zurückgeschickt

    def test_class2_deny(self):
        p = os.path.join(self.ws, "hallo.txt")
        if os.path.exists(p):
            os.remove(p)
        evs, _ = self.run_agent(2, False)
        self.assertFalse(os.path.exists(p))
        self.assertTrue(any(e["type"] == "tool_result" and not e["ok"] for e in evs))

    def test_class1_has_no_write_tool(self):
        evs, _ = self.run_agent(1)
        sent = MockLLM.seen[0].get("tools", [])
        self.assertNotIn("write_file", [t["function"]["name"] for t in sent])
        self.assertTrue(any(e["type"] == "delta" for e in evs))

    def test_class3_auto_and_remote_downgrade(self):
        p = os.path.join(self.ws, "hallo.txt")
        if os.path.exists(p):
            os.remove(p)
        evs, _ = self.run_agent(3)
        self.assertNotIn("approval", [e["type"] for e in evs])
        self.assertTrue(os.path.exists(p))
        os.remove(p)
        MockLLM.seen.clear()
        a = make_agent(3, self.ws, self.port)
        chat = store.chat_new(a["id"])
        run = agent.start(chat, a, "x", remote=True)         # Fernzugriff: Klasse 3 wird zu 2
        end = time.time() + 10
        while time.time() < end and not run.pending:
            time.sleep(0.05)
        self.assertTrue(run.pending)
        run.stop.set()
        wait_events(run)

    def test_fit_messages(self):
        msgs = [{"role": "system", "content": "s"}]
        for i in range(30):
            msgs += [{"role": "user", "content": "u%d " % i + "x" * 2000},
                     {"role": "assistant", "content": "a" * 2000}]
        out = agent.fit_messages(msgs, 8000)
        self.assertLess(agent.est_tokens(out), 8000 * 0.8)
        self.assertEqual(out[0]["role"], "system")
        self.assertEqual(out[-1], msgs[-1])
        self.assertEqual(out[1]["role"], "user")


class HistoryWordSearchTests(unittest.TestCase):
    def test_several_words_are_found_apart_and_the_user_comes_first(self):
        msgs = [{"role": "user", "content": "beide Seiten nebeneinander und die vier Shelf oben rechts gruppieren"},
                {"role": "tool", "name": "read_file", "content": "shelf = gruppieren(nebeneinander)"},
                {"role": "user", "content": "danke"}]
        ctx = tools.Ctx({"workspace": tempfile.gettempdir()}, 1)
        ctx.chat = {"id": "abcdef012345", "messages": msgs}
        ok, out = tools.execute("search_history", {"query": "Shelf gruppieren nebeneinander"}, ctx)
        self.assertTrue(ok, out)
        self.assertIn("einzelnen Wörtern", out)
        self.assertLess(out.index("#0 "), out.index("#1 "))
        self.assertNotIn("#2 ", out)
        self.assertIn("Keine Treffer", tools.execute("search_history", {"query": "Gefrierschrank Verbrauch"}, ctx)[1])


class AuthHeaderTests(unittest.TestCase):
    def test_anthropic_models_use_x_api_key(self):
        h = agent.auth_headers("https://api.anthropic.com/v1", "sk-ant-x", models=True)
        self.assertEqual(h["x-api-key"], "sk-ant-x"); self.assertNotIn("Authorization", h)
        self.assertIn("anthropic-version", h)
        chat = agent.auth_headers("https://api.anthropic.com/v1", "sk-ant-x")
        self.assertEqual(chat["Authorization"], "Bearer sk-ant-x"); self.assertEqual(chat["x-api-key"], "sk-ant-x")

    def test_other_providers_keep_bearer(self):
        self.assertEqual(agent.auth_headers("https://api.openai.com/v1", "k"), {"Authorization": "Bearer k"})
        self.assertEqual(agent.auth_headers("http://127.0.0.1:1234/v1", ""), {})


class StopTests(unittest.TestCase):
    def silent_server(self, before_headers):
        done = threading.Event()

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if before_headers:
                    done.wait(15)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self.wfile.write(b": start\n\n")
                self.wfile.flush()
                done.wait(15)          # danach schweigt das Modell (Denkphase)

            def log_message(self, *a):
                pass
        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        return srv, done

    def check(self, before_headers):
        srv, done = self.silent_server(before_headers)
        run = agent.Run("c", False)
        res = {}
        t0 = time.time()
        th = threading.Thread(target=lambda: res.update(agent.stream_completion(
            "http://127.0.0.1:%d" % srv.server_address[1], {}, {"messages": []}, run)), daemon=True)
        th.start()
        time.sleep(0.6)
        run.stop.set()
        th.join(3)
        took = time.time() - t0
        done.set()
        srv.shutdown()
        self.assertFalse(th.is_alive(), "Stopp wirkt nicht")
        self.assertLess(took, 2.5)

    def test_stop_while_model_is_silent(self):
        self.check(False)

    def test_stop_while_waiting_for_first_byte(self):
        self.check(True)

    def test_stop_kills_running_command(self):
        ws = tempfile.mkdtemp(prefix="la-ws-")
        a = store.agent_defaults()
        a.update(workspace=ws)
        ctx = tools.Ctx(a, 3)
        ctx.stop = threading.Event()
        threading.Timer(0.7, ctx.stop.set).start()
        t0 = time.time()
        cmd = "Start-Sleep 20" if plat.IS_WIN else "sleep 20"
        out = tools.t_run_command({"command": cmd, "timeout": 60}, ctx)
        self.assertLess(time.time() - t0, 5)
        self.assertIn("gestoppt", out)


class StreamRobustnessTests(unittest.TestCase):
    def test_distinct_ids_with_same_index_become_separate_calls(self):
        chunks = [
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "a", "function": {"name": "read_file", "arguments": "{\"path\":\"1\"}"}}]}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "b", "function": {"name": "list_dir", "arguments": "{\"path\":\"2\"}"}}]}}]},
        ]
        body = "".join("data: %s\n\n" % json.dumps(c) for c in chunks) + "data: [DONE]\n\n"

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                data = body.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass
        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            run = agent.Run("c", False)
            res = agent.stream_completion("http://127.0.0.1:%d" % srv.server_address[1], {}, {"messages": []}, run)
        finally:
            srv.shutdown()
        self.assertEqual([c["function"]["name"] for c in res["tool_calls"]], ["read_file", "list_dir"])


# ---------------------------------------------------------------- Kontext auslagern

class HistoryTests(unittest.TestCase):
    def make_chat(self, rounds=8, size=900):
        msgs = []
        for r in range(rounds):
            msgs.append({"role": "user", "content": "Frage %d " % r + "x" * size})
            msgs.append({"role": "assistant", "content": "Antwort %d " % r + "y" * size})
        return {"id": store.new_id(), "agent_id": "a", "title": "t", "messages": msgs}

    def test_rolls_summary_without_deleting(self):
        chat = self.make_chat()
        before = json.dumps(chat["messages"])
        run = agent.Run("t1", False)
        calls = []
        orig = agent.summarize
        agent.summarize = lambda *a, **k: (calls.append(a), "Kurzfassung: Hafen")[1]
        try:
            msgs = agent.prepare_messages(run, chat, {"auto_summary": True}, "SYS", 2000, 100, ({"type": "llama"}, "", {}))
        finally:
            agent.summarize = orig
        self.assertEqual(json.dumps(chat["messages"]), before)            # nichts gelöscht
        self.assertEqual(len(calls), 1)
        upto = chat["summary"]["upto"]
        self.assertGreater(upto, 0)
        self.assertEqual(chat["messages"][upto]["role"], "user")          # Schnitt liegt an einer Rundengrenze
        self.assertIn("Kurzfassung: Hafen", msgs[0]["content"])           # Zusammenfassung steht im Systemteil
        self.assertTrue(msgs[-1]["content"].startswith("Antwort 7"))      # jüngste Runde bleibt erhalten
        self.assertNotIn("Frage 0", json.dumps(msgs))
        # Der gespeicherte Chat enthält die Zusammenfassung und geht mit dem Chat verloren
        c = store.chat_new("a")
        c["summary"] = chat["summary"]
        store.chat_save(c)
        self.assertIn("summary", store.chat_get(c["id"]))
        store.chat_delete(c["id"])
        self.assertIsNone(store.chat_get(c["id"]))

    def test_no_summary_when_disabled_or_small(self):
        run = agent.Run("t1", False)
        chat = self.make_chat(rounds=2, size=10)
        agent.prepare_messages(run, chat, {"auto_summary": True}, "SYS", 32768, 100, ({"type": "llama"}, "", {}))
        self.assertNotIn("summary", chat)
        big = self.make_chat()
        agent.prepare_messages(run, big, {"auto_summary": False}, "SYS", 2000, 100, ({"type": "llama"}, "", {}))
        self.assertNotIn("summary", big)

    def test_failed_summary_keeps_running(self):
        chat = self.make_chat()
        run = agent.Run("t1", False)
        orig = agent.summarize

        def boom(*a, **k):
            raise RuntimeError("Modell nicht erreichbar")
        agent.summarize = boom
        try:
            msgs = agent.prepare_messages(run, chat, {"auto_summary": True}, "SYS", 2000, 100, ({"type": "llama"}, "", {}))
        finally:
            agent.summarize = orig
        self.assertNotIn("summary", chat)
        self.assertEqual(len(chat["messages"]), 16)
        self.assertTrue(any(e["type"] == "status" and "Zusammenfassen nicht möglich" in e["text"] for e in run.events))
        self.assertLess(agent.est_tokens(msgs), 2000)

    def test_search_history_tool(self):
        chat = self.make_chat(rounds=3, size=5)
        chat["messages"][2]["content"] = "Der Pfad ist C:\\Daten\\Bericht.docx"
        ctx = tools.Ctx({"workspace": tempfile.mkdtemp(), "extra_dirs": []}, 1)
        ctx.chat = chat
        names = {s["function"]["name"] for s in tools.schemas(["search_history"], 1)}
        self.assertEqual(names, {"search_history"})                        # auch in Klasse 1 erlaubt
        ok, out = tools.execute("search_history", {"query": "Bericht"}, ctx)
        self.assertTrue(ok)
        self.assertIn("#2", out)
        self.assertIn("Bericht.docx", out)
        ok, out = tools.execute("search_history", {"index": 2}, ctx)
        self.assertIn("C:\\Daten", out)
        ok, out = tools.execute("search_history", {"index": 99}, ctx)
        self.assertFalse(ok)
        ok, out = tools.execute("search_history", {}, ctx)
        self.assertIn("#0 Nutzer", out)

    def test_breakdown_and_enabled(self):
        chat = self.make_chat(rounds=2, size=30)
        info = agent.breakdown("SYS", [], chat, agent.llm_messages(chat, "SYS"), 1000)
        self.assertEqual(info["used"], sum(info["parts"].values()))
        self.assertGreater(info["parts"]["user"], 0)
        self.assertGreater(info["parts"]["assistant"], 0)
        self.assertNotIn("search_history", agent.enabled_tools({"tools": ["read_file"]}, chat))
        chat["summary"] = {"text": "x", "upto": 2}
        self.assertIn("search_history", agent.enabled_tools({"tools": ["read_file"]}, chat))


class LoopGuard0322(unittest.TestCase):
    def _call(self, i, name, args):
        import json as _j
        return {"id": "c%d" % i, "type": "function", "function": {"name": name, "arguments": _j.dumps(args)}}

    def test_history_search_ignores_own_calls(self):
        chat = {"messages": [
            {"role": "user", "content": "Angebot 12345 lesen"},
            {"role": "assistant", "content": "", "tool_calls": [self._call(1, "search_history", {"query": "Angebot 12345"})]},
            {"role": "tool", "name": "search_history", "content": "#0 [Nutzer] Angebot 12345 lesen"}]}
        ctx = tools.Ctx({"id": "aaaaaaaaaaaa", "workspace": tempfile.mkdtemp()}, 2)
        ctx.chat = chat
        out = tools.t_search_history({"query": "Angebot 12345"}, ctx)
        self.assertIn("#0", out)
        self.assertNotIn("#1", out)
        self.assertNotIn("#2", out)

    def test_repeated_call_warns_then_stops(self):
        from lacuna import agent
        agent_cfg = {"id": "bbbbbbbbbbbb", "name": "T", "workspace": tempfile.mkdtemp()}
        ctx = tools.Ctx(agent_cfg, 2)
        chat = {"id": "cccccccccccc", "messages": []}
        run = agent.Run("cccccccccccc", False)
        allowed = {"list_dir"}
        outs = []
        for i in range(5):
            agent._run_tool(run, chat, agent_cfg, ctx, allowed, self._call(i, "list_dir", {"path": "."}))
            outs.append(chat["messages"][-1])
        self.assertTrue(outs[0]["ok"] is True or outs[0]["ok"] == "True" or outs[0]["ok"])
        self.assertFalse(outs[2]["ok"])
        self.assertIn("schon", outs[2]["content"])
        self.assertTrue(run.loop_stop)
        # ein anderer Aufruf setzt den Zähler zurück
        run2 = agent.Run("cccccccccccc", False)
        for i in range(2):
            agent._run_tool(run2, chat, agent_cfg, ctx, allowed, self._call(i, "list_dir", {"path": "."}))
        agent._run_tool(run2, chat, agent_cfg, ctx, allowed, self._call(9, "list_dir", {"path": ".."}))
        agent._run_tool(run2, chat, agent_cfg, ctx, allowed, self._call(10, "list_dir", {"path": "."}))
        self.assertTrue(chat["messages"][-1]["ok"])


    def test_many_different_history_searches_warn_then_stop(self):
        from lacuna import agent
        agent_cfg = {"id": "eeeeeeeeeeee", "name": "T", "workspace": tempfile.mkdtemp()}
        ctx = tools.Ctx(agent_cfg, 2)
        ctx.chat = chat = {"id": "ffffffffffff", "messages": []}
        run = agent.Run("ffffffffffff", False)
        allowed = {"search_history", "list_dir"}
        res = []
        for i in range(12):                       # jedes Mal ein anderer Suchtext: der gleiche-Aufruf-Schutz greift nicht
            agent._run_tool(run, chat, agent_cfg, ctx, allowed, self._call(i, "search_history", {"query": ["alpha", "beta", "gamma", "delta", "epsilon", "zeta", "eta", "theta", "iota", "kappa", "lambda", "sigma"][i] + " suche"}))
            res.append(chat["messages"][-1])
        self.assertTrue(res[4]["ok"])             # bis zum 5. Aufruf wird gesucht
        self.assertFalse(res[5]["ok"])            # ab dem 6. Hinweis
        self.assertIn("arbeitsstand.md", res[5]["content"])
        self.assertTrue(run.loop_stop)            # ab dem 12. Abbruch
        run2 = agent.Run("ffffffffffff", False)   # ein anderes Werkzeug dazwischen setzt die Reihe zurück
        for i in range(5):
            agent._run_tool(run2, chat, agent_cfg, ctx, allowed, self._call(i, "search_history", {"query": "x%d" % i}))
        agent._run_tool(run2, chat, agent_cfg, ctx, allowed, self._call(20, "list_dir", {"path": "."}))
        agent._run_tool(run2, chat, agent_cfg, ctx, allowed, self._call(21, "search_history", {"query": "neu"}))
        self.assertTrue(chat["messages"][-1]["ok"])
        self.assertFalse(getattr(run2, "loop_stop", False))


    def test_similar_history_searches_are_stopped_but_different_ones_pass(self):
        from lacuna import agent
        cfg = {"id": "aaaabbbbcccc", "name": "T", "workspace": tempfile.mkdtemp()}
        ctx = tools.Ctx(cfg, 2)
        ctx.chat = chat = {"id": "ddddeeeeffff", "messages": []}
        run = agent.Run("ddddeeeeffff", False)
        allowed = {"search_history", "list_dir"}
        base = "Angebot 12345 Präsentation Folien PowerPoint Hochschule Master"
        res = []
        for i in range(6):                         # immer fast derselbe Text, nur ein Wort anders
            agent._run_tool(run, chat, agent_cfg := cfg, ctx, allowed, self._call(i, "search_history", {"query": base + " v%d" % i}))
            res.append(chat["messages"][-1])
        self.assertTrue(res[1]["ok"])              # erste Wiederholung ist noch erlaubt
        self.assertFalse(res[3]["ok"])             # ab der dritten ähnlichen Suche Hinweis
        self.assertIn("deutlich", res[3]["content"])
        self.assertTrue(run.loop_stop)             # ab der sechsten Abbruch
        run2 = agent.Run("ddddeeeeffff", False)    # deutlich verschiedene Suchen laufen normal
        for i, q in enumerate(["Rahmenvertrag Tische", "Stuhl Muster Preis", "Container Beispiel", "Bistrotisch Maße", "Skill Outlook"]):
            agent._run_tool(run2, chat, cfg, ctx, allowed, self._call(30 + i, "search_history", {"query": q}))
            self.assertTrue(chat["messages"][-1]["ok"], q)
        self.assertFalse(getattr(run2, "loop_stop", False))


if __name__ == "__main__":
    unittest.main()
