"""Gemeinsames der Schnittstelle: Routen, Fehler, Hilfen."""

import re

from ..i18n import tr

ROUTES = []

_HEARTBEAT = [0.0]       # Zeitpunkt der letzten Meldung der Oberfläche (Programmfenster)
WINDOW_GONE = 90.0       # s ohne Meldung: Das Fenster ist zu. Minimiert meldet es sich nur noch etwa einmal je Minute.


class ApiError(Exception):
    def __init__(self, msg, code=400):
        super().__init__(msg)
        self.code = code


def route(method, pattern):
    rx = re.compile(pattern)

    def deco(fn):
        ROUTES.append((method, rx, fn))
        return fn
    return deco


def _local_only(h):
    if not h.loopback:
        raise ApiError(tr("Nur am Rechner selbst"), 403)
