"""Erzeugt die Symboldateien aus zwei Vorlagen (1024 x 1024, transparente Ecken):
  assets/icon-dark-source.png   dunkle Kachel (für das dunkle Design, Taskleiste und Fenster)
  assets/icon-light-source.png  helle Kachel (für das helle Design)
Ergebnis: lacuna/web/icon-dark.png, icon-light.png, icon.png (= dunkel) und assets/lacuna.ico (= dunkel).
Aufruf:  python assets/make_icon.py        (braucht Pillow, nur für diesen Schritt)
"""

import os

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(os.path.dirname(HERE), "lacuna", "web")
SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]


def load(name):
    return Image.open(os.path.join(HERE, name)).convert("RGBA").resize((256, 256), Image.LANCZOS)


dark, light = load("icon-dark-source.png"), load("icon-light-source.png")
dark.save(os.path.join(WEB, "icon-dark.png"), optimize=True)
light.save(os.path.join(WEB, "icon-light.png"), optimize=True)
dark.save(os.path.join(WEB, "icon.png"), optimize=True)
dark.save(os.path.join(HERE, "lacuna.ico"), sizes=SIZES)
print("Symbole geschrieben")