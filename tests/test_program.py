"""Programm: Betriebssysteme, Update, Verknüpfungen, Übersetzungen und Handbücher."""

import http.client
import json
import os
import tempfile
import threading
import time
import unittest
import unittest.mock
from unittest import mock

import support      # noqa: F401  (muss vor lacuna stehen)
from lacuna import agent, app, download, hw, llama, plat, shortcuts, skills, store, tools, updater, updates, window      # noqa: E402
from lacuna.api import system as api_system      # noqa: E402


class PlatformTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="la-plat-")

    ASSETS = [{"name": n} for n in (
        "cudart-llama-b13171-bin-ubuntu-cuda-12.8-x64.tar.gz", "cudart-llama-bin-win-cuda-12.4-x64.zip",
        "llama-b13171-bin-macos-arm64.tar.gz", "llama-b13171-bin-macos-x64.tar.gz",
        "llama-b13171-bin-ubuntu-x64.tar.gz", "llama-b13171-bin-ubuntu-vulkan-x64.tar.gz",
        "llama-b13171-bin-ubuntu-cuda-12.8-x64.tar.gz", "llama-b13171-bin-ubuntu-arm64.tar.gz",
        "llama-b13171-bin-win-cpu-x64.zip", "llama-b13171-bin-win-cuda-12.4-x64.zip",
        "llama-b13171-bin-win-cuda-13.5-x64.zip", "llama-b13171-bin-win-vulkan-x64.zip")]

    def pick(self, system, arch, nvidia=False, backend="auto"):
        name, files = download.pick_assets(self.ASSETS, nvidia, backend, system, arch)
        return name, [a["name"] for a in files]

    def test_llama_package_choice(self):
        self.assertEqual(self.pick("windows", "x64", True), ("cuda-12.4", ["llama-b13171-bin-win-cuda-12.4-x64.zip", "cudart-llama-bin-win-cuda-12.4-x64.zip"]))
        self.assertEqual(self.pick("windows", "x64", False)[0], "vulkan")
        self.assertEqual(self.pick("linux", "x64", True), ("cuda-12.8", ["llama-b13171-bin-ubuntu-cuda-12.8-x64.tar.gz", "cudart-llama-b13171-bin-ubuntu-cuda-12.8-x64.tar.gz"]))
        self.assertEqual(self.pick("linux", "x64", False), ("cpu", ["llama-b13171-bin-ubuntu-x64.tar.gz"]))
        self.assertEqual(self.pick("linux", "x64", False, "vulkan")[1], ["llama-b13171-bin-ubuntu-vulkan-x64.tar.gz"])
        self.assertEqual(self.pick("linux", "arm64"), ("cpu", ["llama-b13171-bin-ubuntu-arm64.tar.gz"]))
        self.assertEqual(self.pick("macos", "arm64"), ("metal", ["llama-b13171-bin-macos-arm64.tar.gz"]))
        self.assertEqual(self.pick("macos", "x64"), ("metal", ["llama-b13171-bin-macos-x64.tar.gz"]))
        with self.assertRaises(RuntimeError):
            self.pick("macos", "arm64", backend="cuda-12.8")

    def test_safe_extract_tar(self):
        import io
        import tarfile
        src = os.path.join(self.tmp, "a.tar.gz")
        with tarfile.open(src, "w:gz") as t:
            data = b"hallo"
            ti = tarfile.TarInfo("llama-b1/llama-server"); ti.size = len(data); ti.mode = 0o755
            t.addfile(ti, io.BytesIO(data))
        dest = os.path.join(self.tmp, "out")
        os.makedirs(dest)
        download._safe_extract(src, dest)
        self.assertTrue(os.path.isfile(os.path.join(dest, "llama-b1", "llama-server")))
        bad = os.path.join(self.tmp, "b.tar.gz")
        with tarfile.open(bad, "w:gz") as t:
            ti = tarfile.TarInfo("../evil.txt"); ti.size = 1
            t.addfile(ti, io.BytesIO(b"x"))
        with self.assertRaises(RuntimeError):
            download._safe_extract(bad, dest)
        link = os.path.join(self.tmp, "c.tar.gz")
        with tarfile.open(link, "w:gz") as t:
            ti = tarfile.TarInfo("l"); ti.type = tarfile.SYMTYPE; ti.linkname = "/etc/passwd"
            t.addfile(ti)
        with self.assertRaises(RuntimeError):
            download._safe_extract(link, dest)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "evil.txt")))

    def test_hw_parsers(self):
        meminfo = "MemTotal:       32000000 kB\nMemFree:  1000 kB\nMemAvailable:   16000000 kB\n"
        with unittest.mock.patch.object(hw, "_read", lambda p: meminfo):
            r = hw._ram_linux()
        self.assertEqual(r, {"total": 32000000 * 1024, "free": 16000000 * 1024})
        self.assertEqual(hw._cpulist("0-3,8,10-11"), {0, 1, 2, 3, 8, 10, 11})
        vm = "Mach Virtual Memory Statistics: (page size of 16384 bytes)\nPages free:  100.\nPages inactive:  50.\nPages speculative:  10.\n"
        def fake_run(cmd, timeout=20):
            return (0, "17179869184\n") if cmd[:2] == ["sysctl", "-n"] and cmd[2] == "hw.memsize" else (0, vm)
        with unittest.mock.patch.object(hw, "run", fake_run):
            m = hw._ram_mac()
        self.assertEqual(m, {"total": 17179869184, "free": 160 * 16384})

    def test_shell_argv(self):
        with unittest.mock.patch.object(plat, "IS_WIN", False):
            argv = plat.shell_argv("echo hi")
        self.assertEqual(argv[1:], ["-c", "echo hi"])
        with unittest.mock.patch.object(plat, "IS_WIN", True):
            self.assertEqual(plat.shell_argv("x")[0], "powershell.exe")

    def test_desktop_entry_and_mac_app(self):
        d = os.path.join(self.tmp, "sc")
        with unittest.mock.patch.object(plat, "IS_WIN", False), unittest.mock.patch.object(plat, "IS_MAC", False):
            p = os.path.join(d, "x.desktop"); os.makedirs(d)
            shortcuts._make_desktop(p, "--app")
            text = open(p, encoding="utf-8").read()
        self.assertIn("Exec=", text); self.assertIn("-m lacuna --app", text); self.assertIn("Terminal=false", text)
        app_dir = os.path.join(d, "LacunaAgent.app")
        shortcuts._make_app(app_dir, "--app")
        script = open(os.path.join(app_dir, "Contents", "MacOS", "LacunaAgent"), encoding="utf-8").read()
        self.assertIn("-m lacuna --app", script)
        import plistlib
        info = plistlib.load(open(os.path.join(app_dir, "Contents", "Info.plist"), "rb"))
        self.assertEqual(info["CFBundleExecutable"], "LacunaAgent")
        icns = open(os.path.join(app_dir, "Contents", "Resources", "LacunaAgent.icns"), "rb").read()
        self.assertEqual(icns[:4], b"icns")
        self.assertEqual(int.from_bytes(icns[4:8], "big"), len(icns))

    def test_autostart_files(self):
        d = os.path.join(self.tmp, "start")
        with unittest.mock.patch.dict(os.environ, {"LACUNA_STARTUP_DIR": d}):
            for win, mac, fname in ((False, False, "lacuna-agent.desktop"), (False, True, "org.lacuna-agent.app.plist")):
                with unittest.mock.patch.object(plat, "IS_WIN", win), unittest.mock.patch.object(plat, "IS_MAC", mac):
                    self.assertFalse(shortcuts.autostart_enabled())
                    self.assertTrue(shortcuts.autostart_set(True))
                    self.assertTrue(os.path.exists(os.path.join(d, fname)))
                    self.assertTrue(shortcuts.autostart_enabled())
                    self.assertFalse(shortcuts.autostart_set(False))
                    self.assertFalse(os.path.exists(os.path.join(d, fname)))

    def test_browser_names(self):
        for n in ("google-chrome", "chromium-browser", "/usr/bin/microsoft-edge", "Google Chrome", "msedge.exe", "brave-browser"):
            self.assertTrue(window.is_chromium(n), n)
        for n in ("firefox", "/Applications/Safari.app", "epiphany"):
            self.assertFalse(window.is_chromium(n), n)

    def test_sealed_key_other_system(self):
        self.assertEqual(store.unseal("dpapi:AAAA") if not plat.IS_WIN else "", "")
        with unittest.mock.patch.object(plat, "IS_WIN", False):
            v = store.seal("geheim")
        self.assertEqual(store.unseal(v), "geheim")

    def test_old_tool_name_migrated(self):
        store.update(lambda c: c["agents"].append(dict(store.agent_defaults(), id="migr", name="M", tools=["read_file", "run_powershell"])))
        try:
            c = store.load()
            a = next(x for x in c["agents"] if x["id"] == "migr")
            self.assertEqual(a["tools"], ["read_file", "run_command", "show_file"])      # show_file wird nachgerüstet
        finally:
            store.update(lambda c: c.update(agents=[x for x in c["agents"] if x["id"] != "migr"]))


class UpdaterTests(unittest.TestCase):
    """Aktualisierungsskript (updater.py): Prüfsumme, sicheres Entpacken, Austausch mit Sicherung, Wahl des Nutzers."""

    def make_zip(self, version="9.9.9", extra=None, tamper=None):
        import io, zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            files = {"lacuna/__init__.py": '__version__ = "%s"\n' % version, "lacuna/__main__.py": "# neu\n",
                     "lacuna/app.py": "# neu\n", "lacuna/neu.py": "# nur neu\n", "start.cmd": "neu\n", "start.sh": "neu\n",
                     "README.md": "neu\n"}
            files.update(extra or {})
            for name, text in files.items():
                z.writestr(tamper(name) if tamper else "LacunaAgent/" + name, text)
        return buf.getvalue()

    def make_install(self):
        root = tempfile.mkdtemp(prefix="la-inst-")
        self.addCleanup(lambda: __import__("shutil").rmtree(root, ignore_errors=True))
        for name, text in {"lacuna/__init__.py": '__version__ = "0.0.1"\n', "lacuna/__main__.py": "# alt\n",
                           "lacuna/app.py": "# alt\n", "lacuna/veraltet.py": "# fliegt raus\n", "start.cmd": "alt\n",
                           "start.sh": "alt\n", "meine-notiz.txt": "gehört dem Nutzer\n"}.items():
            path = os.path.join(root, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
        return root

    def read(self, root, name):
        with open(os.path.join(root, name), encoding="utf-8") as f:
            return f.read()

    def test_parse_sums(self):
        h = "a" * 64
        self.assertEqual(updater.parse_sums("%s  LacunaAgent-1.2.3.zip\n" % h, "LacunaAgent-1.2.3.zip"), h)
        self.assertEqual(updater.parse_sums("%s *LacunaAgent-1.2.3.zip" % h.upper(), "LacunaAgent-1.2.3.zip"), h)
        self.assertEqual(updater.parse_sums("%s  LacunaAgent-1.2.3.zip" % h, "LacunaAgent-1.2.4.zip"), "")      # anderer Name
        self.assertEqual(updater.parse_sums("%s  LacunaAgent-1.2.3.zip" % ("a" * 63), "LacunaAgent-1.2.3.zip"), "")   # zu kurz
        self.assertEqual(updater.parse_sums("", "x"), "")

    def test_hosts_and_redirects(self):
        for ok in ("https://github.com/x", "https://objects.githubusercontent.com/y", "https://release-assets.githubusercontent.com/z"):
            self.assertTrue(updater._host_ok(ok), ok)
        for bad in ("http://github.com/x", "https://evil.example.com/x", "https://github.com.evil.com/x", "https://evilgithubusercontent.com/x",
                    "ftp://github.com/x", "https://localhost/x"):
            self.assertFalse(updater._host_ok(bad), bad)
        with self.assertRaises(updater.UpdateError):
            updater._get("https://evil.example.com/x", 100)
        h = updater._Redirect()
        with self.assertRaises(Exception):
            h.redirect_request(unittest.mock.Mock(), None, 302, "", {}, "https://evil.example.com/x")

    def test_download_checks_hash(self):
        import hashlib
        data = self.make_zip()
        good = "%s  LacunaAgent-9.9.9.zip\n" % hashlib.sha256(data).hexdigest()
        calls = []

        def fake(sums):
            def get(url, limit):
                calls.append(url)
                return sums.encode() if url.endswith("SHA256SUMS.txt") else data
            return get
        st = updater.Status("")
        say = unittest.mock.patch.object(updater, "_say")           # enterContext gibt es erst ab Python 3.11
        say.start()
        self.addCleanup(say.stop)
        with unittest.mock.patch.object(updater, "_get", fake(good)):
            self.assertEqual(updater.download_release("9.9.9", st), data)
        self.assertTrue(all(u.startswith("https://github.com/Odnar-Lab/lacuna-agent/releases/download/v9.9.9/") for u in calls))
        with unittest.mock.patch.object(updater, "_get", fake("%s  LacunaAgent-9.9.9.zip\n" % ("0" * 64))):
            with self.assertRaises(updater.UpdateError) as c:
                updater.download_release("9.9.9", st)
            self.assertIn("Prüfsumme stimmt nicht", str(c.exception))
        with unittest.mock.patch.object(updater, "_get", fake("")):
            with self.assertRaises(updater.UpdateError):
                updater.download_release("9.9.9", st)
        with self.assertRaises(updater.UpdateError):
            updater.download_release("../../evil", st)                    # Versionsnummer wird geprüft, bevor eine Adresse entsteht

    def test_unpack_rejects_unsafe_archives(self):
        import zipfile, io
        for name in ("LacunaAgent/../evil.py", "/etc/passwd", "evil.py", "LacunaAgent/..\\evil.py", "LacunaAgent/C:/evil.py"):
            data = self.make_zip(tamper=lambda n, name=name: name if n == "README.md" else "LacunaAgent/" + n)
            with self.assertRaises(updater.UpdateError, msg=name):
                updater.unpack(data, tempfile.mkdtemp(prefix="la-x-"))
        buf = io.BytesIO()                                                  # Verweis (Symlink) im Archiv
        with zipfile.ZipFile(buf, "w") as z:
            zi = zipfile.ZipInfo("LacunaAgent/link")
            zi.external_attr = (0o120777) << 16
            z.writestr(zi, "/etc/passwd")
        with self.assertRaises(updater.UpdateError):
            updater.unpack(buf.getvalue(), tempfile.mkdtemp(prefix="la-x-"))
        with self.assertRaises(updater.UpdateError):
            updater.unpack(b"das ist kein zip", tempfile.mkdtemp(prefix="la-x-"))
        with unittest.mock.patch.object(updater, "MAX_FILES", 3):
            with self.assertRaises(updater.UpdateError):
                updater.unpack(self.make_zip(), tempfile.mkdtemp(prefix="la-x-"))

    def test_layout_must_match_version(self):
        d = tempfile.mkdtemp(prefix="la-x-")
        tree = updater.unpack(self.make_zip("9.9.9"), d)
        updater.check_layout(tree, "9.9.9")
        with self.assertRaises(updater.UpdateError):
            updater.check_layout(tree, "9.9.8")                              # Archiv enthält eine andere Version als angekündigt
        d2 = tempfile.mkdtemp(prefix="la-x-")
        tree2 = updater.unpack(self.make_zip("9.9.9", extra={"start.sh": "x"}), d2)
        os.remove(os.path.join(tree2, "start.sh"))
        with self.assertRaises(updater.UpdateError):
            updater.check_layout(tree2, "9.9.9")                             # Pflichtdatei fehlt

    def test_apply_replaces_backs_up_and_keeps_user_files(self):
        root = self.make_install()
        tree = updater.unpack(self.make_zip(), tempfile.mkdtemp(prefix="la-x-"))
        backup = os.path.join(tempfile.mkdtemp(prefix="la-b-"), "0.0.1")
        updater.apply(tree, root, backup)
        self.assertIn("9.9.9", self.read(root, "lacuna/__init__.py"))
        self.assertEqual(self.read(root, "lacuna/app.py"), "# neu\n")
        self.assertTrue(os.path.exists(os.path.join(root, "lacuna", "neu.py")))
        self.assertFalse(os.path.exists(os.path.join(root, "lacuna", "veraltet.py")))     # im Archiv nicht mehr enthalten
        self.assertEqual(self.read(root, "meine-notiz.txt"), "gehört dem Nutzer\n")          # eigene Datei bleibt
        self.assertEqual(self.read(backup, "lacuna/app.py"), "# alt\n")                  # alter Stand gesichert
        self.assertEqual(self.read(backup, "lacuna/veraltet.py"), "# fliegt raus\n")
        self.assertEqual(self.read(backup, "start.cmd"), "alt\n")

    def test_apply_rolls_back_on_error(self):
        root = self.make_install()
        tree = updater.unpack(self.make_zip(), tempfile.mkdtemp(prefix="la-x-"))
        backup = os.path.join(tempfile.mkdtemp(prefix="la-b-"), "0.0.1")
        real = updater._copy
        n = {"i": 0}

        def flaky(src, dst):
            if dst.startswith(root):                                           # nur beim Schreiben ins Programm, nicht beim Sichern
                n["i"] += 1
                if n["i"] == 3:
                    raise OSError(13, "Zugriff verweigert")
            return real(src, dst)
        with unittest.mock.patch.object(updater, "_copy", flaky):
            with self.assertRaises(OSError):
                updater.apply(tree, root, backup)
        self.assertEqual(self.read(root, "lacuna/app.py"), "# alt\n")
        self.assertIn("0.0.1", self.read(root, "lacuna/__init__.py"))
        self.assertEqual(self.read(root, "lacuna/veraltet.py"), "# fliegt raus\n")
        self.assertEqual(self.read(root, "start.cmd"), "alt\n")
        self.assertFalse(os.path.exists(os.path.join(root, "lacuna", "neu.py")))           # Neu Angelegtes ist wieder weg

    def run_flow(self, root, choice="1", yes=False, check_only=False, latest="9.9.9", zip_version="9.9.9", sums_ok=True):
        import hashlib
        data = self.make_zip(zip_version)
        digest = hashlib.sha256(data).hexdigest() if sums_ok else "0" * 64
        status = os.path.join(tempfile.mkdtemp(prefix="la-s-"), "status.json")
        info = {"tag_name": "v" + latest, "html_url": updates.PAGE_PREFIX + "releases/tag/v" + latest, "body": "Neu: alles"}
        backup_dir = tempfile.mkdtemp(prefix="la-bk-")
        with unittest.mock.patch.object(updates, "_fetch", lambda: info), \
             unittest.mock.patch.object(updater, "BACKUP_DIR", backup_dir), \
             unittest.mock.patch.object(updater, "_get", lambda url, limit: ("%s  LacunaAgent-%s.zip\n" % (digest, latest)).encode()
                                        if url.endswith("SHA256SUMS.txt") else data), \
             unittest.mock.patch.object(updater.store, "audit"), \
             unittest.mock.patch.object(updater, "_say"):
            code = updater.run(check_only=check_only, yes=yes, status_path=status, root=root, ask=lambda q: choice)
        return code, updater.read_status(status), backup_dir

    def test_flow_automatic_update(self):
        root = self.make_install()
        code, st, backup_dir = self.run_flow(root, choice="1")
        self.assertEqual((code, st["state"], st["changed"]), (0, "done", True))
        self.assertIn("9.9.9", self.read(root, "lacuna/__init__.py"))
        self.assertTrue(os.path.exists(os.path.join(backup_dir, __import__("lacuna").__version__, "lacuna", "app.py")))

    def test_flow_yes_skips_question(self):
        root = self.make_install()
        code, st, _ = self.run_flow(root, choice="3", yes=True)
        self.assertEqual((code, st["state"]), (0, "done"))
        self.assertIn("9.9.9", self.read(root, "lacuna/__init__.py"))

    def test_flow_user_declines_or_chooses_manual(self):
        root = self.make_install()
        for choice in ("3", "", "x"):
            code, st, _ = self.run_flow(root, choice=choice)
            self.assertEqual(code, 2, choice)
            self.assertFalse(st["changed"])
            self.assertIn("0.0.1", self.read(root, "lacuna/__init__.py"))               # nichts geändert
        code, st, _ = self.run_flow(root, choice="2")
        self.assertEqual(code, 0)
        self.assertIn("0.0.1", self.read(root, "lacuna/__init__.py"))                     # von Hand: nur Anleitung, keine Änderung
        self.assertIn("certutil", updater.manual_steps("9.9.9", "https://github.com/Odnar-Lab/lacuna-agent/releases"))

    def test_flow_check_only_and_no_newer_version(self):
        root = self.make_install()
        code, st, _ = self.run_flow(root, check_only=True)
        self.assertEqual((code, st["changed"], st["latest"]), (0, False, "9.9.9"))
        self.assertIn("0.0.1", self.read(root, "lacuna/__init__.py"))
        code, st, _ = self.run_flow(root, yes=True, latest="0.0.1")                          # nie ein Downgrade, nichts zu tun
        self.assertEqual((code, st["changed"]), (0, False))
        self.assertIn("0.0.1", self.read(root, "lacuna/__init__.py"))

    def test_flow_refuses_bad_hash_and_wrong_version_and_git(self):
        root = self.make_install()
        code, st, _ = self.run_flow(root, yes=True, sums_ok=False)
        self.assertEqual((code, st["state"]), (1, "error"))
        self.assertIn("Prüfsumme", st["message"])
        code, st, _ = self.run_flow(root, yes=True, zip_version="9.9.8")                     # Archiv enthält nicht die angekündigte Version
        self.assertEqual((code, st["state"]), (1, "error"))
        for r in (root,):
            self.assertIn("0.0.1", self.read(r, "lacuna/__init__.py"))
        os.makedirs(os.path.join(root, ".git"))
        code, st, _ = self.run_flow(root, yes=True)
        self.assertEqual((code, st["state"]), (1, "error"))
        self.assertIn("git pull", st["message"])
        self.assertIn("0.0.1", self.read(root, "lacuna/__init__.py"))

    def test_status_file_and_running_detection(self):
        path = os.path.join(tempfile.mkdtemp(prefix="la-s-"), "s.json")
        self.assertEqual(updater.read_status(path), {"state": "idle"})
        self.assertFalse(updater.is_running(path))
        with unittest.mock.patch.object(updater, "_say"):
            updater.Status(path).set("running", "läuft", step=2)
        self.assertEqual(updater.read_status(path)["step"], 2)
        self.assertTrue(updater.is_running(path))
        self.assertFalse(updater.is_running(path, now=time.time() + 700))                    # alter Stand gilt als abgebrochen
        with open(path, "w") as f:
            f.write("kaputt{")
        self.assertEqual(updater.read_status(path)["state"], "idle")

    def test_route_start_rules(self):
        class Local(app.Handler):
            loopback = property(lambda self: True)

        class Remote(app.Handler):
            loopback = property(lambda self: False)

        def post(handler, path="/api/update/run", body=None):
            srv = app.ThreadingHTTPServer(("127.0.0.1", 0), handler)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            port = srv.server_address[1]
            try:
                c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                c.request("POST", path, json.dumps(body or {}), {"Host": "127.0.0.1:%d" % port, "X-Lacuna": "1",
                                                                 "Content-Type": "application/json"})
                r = c.getresponse()
                raw = r.read()
                return r.status, (json.loads(raw) if raw[:1] == b"{" else {})
            finally:
                srv.shutdown(); srv.server_close()
        status = os.path.join(tempfile.mkdtemp(prefix="la-s-"), "s.json")
        avail = dict(updates.state(), available=True, latest="9.9.9")
        with unittest.mock.patch.object(api_system, "UPDATE_STATUS", status), unittest.mock.patch.object(api_system.subprocess, "Popen") as popen, \
             unittest.mock.patch.object(api_system.updater, "is_git_install", lambda: False), unittest.mock.patch.object(app.store, "audit"):
            self.assertIn(post(Remote)[0], (401, 403))                                       # aus der Ferne nie (ohne Anmeldung 401, sonst 403)
            self.assertFalse(popen.called)
            self.assertFalse(app._remote_allowed("POST", "/api/update/run"))               # auch angemeldet nicht aus der Ferne
            with unittest.mock.patch.object(api_system.updates, "state", lambda: dict(avail, available=False)):
                self.assertEqual(post(Local)[0], 400)                                        # nichts Neues da
            with unittest.mock.patch.object(api_system.updates, "state", lambda: avail), unittest.mock.patch.object(api_system, "_busy", lambda: ["Downloads"]):
                self.assertEqual(post(Local)[0], 409)                                        # Downloads laufen, kein „force“
                self.assertFalse(popen.called)
            with unittest.mock.patch.object(api_system.updates, "state", lambda: avail), unittest.mock.patch.object(api_system, "_busy", lambda: []):
                st, body = post(Local)
                self.assertEqual((st, body["state"]), (200, "starting"))
                self.assertEqual(popen.call_count, 1)
                cmd = popen.call_args[0][0]
                self.assertEqual(cmd[1:3], ["-m", "lacuna.updater"])
                self.assertIn("--yes", cmd)
                self.assertEqual(post(Local)[0], 409)                                        # läuft schon
                self.assertEqual(popen.call_count, 1)
            with unittest.mock.patch.object(api_system.updater, "is_git_install", lambda: True):
                self.assertEqual(post(Local)[0], 400)


class I18nTests(unittest.TestCase):
    def test_all_texts_translated_and_placeholders_match(self):
        import io, contextlib, importlib.util
        spec = importlib.util.spec_from_file_location("check_i18n", os.path.join(os.path.dirname(__file__), "check_i18n.py"))
        chk = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(chk)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = chk.main(["check_i18n.py"])
        self.assertEqual(rc, 0, "\n".join(l for l in buf.getvalue().splitlines() if l.startswith(("FEHLT", "PLATZHALTER"))))

    def test_english_mode_returns_english_and_german_mode_unchanged(self):
        from lacuna import i18n
        try:
            i18n.set_language("en")
            self.assertEqual(i18n.tr("Abbrechen"), "Cancel") if "Abbrechen" in i18n.table() else None
            self.assertEqual(i18n.tr("Unbekannte Sprache"), "Unknown language")
            self.assertEqual(i18n.tr("Port {0} auf {1} nicht verfügbar: {2}", 1, "a", "b"), "Port 1 on a is not available: b")
            i18n.set_language("de")
            self.assertEqual(i18n.tr("Unbekannte Sprache"), "Unbekannte Sprache")
            self.assertEqual(i18n.dec(4.75, 1), "4,8")
            i18n.set_language("en")
            self.assertEqual(i18n.dec(4.75, 1), "4.8")
        finally:
            i18n.set_language("de")

    def test_system_prompt_language(self):
        from lacuna import i18n
        ag = dict(store.agent_defaults(), name="X", system_prompt="", workspace=tempfile.mkdtemp())
        ctx = tools.Ctx(ag, 2)
        try:
            i18n.set_language("en")
            en = agent.system_prompt(ag, ctx, ["read_file", "web_search"])
            self.assertIn("Answer in English", en)
            self.assertNotIn("Antworte", en)
            self.assertNotIn("Rechteklasse", en)
            i18n.set_language("de")
            de = agent.system_prompt(ag, ctx, ["read_file", "web_search"])
            self.assertIn("Antworte auf Deutsch", de)
        finally:
            i18n.set_language("de")


# ---------------------------------------------------------------- Programmfenster und Verknüpfungen

class ProgramTests(unittest.TestCase):
    def test_window_command(self):
        from lacuna import window
        cmd = window.command("http://127.0.0.1:8765/", "msedge.exe")
        self.assertIn("--app=http://127.0.0.1:8765/", cmd)
        self.assertTrue(any(c.startswith("--user-data-dir=") and c.endswith("window") for c in cmd))
        exe = window.find_browser()
        self.assertTrue(exe is None or os.path.isfile(exe))

    def test_window_for_flatpak_default_browser(self):
        from lacuna import window
        url = "http://127.0.0.1:8765/"
        cmd = window.command(url, "org.chromium.Chromium.desktop")
        self.assertEqual(cmd, ["flatpak", "run", "org.chromium.Chromium", "--app=" + url])
        with mock.patch.object(window, "_prepare_firefox_profile"):
            cmd = window.command(url, "org.mozilla.firefox.desktop")
        self.assertEqual(cmd[:4], ["flatpak", "run", "org.mozilla.firefox", "-profile"])
        self.assertIn("org.mozilla.firefox", cmd[4])
        self.assertEqual(window.flatpak_id("org.gnome.Epiphany.desktop"), "")
        self.assertEqual(window.flatpak_id("msedge.exe"), "")

    def test_shortcut_roundtrip_in_temp_dir(self):
        from lacuna import shortcuts
        d = tempfile.mkdtemp(prefix="la-lnk-")
        os.environ["LACUNA_SHORTCUT_DIR"] = d
        try:
            self.assertEqual(shortcuts.status(), {"start_menu": False, "desktop": False})
            made = shortcuts.create(["start_menu"])
            self.assertTrue(os.path.isfile(made[0]))
            self.assertTrue(shortcuts.status()["start_menu"])
            shortcuts.remove(["start_menu"])
            self.assertFalse(shortcuts.status()["start_menu"])
        finally:
            del os.environ["LACUNA_SHORTCUT_DIR"]
        self.assertTrue(os.path.isfile(shortcuts.ICON))

    def test_icon_is_valid_png_and_ico(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        png = open(os.path.join(root, "lacuna", "web", "icon.png"), "rb").read()
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
        ico = open(os.path.join(root, "assets", "lacuna.ico"), "rb").read()
        self.assertEqual(ico[:4], b"\x00\x00\x01\x00")


class TestVersion0312(unittest.TestCase):
    """Reparatur abgebrochener Aufrufe, Firefox-Fenster, Chat-Liste mit Zwischenspeicher, Token-Schätzung, Browser-Skill."""

    def test_repair_truncated_and_unanswered_tool_calls(self):
        chat = {"messages": [
            {"role": "user", "content": "a"},
            {"role": "assistant", "content": "", "tool_calls": [
                {"id": "x", "type": "function", "function": {"name": "write_file", "arguments": '{"path":"a","purpose":"ab'}}]},
            {"role": "error", "content": "irgendein Fehler"},
            {"role": "user", "content": "b"}]}
        out = agent.llm_messages(chat, "sys")
        self.assertEqual([m["role"] for m in out], ["system", "user", "assistant", "tool", "user"])
        self.assertEqual(json.loads(out[2]["tool_calls"][0]["function"]["arguments"]), {})
        self.assertEqual(out[3]["tool_call_id"], "x")

    def test_repair_keeps_valid_calls_and_results(self):
        call = {"id": "y", "type": "function", "function": {"name": "read_file", "arguments": '{"path":"a"}'}}
        chat = {"messages": [{"role": "user", "content": "a"}, {"role": "assistant", "content": "", "tool_calls": [call]},
                             {"role": "tool", "tool_call_id": "y", "content": "ok"}, {"role": "assistant", "content": "fertig"}]}
        out = agent.llm_messages(chat, "sys")
        self.assertEqual(out[2]["tool_calls"][0]["function"]["arguments"], '{"path":"a"}')
        self.assertEqual([m["role"] for m in out], ["system", "user", "assistant", "tool", "assistant"])
        self.assertEqual(out[3]["content"], "ok")

    def test_stop_during_tool_call_answers_calls(self):
        run = agent.Run("c1", False)
        run.stop.set()
        chat = {"id": "0" * 12, "agent_id": "a", "title": "t", "messages": [{"role": "user", "content": "hi"}]}
        ag = {"permission": 2, "tools": None, "provider": "x", "model": "m", "name": "A", "context": 8000}
        res = {"content": "", "reasoning": "", "tool_calls": [
            {"id": "q", "type": "function", "function": {"name": "write_file", "arguments": '{"path":'}}]}
        with unittest.mock.patch.object(agent, "provider_for", return_value=({"type": "x"}, "http://127.0.0.1:1", {})), \
                unittest.mock.patch.object(agent, "stream_completion", return_value=res), \
                unittest.mock.patch.object(agent, "prepare_messages", return_value=[]), \
                unittest.mock.patch.object(agent.store, "chat_save"):
            agent._loop(run, chat, ag)
        self.assertEqual(chat["messages"][-1]["role"], "tool")
        self.assertFalse(chat["messages"][-1]["ok"])

    def test_empty_answer_is_retried_then_reported(self):
        ag = {"permission": 2, "tools": None, "provider": "x", "model": "m", "name": "A", "context": 8000}
        leer, gut = {"content": " ", "reasoning": "", "tool_calls": []}, {"content": "da", "reasoning": "", "tool_calls": []}
        for answers, role, text in (([leer, gut], "assistant", "da"), ([leer, leer], "error", None)):
            chat = {"id": "0" * 12, "agent_id": "a", "title": "t", "messages": [{"role": "user", "content": "hi"}]}
            with unittest.mock.patch.object(agent, "provider_for", return_value=({"type": "x"}, "http://127.0.0.1:1", {})), \
                    unittest.mock.patch.object(agent, "stream_completion", side_effect=answers) as llm, \
                    unittest.mock.patch.object(agent, "prepare_messages", return_value=[]), \
                    unittest.mock.patch.object(agent.store, "chat_save"):
                agent._loop(agent.Run("c1", False), chat, ag)
            self.assertEqual((llm.call_count, len(chat["messages"]), chat["messages"][-1]["role"]), (2, 2, role))
            if text:
                self.assertEqual(chat["messages"][-1]["content"], text)

    def test_firefox_window(self):
        self.assertTrue(window.is_firefox("C:\\Program Files\\Mozilla Firefox\\firefox.exe"))
        self.assertTrue(window.is_firefox("/usr/bin/firefox-esr"))
        self.assertFalse(window.is_firefox("msedge.exe"))
        cmd = window.command("http://127.0.0.1:8765/", "firefox.exe")
        self.assertIn("-no-remote", cmd)
        self.assertEqual(cmd[-1], "http://127.0.0.1:8765/")
        profile = cmd[cmd.index("-profile") + 1]
        self.assertTrue(os.path.isfile(os.path.join(profile, "chrome", "userChrome.css")))
        with open(os.path.join(profile, "user.js"), encoding="utf-8") as f:
            self.assertIn("legacyUserProfileCustomizations", f.read())

    def test_chat_list_cache_follows_changes(self):
        c = store.chat_new("agent", "Erster")
        self.assertIn(c["id"], [x["id"] for x in store.chat_list()])
        c["title"] = "Geändert"
        c["messages"].append({"role": "user", "content": "x"})
        store.chat_save(c)
        entry = next(x for x in store.chat_list() if x["id"] == c["id"])
        self.assertEqual((entry["title"], entry["count"]), ("Geändert", 1))
        store.chat_delete(c["id"])
        self.assertNotIn(c["id"], [x["id"] for x in store.chat_list()])

    def test_token_estimate_counts_images_and_text(self):
        plain = agent.est_tokens([{"role": "user", "content": "x" * 3000}])
        self.assertTrue(1000 <= plain <= 1150, plain)
        img = [{"role": "user", "content": [{"type": "text", "text": "hi"},
                                            {"type": "image_url", "image_url": {"url": "data:image/png;base64," + "A" * 500000}}]}]
        self.assertTrue(agent.IMAGE_TOKENS <= agent.est_tokens(img) < agent.IMAGE_TOKENS + 100)

    def test_error_is_saved_in_chat_but_not_sent_to_model(self):
        chat = {"id": "1" * 12, "agent_id": "a", "title": "t", "messages": [{"role": "user", "content": "hi"}]}
        run = agent.Run(chat["id"], False)
        with unittest.mock.patch.object(agent, "_loop", side_effect=RuntimeError("Anbieter nicht erreichbar")), \
                unittest.mock.patch.object(agent.store, "chat_save"):
            agent._worker(run, chat, {"name": "A"})
        self.assertEqual(chat["messages"][-1]["role"], "error")
        self.assertNotIn("error", [m["role"] for m in agent.llm_messages(chat, "s")])

    def test_builtin_browser_skill_is_seeded_once(self):
        slugs = [s["slug"] for s in skills.list_skills()]
        self.assertIn("browser-verlauf", slugs)
        self.assertIn("places.sqlite", skills.get("browser-verlauf")["body"])
        skills.delete("browser-verlauf")
        skills._SEEDED[0] = False
        self.assertNotIn("browser-verlauf", [s["slug"] for s in skills.list_skills()])      # gelöscht bleibt gelöscht

    def test_cache_reuse_flag(self):
        model = {"path": "m.gguf", "size": 1}
        p = dict(llama.default_profile({"size": 1, "path": "m.gguf"}))
        self.assertIn("--cache-reuse", llama.build_cmd("llama-server", model, p, 8080, 0))
        p["extra"] = "--cache-reuse 64"
        cmd = llama.build_cmd("llama-server", model, p, 8080, 0)
        self.assertEqual(cmd.count("--cache-reuse"), 1)


class RenameTests(unittest.TestCase):
    def test_existing_data_folder_from_before_the_rename_is_kept(self):
        from lacuna import plat
        with tempfile.TemporaryDirectory() as base:
            new, old = os.path.join(base, "LacunaAgent"), os.path.join(base, plat.OLD_NAME)
            self.assertEqual(plat._folder(base), new)        # frische Installation
            os.mkdir(old)
            self.assertEqual(plat._folder(base), old)        # Umstieg: Daten bleiben sichtbar
            os.mkdir(new)
            self.assertEqual(plat._folder(base), new)


class Fixes0328(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = tempfile.mkdtemp()

    def test_corrupt_config_is_kept_as_backup(self):
        from lacuna import store
        old = store.CONFIG_PATH, store._cfg
        try:
            store.CONFIG_PATH = os.path.join(self.tmp, "config.json")
            with open(store.CONFIG_PATH, "w", encoding="utf-8") as f:
                f.write('{"agents": [kaputt')
            store.load()
            backups = [n for n in os.listdir(self.tmp) if n.startswith("config.json.defekt-")]
            self.assertEqual(len(backups), 1)
            with open(os.path.join(self.tmp, backups[0]), encoding="utf-8") as f:
                self.assertIn("kaputt", f.read())
        finally:
            store.CONFIG_PATH, store._cfg = old

    def test_truncated_download_is_not_reported_as_done_and_resumes(self):
        import http.server, threading
        from lacuna import download
        data = bytes(range(256)) * 4000            # rund 1 MB
        calls = []

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self):
                rng = self.headers.get("Range")
                start = int(rng.split("=")[1].rstrip("-")) if rng else 0
                body = data[start:]
                calls.append(start)
                self.send_response(206 if rng else 200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                cut = len(body) // 2 if len(calls) == 1 else len(body)      # erster Versuch bricht in der Mitte ab
                self.wfile.write(body[:cut])
                self.wfile.flush()
                self.close_connection = True
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            job = {"done": 0, "total": 0, "cancel": threading.Event()}
            dest = os.path.join(self.tmp, "m.gguf")
            with self.assertRaises(download._Incomplete):
                download._download(job, "http://127.0.0.1:%d/m" % srv.server_port, dest)
            self.assertFalse(os.path.exists(dest))
            self.assertTrue(os.path.exists(dest + ".part"))
            download._download(job, "http://127.0.0.1:%d/m" % srv.server_port, dest)      # setzt mit Range fort
            with open(dest, "rb") as f:
                self.assertEqual(f.read(), data)
            self.assertEqual(len(calls), 2)
            self.assertGreater(calls[1], 0)
        finally:
            srv.shutdown()

    def test_search_files_skips_directory_links_outside_workspace(self):
        if os.name != "nt":
            self.skipTest("Junction nur unter Windows")
        import subprocess
        from lacuna import tools
        ws, out = os.path.join(self.tmp, "ws"), os.path.join(self.tmp, "aussen")
        os.makedirs(ws); os.makedirs(out)
        with open(os.path.join(out, "geheim.txt"), "w") as f:
            f.write("GEHEIMWORT")
        r = subprocess.run(["cmd", "/c", "mklink", "/J", os.path.join(ws, "link"), out], capture_output=True)
        if r.returncode:
            self.skipTest("Junction nicht anlegbar")
        ctx = tools.Ctx({"workspace": ws, "extra_dirs": []}, 2)
        self.assertIn("Keine Treffer", tools.t_search_files({"pattern": "GEHEIMWORT"}, ctx))

    def test_run_command_output_is_capped_and_pattern_limited(self):
        from lacuna import tools
        ctx = tools.Ctx({"workspace": self.tmp, "extra_dirs": []}, 3)
        import sys
        cmd = '& "%s" -c "import sys\nfor i in range(10**7): sys.stdout.write(\'x\'*100+\'\\n\')"' % sys.executable if os.name == "nt" \
            else '"%s" -c "import sys\nfor i in range(10**7): sys.stdout.write(\'x\'*100+\'\\n\')"' % sys.executable
        t0 = time.time()
        res = tools.t_run_command({"command": cmd, "timeout": 60}, ctx)
        self.assertLess(time.time() - t0, 40)
        self.assertIn("4 MB", res)
        with self.assertRaises(ValueError):
            tools.t_search_files({"pattern": "a" * 400}, ctx)

    def test_startup_and_profile_writes_ask(self):
        if os.name != "nt":
            self.skipTest("Windows")
        from lacuna import tools
        ctx = tools.Ctx({"workspace": self.tmp, "extra_dirs": []}, 3)
        self.assertEqual(tools.classify("write_file", {"path": os.path.join(os.path.expanduser("~"), "Documents", "WindowsPowerShell", "profile.ps1"), "content": "x"}, ctx)[0], "ask")
        self.assertEqual(tools.classify("run_command", {"command": "Copy-Item a.exe \"$env:APPDATA\\Microsoft\\Windows\\Start Menu\\Programs\\Startup\""}, ctx)[0], "ask")

    def test_ipv4_mapped_loopback_blocked(self):
        from lacuna import websearch
        with self.assertRaises(ValueError):
            websearch._check_ip("::ffff:127.0.0.1", "x")


class Update0330(unittest.TestCase):
    """Update-Anzeige: standardmäßig aus, nur höhere Versionen, Fehler bleiben still."""

    def setUp(self):
        store.update(lambda c: c.__setitem__("updates", updates.defaults()))
        self._v = unittest.mock.patch.object(updates, "__version__", "0.4.0")
        self._v.start()

    def tearDown(self):
        self._v.stop()

    def _release(self, tag="v0.4.1", **kw):
        d = {"tag_name": tag, "draft": False, "prerelease": False, "body": "Neu: Dinge",
             "html_url": "https://github.com/Odnar-Lab/lacuna-agent/releases/tag/" + tag}
        d.update(kw)
        return d

    def test_default_is_off_and_empty(self):
        self.assertFalse(store._new_config()["updates"]["check"])
        st = updates.state()
        self.assertFalse(st["enabled"])
        self.assertFalse(st["available"])

    def test_prerelease_of_my_own_gets_the_final_version(self):
        self.assertTrue(updates.newer("0.4.0", "0.4.0-rc1"))
        self.assertTrue(updates.newer("0.4.1", "0.4.0-rc2"))
        self.assertFalse(updates.newer("0.4.0-rc1", "0.4.0-rc1"))          # Vorabversionen werden nie gemeldet
        self.assertFalse(updates.newer("0.3.9", "0.4.0-rc1"))
        self.assertFalse(updates.newer("0.4.0", "0.4.0"))

    def test_version_compare(self):
        self.assertTrue(updates.newer("0.4.10", "0.4.9"))
        self.assertTrue(updates.newer("v1.0.0", "0.9.9"))
        self.assertFalse(updates.newer("0.4.0", "0.4.0"))
        self.assertFalse(updates.newer("0.3.9", "0.4.0"))                 # nie ein Downgrade
        for bad in ("", None, "abc", "0.5", "0.5.0-rc1", "1.2.3.4", "0.5.0+x"):
            self.assertFalse(updates.newer(bad, "0.4.0"), bad)

    def test_off_means_no_request(self):
        with unittest.mock.patch.object(updates, "_fetch", side_effect=AssertionError("Anfrage trotz Ausschalter")):
            self.assertFalse(updates.due())
            updates.background()
        self.assertEqual(updates.state()["last_check"], 0)

    def test_due_only_when_on_and_a_day_old(self):
        updates.set_options(check_enabled=True)
        self.assertTrue(updates.due())
        store.update(lambda c: c["updates"].__setitem__("last_check", int(time.time())))
        self.assertFalse(updates.due())
        self.assertTrue(updates.due(time.time() + 25 * 3600))

    def test_newer_release_is_shown(self):
        with unittest.mock.patch.object(updates, "_fetch", return_value=self._release()):
            st = updates.check()
        self.assertTrue(st["available"])
        self.assertEqual(st["latest"], "0.4.1")
        self.assertEqual(st["notes"], "Neu: Dinge")
        self.assertTrue(st["url"].startswith("https://github.com/Odnar-Lab/lacuna-agent/"))
        self.assertEqual(st["error"], "")
        self.assertGreater(st["last_check"], 0)

    def test_same_or_older_is_not_shown(self):
        for tag in ("v0.4.0", "v0.3.5"):
            with unittest.mock.patch.object(updates, "_fetch", return_value=self._release(tag)):
                self.assertFalse(updates.check()["available"], tag)

    def test_prerelease_draft_and_odd_tags_are_ignored(self):
        for extra in ({"prerelease": True}, {"draft": True}, {"tag_name": "v0.5.0-rc1"}, {"tag_name": "nightly"}):
            with unittest.mock.patch.object(updates, "_fetch", return_value=self._release(**extra)):
                st = updates.check()
            self.assertFalse(st["available"], extra)
            self.assertEqual(st["error"], "")

    def test_errors_are_silent_and_keep_the_old_result(self):
        with unittest.mock.patch.object(updates, "_fetch", return_value=self._release()):
            updates.check()
        for exc in (OSError("kein Netz"), TimeoutError(), ValueError("kaputt"), json.JSONDecodeError("x", "y", 0)):
            with unittest.mock.patch.object(updates, "_fetch", side_effect=exc):
                st = updates.check()                                       # darf nicht werfen
            self.assertTrue(st["error"])
            self.assertEqual(st["latest"], "0.4.1")                        # alter Stand bleibt
        with unittest.mock.patch.object(updates, "_fetch", return_value=["keine", "Liste"]):
            self.assertTrue(updates.check()["error"])                      # kaputte Form wirft nicht, wird als Fehler gemerkt

    def test_no_release_yet_is_not_an_error(self):
        import urllib.error
        with unittest.mock.patch.object(updates, "_fetch", return_value=self._release()):
            updates.check()
        err = urllib.error.HTTPError(updates.API_URL, 404, "Not Found", {}, None)
        with unittest.mock.patch.object(updates, "_fetch", side_effect=err):
            st = updates.check()
        self.assertEqual(st["error"], "")
        self.assertFalse(st["available"])                                  # ein früher gemerkter Stand wird zurückgesetzt
        for code in (403, 429, 500):
            e2 = urllib.error.HTTPError(updates.API_URL, code, "x", {}, None)
            with unittest.mock.patch.object(updates, "_fetch", side_effect=e2):
                self.assertEqual(updates.check()["error"], "HTTP %d" % code)

    def test_foreign_links_are_replaced(self):
        for url in ("https://evil.example/x", "http://github.com/Odnar-Lab/lacuna-agent/releases", "javascript:alert(1)",
                    "https://github.com/Odnar-Lab/lacuna-agent/x y", "https://github.com/andere/repo/releases"):
            self.assertEqual(updates.safe_url(url), "https://github.com/Odnar-Lab/lacuna-agent/releases", url)
        ok = "https://github.com/Odnar-Lab/lacuna-agent/releases/tag/v1.0.0"
        self.assertEqual(updates.safe_url(ok), ok)

    def test_redirects_only_to_github(self):
        h = updates._SameHostRedirect()
        req = unittest.mock.Mock()
        import urllib.error
        for url in ("https://evil.example/", "http://api.github.com/x", "https://github.com.evil.example/"):
            with self.assertRaises(urllib.error.URLError):
                h.redirect_request(req, None, 302, "Found", {}, url)

    def test_ignore_and_show_again(self):
        with unittest.mock.patch.object(updates, "_fetch", return_value=self._release()):
            updates.check()
        self.assertTrue(updates.set_options(ignore="0.4.1")["ignored"])
        self.assertFalse(updates.set_options(ignore="")["ignored"])
        with unittest.mock.patch.object(updates, "_fetch", return_value=self._release("v0.4.2")):
            updates.set_options(ignore="0.4.1")
            self.assertFalse(updates.check()["ignored"])                   # eine noch neuere Version wird wieder gemeldet

    def test_old_config_without_the_key_gets_defaults(self):
        store.update(lambda c: c.pop("updates", None))
        self.assertFalse(updates.state()["enabled"])                       # fehlt der Schlüssel, ist es aus
        self.assertEqual(updates.set_options(check_enabled=True)["enabled"], True)

    def test_fixed_target(self):
        self.assertEqual(updates.API_URL, "https://api.github.com/repos/Odnar-Lab/lacuna-agent/releases/latest")


class Handbooks(unittest.TestCase):
    """Beide Handbücher müssen vollständig sein: gleiche Kapitel, alle Bilder da, keine Verweise ins Leere."""
    DOCS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs")

    def _read(self, name):
        with open(os.path.join(self.DOCS, name), encoding="utf-8") as f:
            return f.read()

    def test_manuals_match(self):
        import re
        de, en = self._read("LacunaAgent-Handbuch.html"), self._read("LacunaAgent-Manual.html")
        self.assertEqual(re.findall(r'id="(k\d+)"', de), re.findall(r'id="(k\d+)"', en))
        self.assertEqual(len(re.findall("<figure", de)), len(re.findall("<figure", en)))
        for name, txt in (("de", de), ("en", en)):
            ids = set(re.findall(r'id="([^"]+)"', txt))
            for ref in re.findall(r'href="#([^"]+)"', txt):
                self.assertIn(ref, ids, name + ": Verweis ins Leere #" + ref)
            for src in re.findall(r'src="([^"]+)"', txt):
                self.assertTrue(os.path.isfile(os.path.join(self.DOCS, src)), name + ": Bild fehlt " + src)
        self.assertNotRegex(re.sub(r"(?s)<style>.*?</style>", "", en), "[äöüßÄÖÜ]")   # keine deutschen Reste im englischen Handbuch


if __name__ == "__main__":
    unittest.main()
