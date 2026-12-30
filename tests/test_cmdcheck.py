"""Löschen außerhalb der Ordner, Systempfade in Befehlen und die Reichweite von „Immer erlauben“."""

import os
import shutil
import tempfile
import unittest
from unittest import mock

import support      # noqa: F401  (muss vor lacuna stehen)
from lacuna import agent, cmdcheck, store, tools      # noqa: E402

POSIX = unittest.skipIf(os.name == "nt", "Befehle für bash und zsh")
WINDOWS = unittest.skipUnless(os.name == "nt", "Befehle für PowerShell")


class CommandCheckTests(unittest.TestCase):
    def setUp(self):
        self.ws = os.path.realpath(tempfile.mkdtemp(prefix="la-cmd-"))
        self.addCleanup(shutil.rmtree, self.ws, ignore_errors=True)
        os.makedirs(os.path.join(self.ws, "sub"))
        # Der Arbeitsordner der Tests liegt selbst im Temp-Ordner: die Ausnahme hier abschalten, sonst wäre alles daneben frei
        self.temp_dirs = cmdcheck.temp_dirs
        patcher = mock.patch.object(cmdcheck, "temp_dirs", return_value=[])
        patcher.start()
        self.addCleanup(patcher.stop)

    def verdict(self, cmd, perm=3, **kw):
        a = dict(store.agent_defaults(), id="t", workspace=self.ws, permission=perm, **kw)
        return tools.classify("run_command", {"command": cmd}, tools.Ctx(a, perm))

    def expect(self, verdict, commands, **kw):
        for cmd in commands:
            with self.subTest(cmd=cmd):
                self.assertEqual(self.verdict(cmd, **kw)[0], verdict)

    @POSIX
    def test_deleting_outside_or_unclear_asks(self):
        self.expect("ask", [
            "rm ../a.txt", "rm ~/Dokumente/a.txt", "mv ~/Dokumente x", "mv a.txt ~/b.txt", "cd .. && rm a.txt", "cd sub; cd ../..; rm a.txt",
            "rm \"$ZIEL\"", "rm $(cat liste)", "ls | xargs rm", "find . -exec rm {} +", "find . -name '*.o' -exec rm {} \\;",
            "\\rm ../a.txt", "/bin/rm ../a.txt", "bash -c 'rm ../a.txt'", "if true; then rm ../a.txt; fi", "truncate -s 0 ../a.txt",
            "echo \"$(rm ../a.txt)\"", "X=1 rm ../a.txt", "rm a.txt ../b.txt", "for f in *; do rm \"$f\"; done", "rm C:\\\\Daten\\\\a",
            "python3 -c 'import shutil; shutil.rmtree(\"x\")'"])

    @POSIX
    def test_work_inside_the_folder_stays_free(self):
        self.expect("auto", [
            "rm a.txt", "rm a.txt *.tmp", "rm ./sub/a.txt", "mv a.txt sub/", "mv 'a b.txt' c.txt", "cd sub && rm a.txt", "rm " + self.ws + "/a.txt",
            "rm a.txt 2>/dev/null", "echo 'rm ../x' > notiz.txt", "echo a > b.txt 2>&1", "git status", "git rm a.txt", "ls -la ~", "cat /etc/hosts",
            "cp /etc/hosts .", "cp a.txt b.txt", "grep -r mv /etc", "cat > plan.md <<'EOF'\nrm ../alles\nEOF", "sed 's/a/b/' ~/.bashrc",
            "ls # rm ../x", "docker run --rm bild", "python3 skript.py", "mkdir -p sub/neu && touch sub/neu/a"] if self.free() else [])

    def free(self):
        return not any(tools._within_folder(self.ws, p) for p in tools.PROTECTED)      # macOS: Temp liegt unter /private

    @POSIX
    def test_system_paths_in_commands_ask(self):
        self.expect("ask", [
            "echo x >> ~/.bashrc", "echo x >> $HOME/.bashrc", "echo x >>\"${HOME}/.profile\"", "echo x | tee -a ~/.zshrc", "cp .bashrc ~/",
            "cp a.desktop ~/.config/autostart/a.desktop", "cp -t ~/.config/autostart a.desktop", "ln -s x ~/.local/bin/ls", "sed -i s/a/b/ ~/.bashrc",
            "echo x > .git/hooks/pre-commit", "cat > ~/.bashrc <<EOF\nx\nEOF", "touch /etc/x", "echo x > $UNBEKANNT/.bashrc"])

    @WINDOWS
    def test_powershell(self):
        self.expect("ask", [
            "Remove-Item C:\\Daten\\* -Force", "Get-ChildItem . | Remove-Item -Force", "del ..\\a.txt", "Move-Item a.txt $env:USERPROFILE\\b.txt",
            "Remove-Item a.txt,..\\b.txt", "Set-Location ..; Remove-Item a.txt", "cmd /c del ..\\a.txt", "Get-ChildItem | % { Remove-Item $_ }",
            "Add-Content C:\\Windows\\x.txt y", "'x' > $HOME\\.gitconfig", "Set-Content -Path .git\\config -Value x", "[IO.File]::Delete('x')"])
        self.expect("auto", [
            "Remove-Item a.txt", "Remove-Item .\\sub\\a.txt -Force", "del a.txt", "Move-Item a.txt sub\\b.txt", "Remove-Item '%s\\a.txt'" % self.ws,
            "Set-Content a.txt 'C:\\Windows'", "Get-Content C:\\Windows\\win.ini", "'x' > b.txt", "Copy-Item C:\\Windows\\win.ini .",
            "Remove-Item a.txt -ErrorAction SilentlyContinue"])

    def test_renaming_and_overwriting_outside_asks(self):
        other = os.path.realpath(tempfile.mkdtemp(prefix="la-other-"))
        self.addCleanup(shutil.rmtree, other, ignore_errors=True)
        os.makedirs(os.path.join(other, "sub"))
        old = os.path.join(other, "a.txt")
        for f in (old, os.path.join(self.ws, "a.txt")):
            open(f, "w").close()
        o = other.replace("\\", "/")
        self.expect("ask", [c.replace("{o}", o) for c in (
            "ren '{o}/a.txt' b.txt", "Rename-Item -Path '{o}/a.txt' -NewName b.txt", "Set-Content -Value x -Path '{o}/a.txt'",
            "Set-Content -Path:'{o}/a.txt' x", "echo x > '{o}/a.txt'", "echo x >> '{o}/a.txt'", "cp a.txt '{o}/a.txt'", "cp a.txt '{o}'",
            "cp -r sub '{o}'", "robocopy sub '{o}' /MIR", "robocopy '{o}' sub /MOVE", "(Get-Item '{o}/a.txt').Delete()",
            "Get-ChildItem '{o}' | ForEach-Object Delete", "echo x > $UNBEKANNT",
            "echo x > '{o}/neu.txt'", "cp a.txt '{o}/sub/neu.txt'", "mkdir '{o}/neu'")])
        if self.free():
            self.expect("auto", [c.replace("{o}", o) for c in (
                "cp '{o}/a.txt' b.txt", "ren a.txt b.txt", "echo x > a.txt", "robocopy '{o}' sub /E",
                "sed -i 's/$/x/' a.txt")])

    def test_downloads_and_unpacking_outside_ask(self):
        self.expect("ask", [
            "curl.exe -o ../a.bin https://a.example", "curl -sLo ../a.bin https://a.example", "curl --output=../a.bin https://a.example",
            "Invoke-WebRequest https://a.example -OutFile ../a.bin", "iwr https://a.example -outf ../a.bin", "wget -O ../a.bin https://a.example",
            "wget -P .. https://a.example", "Expand-Archive a.zip -DestinationPath ../x", "Expand-Archive a.zip ../x",
            "Expand-Archive -Path a.zip ../x", "unzip a.zip -d ../x", "tar -xzf a.tgz -C ../x", "cd .. && curl -O https://a.example/a"])
        if self.free():
            self.expect("auto", [
                "curl -o a.bin https://a.example", "curl -s https://a.example", "Invoke-WebRequest https://a.example -OutFile a.bin",
                "Expand-Archive a.zip", "Expand-Archive a.zip -DestinationPath sub", "unzip a.zip", "unzip -l ../a.zip", "tar -xzf a.tgz",
                "tar -tzf ../a.tgz", "wget https://a.example"])

    def test_temp_folder_is_exempt(self):
        with mock.patch.object(cmdcheck, "temp_dirs", self.temp_dirs):
            a = dict(store.agent_defaults(), id="t", workspace=self.ws, permission=3)
            outside = os.path.join(os.path.dirname(self.ws), "la-zwischen.txt")
            if self.free():
                self.assertEqual(tools.classify("write_file", {"path": outside}, tools.Ctx(a, 3))[0], "auto")
                self.expect("auto", ["echo x > ../la-zwischen.txt", "curl -o ../a.bin https://a.example"])
            self.expect("ask", ["echo x > ~/la-neu.txt", "curl -o ~/a.bin https://a.example"])

    def test_temp_variable_pointing_at_home_is_ignored(self):
        with mock.patch.object(cmdcheck.tempfile, "gettempdir", return_value=os.path.expanduser("~")):
            self.assertNotIn(os.path.normcase(os.path.realpath(os.path.expanduser("~"))), self.temp_dirs())

    def test_write_tools_outside_ask_in_level_3(self):
        outside = os.path.join(os.path.dirname(self.ws), "la-fremd.txt")
        a = dict(store.agent_defaults(), id="t", workspace=self.ws, permission=3)
        for name in ("write_file", "edit_file"):
            verdict, why = tools.classify(name, {"path": outside}, tools.Ctx(a, 3))
            self.assertEqual(verdict, "ask")
            self.assertIn("außerhalb des Arbeitsordners", why)
            self.assertEqual(tools.classify(name, {"path": "neu.txt"}, tools.Ctx(a, 3))[0], "auto")

    @POSIX
    def test_extra_folders_and_sandbox(self):
        extra = os.path.realpath(tempfile.mkdtemp(prefix="la-extra-"))
        self.addCleanup(shutil.rmtree, extra, ignore_errors=True)
        if self.free():
            self.expect("auto", ["rm %s/a.txt" % extra], extra_dirs=[extra])
        self.expect("ask", ["rm %s/a.txt" % extra])
        self.expect("auto", ["rm ../a.txt"], sandbox=True)      # dort kommt der Befehl ohnehin nicht heraus

    def test_reason_removes_always_allow(self):
        self.assertIn("außerhalb des Arbeitsordners", self.verdict("mv ../a.txt b.txt", perm=2)[1])

    def test_odd_input_does_not_fail(self):
        for cmd in ("", "'", '"', "${", ">", "rm", "cd", "a <<EOF", "$(", "\\", "{}", "2>", "rm --", "cp", "bash -c", "\n" * 50, "rm '" + "a" * 5000):
            with self.subTest(cmd=cmd[:20]):
                self.assertIsInstance(cmdcheck.check(cmd, [self.ws], tools._expand, tools._protected), str)
                self.assertIsInstance(cmdcheck.kinds(cmd, [self.ws]), list)


class AlwaysAllowTests(unittest.TestCase):
    def run_tool(self, chat, cmd, always=False):
        """Führt einen Befehl über den Ablauf des Agenten aus und meldet, ob nachgefragt wurde."""
        a = dict(store.agent_defaults(), id="t", name="T", workspace=tempfile.mkdtemp(prefix="la-always-"), permission=2)
        run = agent.Run(chat["id"], False)
        ctx = tools.Ctx(a, 2)
        ctx.chat = chat
        asked = []

        class Event:
            def wait(self, _t):
                asked.append(True)
                run.pending["c"].update(allow=True, always=always)
                return True
        tc = {"id": "c", "function": {"name": "run_command", "arguments": tools.json.dumps({"command": cmd, "purpose": "Test"})}}
        with mock.patch.object(agent.threading, "Event", Event), mock.patch.object(tools, "execute", lambda *_a: (True, "ok")):
            agent._run_tool(run, chat, a, ctx, {"run_command"}, tc)
        return bool(asked)

    def test_the_same_kind_is_free_and_chains_need_every_part(self):
        chat = {"id": store.new_id(), "messages": [], "always_allow": []}
        self.assertTrue(self.run_tool(chat, "git status", always=True))
        self.assertFalse(self.run_tool(chat, "git status -s"))
        self.assertTrue(self.run_tool(chat, "git commit -m x"))
        self.assertTrue(self.run_tool(chat, "git status; ls -la", always=True))
        self.assertFalse(self.run_tool(chat, "ls sub; git status"))
        self.assertTrue(self.run_tool(chat, "ls; whoami"))

    def test_more_than_the_approved_kind_still_asks(self):
        chat = {"id": store.new_id(), "messages": [], "always_allow": []}
        for cmd in ("cat a.txt", "git log", "python3 a.py", "rm a.txt", "cp a b", "echo a > b.txt"):
            self.run_tool(chat, cmd, always=True)
        for cmd in ("cat ../a.txt", "cat ~/a.txt", "cat $X", "cat a.txt > ../b.txt", "cat a.txt > ~/b.txt", "cp a ~/b", "git -C sub log", "git push",
                    "python3 b.py", "python3 -c 'print(1)'", "rm ../a.txt", "rm -rf sub", "echo x >> ~/.bashrc", "cat a.txt | sh", "cat \"$(whoami)\"",
                    "echo `whoami`", "X=1 cat a.txt", "cat --x=/etc/passwd"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.run_tool(chat, cmd))
        for cmd in ("cat b.txt | cat", "python3 a.py --los", "git log --oneline 2>/dev/null", "echo hallo"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.run_tool(chat, cmd))

    def test_doubtful_commands_are_only_free_word_for_word(self):
        chat = {"id": store.new_id(), "messages": [], "always_allow": []}
        self.assertTrue(self.run_tool(chat, "python3 -c 'print(1)'", always=True))
        self.assertFalse(self.run_tool(chat, "python3 -c 'print(1)'"))
        self.assertTrue(self.run_tool(chat, "python3 -c 'print(2)'"))
        self.run_tool(chat, "curl https://a.example", always=True)
        self.assertTrue(self.run_tool(chat, "curl https://a.example"))      # nach einem Befehl gilt der Chat als privat: Netz fragt jedes Mal

    def test_full_paths_into_the_own_folder(self):
        ws = os.path.realpath(tempfile.gettempdir())
        self.assertEqual(cmdcheck.kinds('cat "%s"' % os.path.join(ws, "a.txt"), [ws]), ["cat"])
        self.assertEqual(cmdcheck.kinds('cat "%s"' % os.path.join(ws, "..", "a.txt"), [ws]), [])
        self.assertEqual(cmdcheck.kinds('cat "%s"' % (ws + "x"), [ws]), [])

    def test_old_blanket_approval_no_longer_counts(self):
        self.assertTrue(self.run_tool({"id": store.new_id(), "messages": [], "always_allow": ["run_command"]}, "git status"))


if __name__ == "__main__":
    unittest.main()
