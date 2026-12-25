"""Holt das offene Lacuna-Agent-Fenster nach vorn (Windows). Wird durch einen Klick auf die Systemmeldung gestartet.

Läuft als eigenständiges Skript (pythonw -I focuswin.py) und nimmt bewusst keine Argumente an: Was in der Adresse der
Meldung steht, wird nicht ausgewertet."""

import re

CLASSES = ("Chrome_WidgetWin_1", "MozillaWindowClass")
_BROWSER = re.compile(r"\s+[-–—]\s+(Google Chrome|Chromium|Mozilla Firefox|Microsoft\W*Edge|Brave|Vivaldi|Opera)$")


def is_lacuna(title: str, cls: str) -> bool:
    """Nur das Programmfenster oder der Reiter, nicht zum Beispiel ein Ordner namens „Lacuna Agent“."""
    if cls not in CLASSES:
        return False
    title = _BROWSER.sub("", title)
    return title == "Lacuna Agent" or title.endswith("· Lacuna Agent")      # „⏸ Freigabe nötig · Lacuna Agent“


def focus() -> bool:
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            title, cls = ctypes.create_unicode_buffer(300), ctypes.create_unicode_buffer(100)
            user32.GetWindowTextW(hwnd, title, 300)
            user32.GetClassNameW(hwnd, cls, 100)
            if is_lacuna(title.value, cls.value):
                found.append(hwnd)
        return True

    user32.EnumWindows(each, 0)
    if not found:
        return False
    hwnd = found[0]
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)          # SW_RESTORE
    user32.SetForegroundWindow(hwnd)
    return True


if __name__ == "__main__":
    focus()
