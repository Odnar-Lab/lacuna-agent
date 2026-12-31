"""Lacuna Notes: bekannte Notizbücher finden, damit man sie mit einem Klick freigeben kann, und dem Modell das Dateiformat erklären.

Die Verbindung läuft nur über den freigegebenen Ordner. Ein Notizbuch ist ein Ordner mit lacuna-notes.json, eine Seite eine Markdown-Datei."""

import json
import os
from pathlib import Path

from .i18n import tr

MARKER = "lacuna-notes.json"
_QUOTES = (('"', '"'), ("'", "'"), ("„", "“"), ("“", "”"))
_CLOUD = ("onedrive", "dropbox", "nextcloud", "google drive", "googledrive", "meine ablage", "icloud")


def clean_path(p) -> str:
    """Ohne Leerzeichen und Anführungszeichen am Rand: „Als Pfad kopieren“ unter Windows setzt welche."""
    s = str(p or "").strip()
    for a, b in _QUOTES:
        if len(s) > 1 and s.startswith(a) and s.endswith(b):
            return s[1:-1].strip()
    return s


def _network(p: str) -> bool:
    """Netzwerkpfade werden nicht angefasst: Schon das Nachsehen schickt die Windows-Anmeldung an den fremden Rechner."""
    return p.replace("/", "\\").startswith("\\\\")


def is_notebook(p: str) -> bool:
    return bool(p) and not _network(p) and os.path.isfile(os.path.join(p, MARKER))


def cloud(p: str) -> str:
    """Name des Ordners, den ein Abgleichdienst überträgt, sonst leer."""
    return next((part for part in Path(p).parts if part.lower().startswith(_CLOUD)), "")


def settings_file() -> Path:
    """Einstellungen von Lacuna Notes, am selben Ort, an dem das Programm sie ablegt."""
    home = os.environ.get("LACUNA_NOTES_HOME")
    if home:
        return Path(home) / "settings.json"
    base = os.environ.get("APPDATA") or os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "LacunaNotes" / "settings.json"


def installed() -> bool:
    return settings_file().is_file()


def known() -> list:
    """Die zuletzt in Lacuna Notes geöffneten Notizbücher, die es noch gibt: [{path, name, cloud}]."""
    try:
        recent = json.loads(settings_file().read_text("utf-8")).get("recent", [])
    except (OSError, ValueError, AttributeError):
        return []
    out = []
    for r in recent if isinstance(recent, list) else []:
        root = r.get("root") if isinstance(r, dict) else None
        if isinstance(root, str) and os.path.isabs(root) and is_notebook(root):
            name = r.get("name")
            out.append({"path": root, "name": name if isinstance(name, str) and name else os.path.basename(root), "cloud": cloud(root)})
    return out


def guide(folders: list) -> str:
    """Anleitung für das Modell. In den Text kommen nur Pfade, die der Nutzer selbst freigegeben hat, keine Inhalte aus dem Notizbuch."""
    books = [f for f in folders if is_notebook(f)]
    if not books:
        return ""
    return tr(
        "LACUNA NOTES: Freigegebene Notizbücher: {0}\n"
        "Arbeite darin nur mit list_dir, search_files, read_file, write_file und edit_file, nie mit Befehlen. Suche nicht nach "
        "dem Programm oder seinen Einstellungen. Lacuna Notes zeigt Änderungen nach wenigen Sekunden von selbst.\n"
        "- Eine Seite ist eine Datei .md und beginnt mit „# Titel“. Eine Unterseite von Projekt.md liegt in Projekt/Name.md.\n"
        "- Link auf eine Seite: [[Name]] (Dateiname ohne .md). Tag: #wort. Verlinke nur Seiten, die es als Datei gibt, das Board ist keine Seite.\n"
        "- Aufgabe: „- [ ] Text“, erledigt „- [x] Text“. Dahinter möglich: [d: JJJJ-MM-TT] als Termin, [g: klein], "
        "[g: mittel] oder [g: groß] als Größe.\n"
        "- Aufgabenordner sind Seiten unter Aufgaben/, zum Beispiel Aufgaben/Als Nächstes.md.\n"
        "- Projektboard: Datei Boards/Fahrplan.board.json in genau diesem Aufbau:\n"
        "{2}\n"
        "  Die erste Spalte steht bei x 40, jede weitere 320 weiter rechts. Karten haben x der Spalte plus 25, die erste y 90, "
        "jede weitere 140 tiefer. Ein Eintrag in links heißt „erst from, dann to“. core ist der Aufgabentext ohne die Angaben in "
        "eckigen Klammern, page die Seite als Ordner:Name, line die Zeilennummer ab 0.\n"
        "Lies eine Datei, bevor du sie änderst, und lösche nichts, was schon dasteht. Die Datei {1} und Ordner, die mit einem "
        "Punkt beginnen, änderst du nicht.",
        "; ".join(books), MARKER,
        '{"cards":[{"id":"s1","kind":"column","x":40,"y":30,"w":290,"h":640,"text":"Jetzt"},'
        '{"id":"k1","x":65,"y":90,"w":240,"text":"Angebot einholen","task":{"page":"Aufgaben:Jetzt","line":2,'
        '"core":"Angebot einholen"}}],"links":[]}')
