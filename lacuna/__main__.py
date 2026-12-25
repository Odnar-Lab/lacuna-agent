import argparse

from . import app, store
from .i18n import tr

store.get()      # lädt die Konfiguration und setzt damit die Sprache für die Hilfetexte
p = argparse.ArgumentParser(prog="lacuna", description=tr("Lokale und Online-Agenten mit Weboberfläche"))
p.add_argument("--port", type=int, default=0, help=tr("Port der Oberfläche (Standard 8765)"))
p.add_argument("--no-browser", action="store_true", help=tr("Browser nicht automatisch öffnen"))
p.add_argument("--app", action="store_true", help=argparse.SUPPRESS)      # Vorgabe; bleibt für alte Verknüpfungen
p.add_argument("--tab", action="store_true", help=tr("In einem normalen Browser-Reiter statt im Programmfenster öffnen"))
p.add_argument("--install-shortcuts", action="store_true", help=tr("Verknüpfungen im Startmenü und auf dem Desktop anlegen"))
a = p.parse_args()
if a.install_shortcuts:
    from . import shortcuts
    for path in shortcuts.create(["start_menu", "desktop"]):
        print(tr("Angelegt:"), path)
else:
    app.serve(a.port, not a.no_browser, window=not a.tab)
