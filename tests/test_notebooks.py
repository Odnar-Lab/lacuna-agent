"""Verbindung zu Lacuna Notes: Freigaben säubern, Notizbücher finden, dem Modell das Format nennen."""

import json
import os
import tempfile
import unittest
import unittest.mock

import support      # noqa: F401  eigener Datenordner

from lacuna import app  # noqa: F401  zuerst, wie im Programm
from lacuna import agent, notebooks, tools
from lacuna.api import agents
from lacuna.api.base import ApiError


def notebook(name="Mein Buch"):
    root = os.path.join(tempfile.mkdtemp(prefix="lacuna-nb-"), name)
    os.makedirs(root)
    with open(os.path.join(root, notebooks.MARKER), "w", encoding="utf-8") as f:
        f.write('{"name": "x"}')
    return os.path.realpath(root)


def notes_home(recent):
    home = tempfile.mkdtemp(prefix="lacuna-notes-")
    with open(os.path.join(home, "settings.json"), "w", encoding="utf-8") as f:
        json.dump({"recent": recent}, f)
    return unittest.mock.patch.dict(os.environ, {"LACUNA_NOTES_HOME": home})


class SharedPathTests(unittest.TestCase):
    def test_quotes_from_copy_as_path_are_removed(self):
        for raw in ('"C:\\a b"', "'C:\\a b'", "  „C:\\a b“ ", "C:\\a b"):
            self.assertEqual(notebooks.clean_path(raw), "C:\\a b")

    def test_saved_entry_with_quotes_works_without_saving_again(self):
        root = notebook()
        ctx = tools.Ctx({"extra_dirs": ['"%s"' % root]}, 2)
        self.assertIn(root, ctx.roots)
        self.assertTrue(ctx.resolve(os.path.join(root, "Seite.md")))

    def test_saving_cleans_and_reports_missing_folders(self):
        root = notebook()
        self.assertEqual(agents._shared_paths(['"%s"' % root, "", root], []), [root])
        with self.assertRaises(ApiError):
            agents._shared_paths([os.path.join(root, "gibt-es-nicht")], [])
        with self.assertRaises(ApiError):
            agents._shared_paths(["nur ein Name"], [])

    def test_old_entry_of_a_deleted_file_does_not_block_saving(self):
        gone = os.path.join(notebook(), "weg.pdf")
        self.assertEqual(agents._shared_paths([gone], [gone]), [gone])


class KnownNotebookTests(unittest.TestCase):
    def test_only_existing_notebooks_are_listed(self):
        root = notebook()
        plain = tempfile.mkdtemp(prefix="lacuna-plain-")
        with notes_home([{"root": root, "name": "Buch"}, {"root": plain, "name": "kein Buch"},
                         {"root": "\\\\rechner\\freigabe", "name": "Netz"}, {"root": "relativ"}, "Unsinn"]):
            self.assertEqual(notebooks.known(), [{"path": root, "name": "Buch", "cloud": ""}])

    def test_broken_settings_give_an_empty_list(self):
        with notes_home([]) as _:
            with open(notebooks.settings_file(), "w", encoding="utf-8") as f:
                f.write("kaputt")
            self.assertEqual(notebooks.known(), [])

    def test_cloud_folder_is_named(self):
        self.assertEqual(notebooks.cloud(os.path.join("home", "OneDrive - Firma", "Buch")), "OneDrive - Firma")
        self.assertEqual(notebooks.cloud(os.path.join("home", "Documents", "Buch")), "")


class PromptTests(unittest.TestCase):
    def prompt(self, extra):
        a = {"name": "Helfer", "extra_dirs": extra}
        return agent.system_prompt(a, tools.Ctx(a, 2), ["read_file", "write_file"])

    def test_shared_notebook_is_explained(self):
        root = notebook()
        text = self.prompt([root])
        self.assertIn(root, text)
        self.assertIn("LACUNA NOTES", text)
        self.assertIn("Boards/Fahrplan.board.json", text)

    def test_without_notebook_the_model_is_told_how_to_share_one(self):
        with notes_home([]):
            text = self.prompt([])
        self.assertIn("Helfer", text)
        self.assertIn("Freigeben", text)

    def test_nothing_about_notes_when_it_is_not_there(self):
        with unittest.mock.patch.dict(os.environ, {"LACUNA_NOTES_HOME": tempfile.mkdtemp()}):
            self.assertNotIn("Lacuna Notes", self.prompt([]))


if __name__ == "__main__":
    unittest.main()
