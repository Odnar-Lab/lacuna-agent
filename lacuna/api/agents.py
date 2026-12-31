"""Agenten und ihr Browser."""

import os
import subprocess
import threading

from .. import browser, notebooks, sandbox, store, tools
from ..i18n import tr
from .base import ApiError, _local_only, route

# ---------------------------------------------------------------- Agenten

def _shared_paths(entries: list, before: list) -> list:
    """Freigaben säubern. Ein neuer Eintrag, den es nicht gibt, wirkte still nicht: das lieber sofort sagen."""
    out = []
    for d in entries:
        p = notebooks.clean_path(d)
        if not p or p in out:
            continue
        network = p.replace("/", "\\").startswith("\\\\")      # nicht nachsehen: schickt sonst die Anmeldung dorthin
        if d not in before and not network and not (os.path.isabs(os.path.expanduser(p)) and os.path.exists(os.path.expanduser(p))):
            raise ApiError(tr("Diesen Ordner oder diese Datei gibt es nicht: {0}. Gib den vollständigen Pfad an.", p))
        out.append(os.path.expanduser(p))
    return out


def _clean_agent(data: dict, base: dict) -> dict:
    a = dict(base)
    for k in ("name", "emoji", "provider", "model", "system_prompt", "workspace"):
        if k in data:
            a[k] = str(data[k]).strip() if k != "system_prompt" else str(data[k])
    if "permission" in data:
        a["permission"] = min(3, max(1, int(data["permission"])))
    if "thinking" in data:
        a["thinking"] = data["thinking"] if data["thinking"] in ("off", "low", "default", "high") else "default"
    if "temperature" in data:
        t = data["temperature"]
        a["temperature"] = None if t in (None, "") else min(2.0, max(0.0, float(t)))
    for k, lo, hi in (("context", 2048, 1_000_000), ("max_steps", 1, 200)):
        if k in data:
            a[k] = min(hi, max(lo, int(data[k])))
    if "auto_summary" in data:
        a["auto_summary"] = bool(data["auto_summary"])
    if "vision" in data:
        a["vision"] = bool(data["vision"])
    for k in ("sandbox", "sandbox_net"):
        if k in data:
            a[k] = data[k] is True
    if "extra_dirs" in data:
        a["extra_dirs"] = _shared_paths(data["extra_dirs"], base.get("extra_dirs") or [])
    if "tools" in data:
        # None („alle“) gilt hier ohne das Browser-Werkzeug: Das schaltet man bewusst und ausdrücklich ein.
        a["tools"] = [n for n, s in tools.SPECS.items() if s[0] != "browser"] if data["tools"] is None \
            else [t for t in data["tools"] if t in tools.SPECS]
    if "browser_allow" in data:
        a["browser_allow"] = [str(x).strip() for x in (data["browser_allow"] or []) if str(x).strip()][:50]
    if "net_allow" in data:
        a["net_allow"] = [str(x).strip() for x in (data["net_allow"] or []) if str(x).strip()][:50]
    if "net_guard" in data:
        on = data["net_guard"] is not False
        if not on and base.get("net_guard", True) is not False and data.get("net_guard_confirm") is not True:
            # Auch serverseitig: Abschalten nur mit ausdrücklicher Bestätigung der Warnung in der Oberfläche
            raise ApiError(tr("Der Schutz vor Datenabfluss lässt sich nur nach Bestätigung der Warnung abschalten."))
        a["net_guard"] = on
    if not a["name"]:
        raise ApiError(tr("Der Agent braucht einen Namen"))
    return a


@route("POST", "/api/agents")
def r_agent_new(h):
    a = _clean_agent(h.json_body(), store.agent_defaults())
    a["id"] = store.new_id()
    store.update(lambda c: c["agents"].append(a))
    h.send_json(a)


@route("PUT", r"/api/agents/(\w+)")
def r_agent_put(h, aid):
    data = h.json_body()
    out = {}

    def fn(c):
        for i, a in enumerate(c["agents"]):
            if a["id"] == aid:
                out.update(_clean_agent(data, a))
                c["agents"][i] = out
                return
        raise ApiError(tr("Agent nicht gefunden"), 404)
    store.update(fn)
    h.send_json(out)


@route("DELETE", r"/api/agents/(\w+)")
def r_agent_del(h, aid):
    def fn(c):
        if len(c["agents"]) <= 1:
            raise ApiError(tr("Der letzte Agent kann nicht gelöscht werden"))
        c["agents"] = [a for a in c["agents"] if a["id"] != aid]
    store.update(fn)
    try:
        browser.reset_profile(aid)          # Browserprofil (Anmeldungen) des gelöschten Agenten mit entfernen
    except ValueError:
        pass
    threading.Thread(target=sandbox.cleanup, args=(aid,), daemon=True).start()
    h.send_json({"ok": True})


@route("GET", "/api/notebooks")
def r_notebooks(h):
    _local_only(h)
    h.send_json({"installed": notebooks.installed(), "notebooks": notebooks.known()})


# ---------------------------------------------------------------- Browser-Werkzeug (nur am Rechner selbst)



@route("GET", "/api/browser/status")
def r_browser_status(h):
    _local_only(h)
    h.send_json(browser.status())


@route("POST", "/api/browser/install")
def r_browser_install(h):
    _local_only(h)
    try:
        h.send_json({"ok": True, "log": browser.install(), **browser.status()})
    except (RuntimeError, OSError, subprocess.SubprocessError) as e:
        raise ApiError(str(e))


@route("POST", r"/api/agents/(\w+)/browser/login")
def r_browser_login(h, aid):
    _local_only(h)
    if not any(a["id"] == aid for a in store.get()["agents"]):
        raise ApiError(tr("Agent nicht gefunden"), 404)
    try:
        browser.start_login(aid)
    except (RuntimeError, ValueError, OSError) as e:
        raise ApiError(str(e))
    h.send_json({"ok": True})


def _agent_or_404(aid):
    if not any(a["id"] == aid for a in store.get()["agents"]):
        raise ApiError(tr("Agent nicht gefunden"), 404)


@route("GET", r"/api/agents/(\w+)/browser/shot")
def r_browser_shot(h, aid):
    # Nur ansehen: auch aus der Ferne erlaubt (wer dort angemeldet ist, sieht im Chat ohnehin alle Ergebnisse). Eingaben bleiben am Rechner.
    _agent_or_404(aid)
    def num(k):
        try:
            return int(float(h.query.get(k, "0")))
        except ValueError:
            return 0
    h.send_json(browser.live_shot(aid, h.query.get("k", ""), num("w"), num("h")))


@route("POST", r"/api/agents/(\w+)/browser/input")
def r_browser_input(h, aid):
    _agent_or_404(aid)
    data = h.json_body()
    if not h.loopback and data.get("kind") != "wheel":
        raise ApiError(tr("Nur am Rechner selbst"), 403)      # aus der Ferne ist nur Scrollen erlaubt
    try:
        h.send_json(browser.live_input(aid, {k: data.get(k) for k in ("kind", "x", "y", "dx", "dy", "button", "count", "key", "text", "paste")},
                                       remote=not h.loopback))
    except (RuntimeError, ValueError, OSError) as e:
        raise ApiError(str(e))


@route("POST", r"/api/agents/(\w+)/browser/open")
def r_browser_open(h, aid):
    _local_only(h)
    _agent_or_404(aid)
    try:
        browser.open_live(aid)
    except (RuntimeError, ValueError, OSError) as e:
        raise ApiError(str(e))
    h.send_json({"ok": True})


@route("POST", r"/api/agents/(\w+)/browser/stop")
def r_browser_stop(h, aid):
    _local_only(h)
    _agent_or_404(aid)
    browser.stop(aid)
    h.send_json({"ok": True})


@route("POST", r"/api/agents/(\w+)/browser/reset")
def r_browser_reset(h, aid):
    _local_only(h)
    if not any(a["id"] == aid for a in store.get()["agents"]):
        raise ApiError(tr("Agent nicht gefunden"), 404)
    browser.reset_profile(aid)
    h.send_json({"ok": True})
