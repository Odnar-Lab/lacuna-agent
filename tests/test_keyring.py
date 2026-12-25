"""API-Schlüssel im Linux-Schlüsselbund: geprüft mit einem nachgestellten secret-tool."""

import support      # noqa: F401  (eigener Datenordner, vor lacuna)
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lacuna import plat, store, tools      # noqa: E402


class KeyringTest(unittest.TestCase):
    def setUp(self):
        self.ring = {}

        def fake(args, text=None):
            ident = args[-1]
            if args[0] == "store":
                self.ring[ident] = text
                return ""
            if args[0] == "clear":
                self.ring.pop(ident, None)
                return ""
            return self.ring.get(ident)

        for patch in (mock.patch.object(store, "_secret_tool", fake), mock.patch.object(plat, "IS_WIN", False),
                      mock.patch.object(plat, "IS_LINUX", True), mock.patch.dict(store._secrets, clear=True)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_key_goes_to_keyring_and_comes_back(self):
        sealed = store.seal("geheim-123")
        self.assertTrue(sealed.startswith("keyring:"))
        self.assertNotIn("geheim", sealed)
        store._secrets.clear()
        self.assertEqual(store.unseal(sealed), "geheim-123")

    def test_without_keyring_the_old_form_stays(self):
        with mock.patch.object(store, "_secret_tool", return_value=None):
            sealed = store.seal("geheim-123")
            self.assertTrue(sealed.startswith("plain:"))
            self.assertEqual(store.unseal(sealed), "geheim-123")
            self.assertEqual(store.unseal("keyring:fehlt"), "")

    def test_old_keys_move_over(self):
        cfg = {"providers": [{"api_key": "plain:Z2VoZWlt"}], "websearch": {"api_key": ""}}
        store._move_to_keyring(cfg)
        self.assertTrue(cfg["providers"][0]["api_key"].startswith("keyring:"))
        self.assertEqual(store.unseal(cfg["providers"][0]["api_key"]), "geheim")
        self.assertEqual(len(store._keyring_refs(cfg)), 1)

    def test_commands_naming_the_keyring_ask(self):
        ctx = tools.Ctx({"workspace": os.path.join(store.APPDIR, "..", "kr-test")}, 3)
        self.addCleanup(lambda: os.rmdir(ctx.roots[0]) if os.path.isdir(ctx.roots[0]) else None)
        self.assertEqual(tools.classify("run_command", {"command": "secret-tool lookup app lacuna"}, ctx)[0], "ask")


if __name__ == "__main__":
    unittest.main()
