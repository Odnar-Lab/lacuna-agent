"""Sandbox für Befehle: Rückfragen, Ordnerprüfung, Aufruf unter Linux und (unter Windows) ein echter Lauf."""

import support      # noqa: F401  (eigener Datenordner, vor lacuna)
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lacuna import plat, sandbox, store, tools      # noqa: E402


class SandboxRulesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.agent = {"id": "sbtest", "workspace": self.tmp, "sandbox": True}

    def test_outside_always_asks(self):
        ctx = tools.Ctx(self.agent, 3)
        self.assertEqual(tools.classify("run_command", {"command": "echo 1"}, ctx)[0], "auto")
        verdict, why = tools.classify("run_command", {"command": "echo 1", "outside": True}, ctx)
        self.assertEqual(verdict, "ask")
        self.assertTrue(why)      # mit Grund: „Immer erlauben“ greift dann nicht
        self.assertEqual(tools.classify("run_command", {"command": "echo 1", "outside": "false"}, ctx)[0], "auto")

    def test_outside_only_offered_to_sandboxed_agents(self):
        props = lambda on: tools.schemas(["run_command"], 3, on)[0]["function"]["parameters"]["properties"]
        self.assertIn("outside", props(True))
        self.assertNotIn("outside", props(False))

    def test_file_tools_stay_inside_and_ask_to_leave(self):
        outside = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, outside, True)
        target = os.path.join(outside, "x.txt")
        with open(target, "w", encoding="utf-8") as f:
            f.write("draussen")
        ctx = tools.Ctx(self.agent, 3)
        self.assertEqual(tools.classify("read_file", {"path": target}, ctx)[0], "auto")
        self.assertFalse(tools.execute("read_file", {"path": target}, ctx)[0])      # ohne outside: gesperrt
        verdict, why = tools.classify("read_file", {"path": target, "outside": True}, ctx)
        self.assertEqual(verdict, "ask")
        self.assertTrue(why)
        self.assertIn("draussen", tools.execute("read_file", {"path": target, "outside": True}, ctx)[1])
        self.assertFalse(tools.execute("read_file", {"path": target}, ctx)[0])      # die Freigabe galt nur einmal
        low = tools.Ctx(self.agent, 2)      # Klasse 2 bleibt, wie sie war: nie außerhalb, auch nicht mit outside
        self.assertFalse(tools.execute("read_file", {"path": target, "outside": True}, low)[0])
        free = tools.Ctx(dict(self.agent, sandbox=False), 3)
        self.assertTrue(tools.execute("read_file", {"path": target}, free)[0])

    def test_too_wide_folders_are_refused(self):
        for bad in (os.path.expanduser("~"), os.path.abspath(os.sep), store.APPDIR, os.path.join(os.path.expanduser("~"), ".ssh")):
            with self.assertRaises(sandbox.SandboxError, msg=bad):
                sandbox.check_roots([bad])
        sandbox.check_roots([self.tmp])

    def test_unavailable_sandbox_never_runs_unprotected(self):
        with mock.patch.object(sandbox, "status", return_value=(False, "nein")), \
                mock.patch.object(subprocess, "Popen") as popen:
            with self.assertRaises(sandbox.SandboxError):
                tools.t_run_command({"command": "echo 1"}, tools.Ctx(self.agent, 3))
        popen.assert_not_called()

    def test_linux_call_binds_only_agent_folders_and_never_the_host_network(self):
        argv = sandbox.linux_argv(["sh", "-c", "x"], ["/w", "/e"])
        self.assertNotIn("--share-net", argv)
        self.assertIn("--unshare-all", argv)
        self.assertEqual([argv[i + 1] for i, x in enumerate(argv) if x == "--bind"], ["/w", "/e"])
        self.assertEqual(argv[-4:], ["--", "sh", "-c", "x"])
        with mock.patch.object(sandbox, "_resolv_conf", return_value="/r"):
            net = sandbox.linux_argv(["sh"], ["/w"], True)
        self.assertTrue(net[0].endswith("pasta"))      # geteilt wird nur das Netz von pasta, nie das des Rechners
        self.assertIn("--share-net", net[net.index("--") + 1:])
        for flag in ("--no-map-gw",):
            self.assertIn(flag, net)
        for opt in ("-t", "-u", "-T", "-U"):
            self.assertEqual(net[net.index(opt) + 1], "none")

    def test_every_folder_selection_has_its_own_container(self):
        a = sandbox.container_name("a", ["/w"])
        self.assertNotEqual(a, sandbox.container_name("b", ["/w"]))
        self.assertNotEqual(a, sandbox.container_name("a", ["/w", "/e"]))
        self.assertLessEqual(len(a), 64)


@unittest.skipUnless(plat.IS_WIN, "AppContainer gibt es nur unter Windows")
class SandboxWindowsTest(unittest.TestCase):
    """Echter Lauf im AppContainer. Das Zugriffsrecht für Python bleibt dabei unangetastet."""

    def setUp(self):
        base = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, base, True)
        self.work, outside = os.path.join(base, "Arbeit ö"), os.path.join(base, "aussen")
        os.makedirs(self.work)
        os.makedirs(outside)
        self.secret = os.path.join(outside, "geheim.txt")
        with open(self.secret, "w", encoding="utf-8") as f:
            f.write("GEHEIM")
        self.ctx = tools.Ctx({"id": "sbtest", "workspace": self.work, "sandbox": True}, 3)
        patch = mock.patch.object(sys, "base_prefix", os.environ["SystemRoot"])
        patch.start()
        self.addCleanup(patch.stop)
        from lacuna import appcontainer
        self.addCleanup(appcontainer.delete_profile, sandbox.container_name("sbtest", self.ctx.roots))

    def run_cmd(self, command, **kw):
        return tools.t_run_command(dict(command=command, **kw), self.ctx)

    def test_workspace_yes_outside_no(self):
        self.assertIn("Grüße", self.run_cmd("Set-Content a.txt 'Grüße'; Get-Content a.txt"))
        self.assertTrue(os.path.isfile(os.path.join(self.work, "a.txt")))
        self.assertNotIn("GEHEIM", self.run_cmd("Get-Content '%s'" % self.secret))
        self.assertIn("GEHEIM", self.run_cmd("Get-Content '%s'" % self.secret, outside=True))

    def test_attached_file_is_readable_and_a_deleted_one_is_ignored(self):
        attached = os.path.join(os.path.dirname(self.secret), "anhang.txt")
        with open(attached, "w", encoding="utf-8") as f:
            f.write("ANHANG")
        self.ctx.roots += [os.path.realpath(attached), os.path.join(self.work, "gibt-es-nicht.txt")]
        from lacuna import appcontainer
        self.addCleanup(appcontainer.delete_profile, sandbox.container_name("sbtest", self.ctx.roots[:2]))
        self.assertIn("ANHANG", self.run_cmd("Get-Content '%s'" % self.ctx.roots[1]))

    def test_secrets_stay_out_of_the_environment(self):
        with mock.patch.dict(os.environ, {"PROBE_API_KEY": "GEHEIM-1", "PROBE_NORMAL": "sichtbar"}):
            out = self.run_cmd("Write-Output \"$env:PROBE_API_KEY|$env:PROBE_NORMAL\"")
        self.assertIn("|sichtbar", out)
        self.assertNotIn("GEHEIM-1", out)

    def test_background_processes_end_with_the_command(self):
        """Wie unter Linux: Was ein Befehl im Hintergrund startet, lebt nicht weiter."""
        out = self.run_cmd("Start-Process cmd.exe -WindowStyle Hidden -WorkingDirectory '%s' -ArgumentList '/c for /l %%i in (1,0,2) do echo x>>takt.txt'; "
                           "for ($i = 0; $i -lt 50 -and -not (Test-Path takt.txt); $i++) { Start-Sleep -Milliseconds 100 }; Write-Output los" % self.work)
        self.assertIn("los", out)
        path = os.path.join(self.work, "takt.txt")
        size = lambda: os.path.getsize(path) if os.path.exists(path) else 0      # noqa: E731
        time.sleep(0.3)
        before = size()
        self.assertGreater(before, 0, "Der Hintergrundprozess ist gar nicht gestartet: " + out)
        time.sleep(0.7)
        self.assertEqual(size(), before)

    def test_deleted_agent_leaves_no_rights_behind(self):
        self.run_cmd("Write-Output x")
        from lacuna import appcontainer
        sid = appcontainer.sid_text(sandbox.container_name("sbtest", self.ctx.roots))
        acl = lambda: subprocess.run(["icacls", self.work], capture_output=True).stdout.decode("oem", "replace")      # noqa: E731
        self.assertIn(sid, acl())
        sandbox.cleanup("anderer")
        self.assertIn(sid, acl())
        sandbox.cleanup("sbtest")
        self.assertNotIn(sid, acl())
        self.assertEqual([e for e in sandbox._file.read().values() if e["agent"] == "sbtest"], [])
        self.assertIn("y", self.run_cmd("Write-Output y"))      # lässt sich danach neu anlegen

    def test_timeout_and_stop_end_the_process(self):
        self.assertIn("3 s", self.run_cmd("Start-Sleep 60", timeout=3))
        self.ctx.stop = threading.Event()
        threading.Timer(2, self.ctx.stop.set).start()
        self.assertTrue(self.run_cmd("Start-Sleep 60"))


@unittest.skipUnless(plat.IS_LINUX, "bubblewrap gibt es nur unter Linux")
class SandboxLinuxTest(unittest.TestCase):
    """Echter Lauf mit bubblewrap und pasta. In der CI Pflicht (LACUNA_SANDBOX_TEST=1), sonst übersprungen, wenn sie fehlen."""

    def setUp(self):
        sandbox.forget()
        ok, why = sandbox.net_status()
        if not ok:
            if os.environ.get("LACUNA_SANDBOX_TEST"):
                self.fail(why)
            self.skipTest(why)
        base = tempfile.mkdtemp(dir=os.path.expanduser("~"))
        self.addCleanup(shutil.rmtree, base, True)
        work, outside = os.path.join(base, "arbeit"), os.path.join(base, "aussen")
        os.makedirs(work)
        os.makedirs(outside)
        self.secret = os.path.join(outside, "geheim.txt")
        with open(self.secret, "w", encoding="utf-8") as f:
            f.write("GEHEIM")
        self.agent = {"id": "sbtest", "workspace": work, "sandbox": True}
        self.server = socket.socket()      # steht für die Steuerung von Lacuna Agent auf dem eigenen Rechner
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(5)
        self.addCleanup(self.server.close)

    def run_cmd(self, command, **agent):
        return tools.t_run_command({"command": command}, tools.Ctx(dict(self.agent, **agent), 3))

    def test_workspace_yes_outside_no(self):
        self.assertIn("ok", self.run_cmd("echo ok > a.txt; cat a.txt"))
        self.assertNotIn("GEHEIM", self.run_cmd("cat '%s'" % self.secret))

    def test_own_computer_stays_closed_with_and_without_internet(self):
        probe = "python3 -c \"import socket; socket.create_connection(('127.0.0.1', %d), 3); print('ERREICHBAR')\"" \
            % self.server.getsockname()[1]
        self.assertNotIn("\nERREICHBAR", "\n" + self.run_cmd(probe))
        self.assertNotIn("\nERREICHBAR", "\n" + self.run_cmd(probe, sandbox_net=True))

    def test_internet_only_when_allowed(self):
        probe = "python3 -c \"import urllib.request as u; print(u.urlopen('https://github.com', timeout=15).status)\""
        self.assertNotIn("Exit", self.run_cmd(probe, sandbox_net=True))
        self.assertIn("Exit", self.run_cmd(probe))


if __name__ == "__main__":
    unittest.main()
