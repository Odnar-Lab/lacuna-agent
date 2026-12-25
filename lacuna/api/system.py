"""Fernzugriff, Autostart, Update-Anzeige und Beenden."""

import os
import secrets
import subprocess
import sys
import threading
import time

from .. import __version__, agent as agentmod, browser, download, i18n, llama, optimize, store, toast, updater, updates
from ..i18n import tr
from ..app import REMOTE
from .base import _HEARTBEAT, ApiError, _local_only, route

# ---------------------------------------------------------------- Fernzugriff und System

@route("GET", "/api/remote")
def r_remote(h):
    h.send_json(REMOTE.info(h.loopback))


@route("PUT", "/api/language")
def r_language(h):
    d = h.json_body()
    lg = d.get("language")
    if lg not in ("auto", "de", "en"):
        raise ApiError(tr("Unbekannte Sprache"), 400)
    store.update(lambda c: c.update(language=lg))
    h.send_json({"ok": True, "lang": i18n.lang(), "language": lg})


@route("PUT", "/api/remote")
def r_remote_put(h):
    if not h.loopback:
        raise ApiError(tr("Der Fernzugriff lässt sich nur am Rechner selbst ändern"), 403)
    d = h.json_body()

    def fn(c):
        r = c["remote"]
        if "enabled" in d:
            r["enabled"] = bool(d["enabled"])
        if "downgrade_class3" in d:
            r["downgrade_class3"] = bool(d["downgrade_class3"])
        if "extra_hosts" in d:
            r["extra_hosts"] = [str(x).strip().lower() for x in d["extra_hosts"] if str(x).strip()]
        if d.get("new_token"):
            r["token"] = secrets.token_urlsafe(24)
        if "password" in d:
            pw = str(d["password"]).strip()
            if len(pw) < 8:
                raise ApiError(tr("Das Passwort braucht mindestens 8 Zeichen"))
            if any(ch in pw for ch in ';,"\\ \r\n\t'):
                raise ApiError(tr("Bitte keine Leerzeichen, Kommas, Semikolons, Anführungszeichen oder Backslashes verwenden"))
            r["token"] = pw
    store.update(fn)
    REMOTE.apply()
    store.audit("remote_config", enabled=store.get()["remote"]["enabled"])
    h.send_json(REMOTE.info())


@route("GET", "/api/autostart")
def r_autostart(h):
    from .. import shortcuts
    h.send_json({"enabled": shortcuts.autostart_enabled()})


@route("POST", "/api/autostart")
def r_autostart_set(h):
    from .. import shortcuts
    try:
        on = shortcuts.autostart_set(bool(h.json_body().get("enabled")))
    except (OSError, RuntimeError):
        raise ApiError(tr("Der Autostart-Eintrag konnte nicht angelegt werden"))
    h.send_json({"enabled": on})


# ---------------------------------------------------------------- Update-Anzeige (standardmäßig aus)

def _busy() -> list:
    """Was ein Neustart abbrechen würde (für die Warnung in der Update-Karte)."""
    out = []
    if any(j.get("state") == "running" for j in list(download.JOBS.values())):
        out.append(tr("Downloads"))
    if optimize.OPTIMIZER.state == "running":
        out.append(tr("eine Optimierung"))
    if any(not r.done for r in list(agentmod.RUNS.values())):
        out.append(tr("laufende Agentenaufträge"))
    return out


@route("POST", "/api/notify")
def r_notify(h):
    """Windows-Meldung unter eigenem Namen. Nur am Rechner selbst; der Text entsteht hier aus Chatname und Zustand.
    Antwort native=False: Der Browser zeigt dann seine eigene Meldung."""
    _local_only(h)
    d = h.json_body()
    if not toast.available():
        return h.send_json({"native": False})
    if d.get("off"):
        toast.unregister()
        return h.send_json({"native": True})
    state = {"ask": tr("Freigabe nötig"), "done": tr("Fertig")}.get(d.get("state"))
    if not state:                      # nur nachfragen, ob dieser Rechner eigene Meldungen kann
        return h.send_json({"native": True})
    chat = store.chat_get(str(d.get("chat_id") or "")) or {}
    h.send_json({"native": toast.show("Lacuna Agent", (chat.get("title") or tr("Neuer Chat")) + " · " + state)})


@route("GET", "/api/update")
def r_update(h):
    h.send_json(dict(updates.state(), busy=_busy(), git=updater.is_git_install()))


@route("PUT", "/api/update")
def r_update_set(h):
    """Prüfung ein- oder ausschalten, eine Version ignorieren. Nur am Rechner selbst."""
    _local_only(h)
    d = h.json_body()
    s = updates.set_options(d.get("check") if "check" in d else None,
                            (d.get("ignore") or "") if "ignore" in d else None)
    h.send_json(dict(s, busy=_busy()))


@route("POST", "/api/update/check")
def r_update_check(h):
    """Jetzt bei GitHub nachfragen (nur auf Klick, am Rechner selbst)."""
    _local_only(h)
    h.send_json(dict(updates.check(), busy=_busy(), git=updater.is_git_install()))


UPDATE_STATUS = os.path.join(store.APPDIR, "update-status.json")


@route("GET", "/api/update/run")
def r_update_run_status(h):
    """Fortschritt der Aktualisierung (das Skript schreibt ihn in eine Datei)."""
    h.send_json(updater.read_status(UPDATE_STATUS))


@route("POST", "/api/update/run")
def r_update_run(h):
    """Startet das Aktualisierungsskript (updater.py) als eigenen Prozess. Nur am Rechner selbst und nur auf Klick."""
    _local_only(h)
    d = h.json_body()
    if updater.is_git_install():
        raise ApiError(tr("Dieser Ordner ist eine Git-Installation. Aktualisiere dort mit „git pull“."))
    s = updates.state()
    if not s["available"]:
        raise ApiError(tr("Es gibt keine neuere Version. Bitte zuerst prüfen."))
    if _busy() and not d.get("force"):
        raise ApiError(tr("Es laufen noch Aufgaben: {0}", ", ".join(_busy())), 409)
    if updater.is_running(UPDATE_STATUS):
        raise ApiError(tr("Eine Aktualisierung läuft bereits."), 409)
    updater.Status(UPDATE_STATUS).set("starting", tr("Starte die Aktualisierung …"), step=0)
    store.audit("update_started", von=__version__, nach=s["latest"])
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.Popen([sys.executable, "-m", "lacuna.updater", "--yes", "--status-file", UPDATE_STATUS],
                     cwd=updater.ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=flags)
    h.send_json(updater.read_status(UPDATE_STATUS))


@route("GET", "/api/audit")
def r_audit(h):
    n = min(500, int(h.query.get("n") or 100))
    try:
        with open(store.AUDIT_PATH, encoding="utf-8") as f:
            lines = f.read().splitlines()[-n:]
    except OSError:
        lines = []
    h.send_json({"lines": lines})


@route("GET", "/api/shortcuts")
def r_sc_get(h):
    from .. import shortcuts
    h.send_json(shortcuts.status())


@route("POST", "/api/shortcuts")
def r_sc_post(h):
    from .. import shortcuts
    if not h.loopback:
        raise ApiError(tr("Nur am Rechner selbst"), 403)
    d = h.json_body()
    kinds = [k for k in ("start_menu", "desktop") if d.get(k)]
    try:
        shortcuts.create(kinds)
        shortcuts.remove([k for k in ("start_menu", "desktop") if d.get("remove_" + k)])
    except RuntimeError as e:
        raise ApiError(str(e), 500)
    store.audit("shortcuts", kinds=kinds)
    h.send_json(shortcuts.status())


@route("POST", "/api/quit")
def r_quit(h):
    if not h.loopback:
        raise ApiError(tr("Nur am Rechner selbst"), 403)
    h.send_json({"ok": True})
    llama.MANAGER.stop()
    browser.stop_all()
    threading.Timer(0.3, lambda: os._exit(0)).start()


def busy() -> str:
    """Grund, warum Lacuna Agent noch nicht enden soll (leer = untätig)."""
    if store.get()["remote"]["enabled"]:
        return "Fernzugriff"
    if any(not r.done for r in agentmod.RUNS.values()):
        return "Agent arbeitet"
    if any(j["state"] == "running" for j in download.public_jobs()):
        return "Download"
    return ""


def _stop_heavy() -> None:
    """Fenster zu: eine laufende Optimierung sofort abbrechen. Der Server wird mit beendet, damit auch eine gerade
    laufende Messung sofort endet. Es wird nichts gespeichert. Ein Download darf zu Ende laufen."""
    if optimize.OPTIMIZER.state == "running":
        optimize.OPTIMIZER.stop()
        llama.MANAGER.stop()


def _quit_when_idle(poll: float = 2.0) -> None:
    closed = time.time()
    _stop_heavy()
    while busy():
        time.sleep(poll)
        if _HEARTBEAT[0] > closed + 3:      # inzwischen ist wieder ein Fenster offen: Dessen Ende meldet sich selbst
            return
    llama.MANAGER.stop()
    browser.stop_all()
    os._exit(0)


@route("POST", "/api/window-closed")
def r_window_closed(h):
    """Das Programmfenster wurde geschlossen: beenden, sobald nichts mehr läuft."""
    if not h.loopback:
        raise ApiError(tr("Nur am Rechner selbst"), 403)
    h.send_json({"waiting_for": busy()})
    threading.Thread(target=_quit_when_idle, daemon=True).start()
