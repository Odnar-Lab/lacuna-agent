"""Chats, Ordner, Projekte und Läufe."""

import base64
import json
import os
import re
import subprocess
import sys
import threading
import urllib.parse

from .. import agent as agentmod, backups, docs, groups, netguard, notebooks, plat, privmark, store, tools
from ..i18n import tr
from .base import ApiError, route

# ---------------------------------------------------------------- Chats

@route("GET", "/api/chats")
def r_chats(h):
    h.send_json({"chats": store.chat_list(), "groups": groups.all_groups()})


@route("POST", "/api/chats")
def r_chat_new(h):
    aid = h.json_body().get("agent_id", "")
    if not any(a["id"] == aid for a in store.get()["agents"]):
        raise ApiError(tr("Agent nicht gefunden"), 404)
    h.send_json(store.chat_new(aid))


def _chat(cid):
    try:
        c = store.chat_get(cid)
    except ValueError:
        c = None
    if not c:
        raise ApiError(tr("Chat nicht gefunden"), 404)
    return c


@route("GET", r"/api/chats/(\w+)")
def r_chat_get(h, cid):
    c = _chat(cid)
    run = agentmod.active_run(cid)
    if run:
        c = dict(c, messages=c["messages"][:run.base_len], run_id=run.id)
    private = netguard.is_tainted(c)
    h.send_json(dict(c, private=private, lifted=not private and bool(privmark.record(cid)["lifted"]), archived=groups.is_archived(c)))


@route("GET", r"/api/chats/(\w+)/private")
def r_chat_private(h, cid):
    """Für das Schloss: was den Chat privat macht (Art, Name, Herkunft, nie der Inhalt)."""
    c = _chat(cid)
    lifted = set(privmark.record(cid)["lifted"])
    h.send_json({"items": [{"kind": i["kind"], "label": i["label"], "from": i.get("from", ""), "lifted": i["id"] in lifted}
                           for i in netguard.all_items(c)]})


@route("POST", r"/api/chats/(\w+)/private")
def r_chat_private_set(h, cid):
    """Schutz für diesen Chat aufheben oder wieder einschalten (nur am Rechner selbst, siehe _REMOTE_WRITE)."""
    c = _chat(cid)
    if agentmod.active_run(cid):
        raise ApiError(tr("In diesem Chat läuft gerade eine Antwort. Bitte zuerst stoppen."), 409)
    lifted = bool(h.json_body().get("lifted"))
    netguard.lift(c, lifted)
    store.audit("private_lifted" if lifted else "private_restored", chat=cid)
    h.send_json({"ok": True})


@route("GET", r"/api/chats/(\w+)/img/([\w.]+)")
def r_chat_img(h, cid, name):
    p = store.image_path(cid, name)
    if not p:
        raise ApiError(tr("Bild nicht gefunden"), 404)
    with open(p, "rb") as f:
        h.send_bytes(f.read(), {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp", "gif": "image/gif"}[name.rsplit(".", 1)[1]])


@route("GET", r"/api/chats/(\w+)/media/([\w.]+)")
def r_chat_media(h, cid, name):
    p = store.media_path(cid, name)
    if not p:
        raise ApiError(tr("Datei nicht gefunden"), 404)
    ext = name.rsplit(".", 1)[1]
    images = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp", "gif": "image/gif"}
    with open(p, "rb") as f:
        body = f.read()
    if ext in images:
        h.send_bytes(body, images[ext])
        return
    fn = re.sub(r"[^\w .()-]", "_", h.query.get("n", "") or name)[:100] or name      # Anzeigename, keine Steuerzeichen
    if not fn.lower().endswith("." + ext):
        fn += "." + ext
    h.send_bytes(body, "application/octet-stream", headers={"Content-Disposition": "attachment; filename=\"%s\"; filename*=UTF-8''%s"
                                       % (fn.encode("ascii", "replace").decode().replace("?", "_"), urllib.parse.quote(fn))})


@route("GET", r"/api/chats/(\w+)/context")
def r_chat_context(h, cid):
    c = _chat(cid)
    ag = next((a for a in store.get()["agents"] if a["id"] == c["agent_id"]), None)
    if not ag:
        raise ApiError(tr("Der Agent dieses Chats existiert nicht mehr"), 404)
    h.send_json(agentmod.context_info(c, ag))


@route("PUT", r"/api/chats/(\w+)")
def r_chat_put(h, cid):
    c = _chat(cid)
    run = agentmod.active_run(cid)
    if run is not None and getattr(run, "chat", None) is not None:
        c = run.chat          # läuft gerade eine Antwort, gilt der Stand des Laufs (sonst überschreibt dessen nächstes Speichern den Titel)
    c["title"] = str(h.json_body().get("title", c["title"])).strip()[:80] or c["title"]
    store.chat_save(c)
    h.send_json({"ok": True})


@route("DELETE", r"/api/chats/(\w+)")
def r_chat_del(h, cid):
    if agentmod.active_run(cid):
        raise ApiError(tr("In diesem Chat läuft gerade eine Antwort. Bitte zuerst stoppen."), 409)      # sonst legt der Lauf den Chat beim Speichern neu an
    _delete_chat(cid)
    h.send_json({"ok": True})


def _delete_chat(cid: str) -> None:
    groups.delete_chat(cid)
    backups.delete_chat(cid)


def _chat_ids(h) -> list:
    ids = [str(i) for i in h.json_body().get("ids") or []][:2000]
    chats = [_chat(i) for i in ids]        # erst alle prüfen, dann ändern
    if any(agentmod.active_run(i) for i in ids):
        raise ApiError(tr("In einem dieser Chats läuft gerade eine Antwort. Bitte zuerst stoppen."), 409)
    return chats


@route("POST", "/api/chats/delete")
def r_chats_delete(h):
    chats = _chat_ids(h)
    for c in chats:
        _delete_chat(c["id"])
    h.send_json({"ok": True, "count": len(chats)})


@route("POST", "/api/chats/move")
def r_chats_move(h):
    chats = _chat_ids(h)
    gid = str(h.json_body().get("group") or "")
    try:
        if any(groups.project_of(c) for c in chats):
            raise ValueError(tr("Der Projektchat bleibt in seinem Projekt."))
        for c in chats:
            groups.move(c, gid)
    except ValueError as e:
        raise ApiError(str(e))
    h.send_json({"ok": True, "count": len(chats)})


# ---------------------------------------------------------------- Ordner und Projekte

@route("GET", r"/api/groups/(\w+)/knowledge")
def r_group_knowledge(h, gid):
    g = groups.get(gid)
    if not g or g["kind"] != "project":
        raise ApiError(tr("Ordner oder Projekt nicht gefunden."), 404)
    h.send_json({"chats": [{"id": c["id"], "title": c.get("title", ""), "brief": groups.brief_of(c),
                            "done": (c.get("brief") or {}).get("count") == len(c["messages"])} for c in groups.members(g)]})


@route("POST", "/api/pick-folder")
def r_pick_folder(h):
    """Ordnerauswahl des Systems für den Arbeitsordner eines Projekts. Nur lokal."""
    h.send_json({"path": _pick(h, "askdirectory", tr("Arbeitsordner auswählen")) or ""})


@route("POST", "/api/groups")
def r_group_new(h):
    d = h.json_body()
    kind = str(d.get("kind", ""))
    if kind == "project" and not h.loopback:       # ein Arbeitsordner gibt Dateizugriff: nur am Rechner selbst
        raise ApiError(tr("Projekte lassen sich nur am Rechner selbst anlegen."), 403)
    chats = _chat_ids(h)
    try:
        if any(groups.project_of(c) for c in chats):
            raise ValueError(tr("Der Projektchat bleibt in seinem Projekt."))
        g = groups.create(kind, d.get("name", ""), d.get("workspace", "") if h.loopback else "", str(d.get("agent_id", "")))
        for c in chats:
            groups.move(c, g["id"])
    except ValueError as e:
        raise ApiError(str(e))
    h.send_json(g)


@route("PUT", r"/api/groups/(\w+)")
def r_group_put(h, gid):
    try:
        groups.rename(gid, h.json_body().get("name", ""))
    except ValueError as e:
        raise ApiError(str(e))
    h.send_json({"ok": True})


@route("DELETE", r"/api/groups/(\w+)")
def r_group_del(h, gid):
    g = groups.get(gid)
    if not g:
        raise ApiError(tr("Ordner oder Projekt nicht gefunden."), 404)
    if g.get("chat") and agentmod.active_run(g["chat"]):
        raise ApiError(tr("In diesem Chat läuft gerade eine Antwort. Bitte zuerst stoppen."), 409)
    groups.dissolve(gid)
    h.send_json({"ok": True})


@route("POST", r"/api/chats/(\w+)/undo")
def r_chat_undo(h, cid):
    """„Rückgängig“: eine von einem Agenten geänderte Datei wiederherstellen (nur am Rechner selbst, siehe _REMOTE_WRITE)."""
    if agentmod.active_run(cid):
        raise ApiError(tr("In diesem Chat läuft gerade eine Antwort. Bitte zuerst stoppen."), 409)
    d = h.json_body()
    try:
        path = backups.restore(cid, str(d.get("id", "")), bool(d.get("force")))
    except backups.Changed as e:
        h.send_json({"changed": True, "message": str(e)})
        return
    except (ValueError, OSError) as e:
        raise ApiError(str(e), 400)
    store.audit("undo", chat=cid, file=path)
    h.send_json({"ok": True, "path": path})


_PICK_SCRIPT = """import json, sys, tkinter
from tkinter import filedialog
r = tkinter.Tk()
r.withdraw()
try:
    r.attributes("-topmost", True)
except tkinter.TclError:
    pass
print(json.dumps(getattr(filedialog, sys.argv[1])(title=json.loads(sys.argv[2]), parent=r)))
"""


def _pick(h, dialog: str, title: str):
    """Auswahlfenster des Systems in einem eigenen Prozess (tkinter verträgt keine Threads). Nur am Rechner selbst."""
    if not h.loopback:
        raise ApiError(tr("Das Auswahlfenster gibt es nur am Rechner selbst."), 403)
    if not _PICK_LOCK.acquire(blocking=False):
        raise ApiError(tr("Das Auswahlfenster ist schon geöffnet."), 409)
    try:
        r = subprocess.run([sys.executable, "-I", "-c", _PICK_SCRIPT, dialog, json.dumps(title)], capture_output=True, text=True,
                           timeout=600, **plat.popen_kwargs())
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        raise ApiError(tr("Das Auswahlfenster ist auf diesem System nicht verfügbar."), 501) from None
    finally:
        _PICK_LOCK.release()


_PICKED: set = set()          # Pfade, die der Nutzer selbst im Auswahlfenster gewählt hat (nur diese dürfen freigegeben werden)
_PICK_LOCK = threading.Lock()


@route("POST", "/api/pick-files")
def r_pick_files(h):
    """Öffnet das Dateiauswahlfenster des Systems auf diesem Rechner. Nur lokal. Es wird nichts kopiert, nur der Pfad gemerkt."""
    out = []
    for p in list(_pick(h, "askopenfilenames", tr("Datei für den Agenten auswählen")) or [])[:20]:
        rp = os.path.realpath(p)
        if os.path.isfile(rp):
            _PICKED.add(os.path.normcase(rp))
            out.append({"path": rp, "name": os.path.basename(rp), "size": os.path.getsize(rp)})
    h.send_json({"files": out})


def _attach_paths(h, ag, paths, images, files):
    """Gewählte Dateien freigeben (genau diese Datei, keine Kopie) und Text bzw. Bild für die Nachricht vorbereiten."""
    if not paths:
        return ag
    if not h.loopback:
        raise ApiError(tr("Dateien per Pfad gehen nur am Rechner selbst."), 403)
    new_roots = []
    for p in paths[:20]:
        rp = os.path.realpath(str(p))
        if os.path.normcase(rp) not in _PICKED or not os.path.isfile(rp):
            raise ApiError(tr("Diese Datei wurde nicht über das Auswahlfenster gewählt."), 403)
        if tools._inside(rp, os.path.realpath(store.APPDIR)):
            raise ApiError(tr("Dateien aus dem Datenordner von Lacuna Agent sind gesperrt."), 403)
        ext = os.path.splitext(rp)[1].lower()
        roots = [os.path.realpath(x) for x in [ag.get("workspace") or os.path.join(plat.user_dir(), "Arbeitsordner")] + [notebooks.clean_path(d) for d in ag.get("extra_dirs") or []] if x]
        if not any(tools._inside(rp, r) for r in roots) and rp not in new_roots:
            new_roots.append(rp)
        name = os.path.basename(rp)
        if ext in docs.IMAGE_EXT and os.path.getsize(rp) <= store.MAX_IMAGE_BYTES:
            with open(rp, "rb") as f:
                images.append("data:image/%s;base64,%s" % (docs.IMAGE_EXT[ext], base64.b64encode(f.read()).decode()))
            continue
        text, note = docs.extract(rp)
        files.append({"name": name, "path": rp,
                      "text": text if text is not None else tr("[Inhalt nicht eingelesen: {0}]", note)})
    if new_roots:
        def fn(c):
            a = next(x for x in c["agents"] if x["id"] == ag["id"])
            a["extra_dirs"] = list(a.get("extra_dirs") or []) + [r for r in new_roots if r not in (a.get("extra_dirs") or [])]
        store.update(fn)
        store.audit("file_shared", agent=ag["name"], files=len(new_roots))
        ag = next(a for a in store.get()["agents"] if a["id"] == ag["id"])
    return ag


@route("POST", r"/api/chats/(\w+)/send")
def r_chat_send(h, cid):
    c = _chat(cid)
    body = h.json_body()
    text = str(body.get("text", "")).strip()
    images = [str(u) for u in body.get("images") or [] if isinstance(u, str)]
    files = [{"name": str(f.get("name", "")), "text": str(f.get("text", ""))}
             for f in body.get("files") or [] if isinstance(f, dict)]
    paths = [str(p) for p in body.get("paths") or [] if isinstance(p, str)]
    if not text and not images and not files and not paths:
        raise ApiError(tr("Leere Nachricht"))
    text = text or tr("Siehe Anhang.")
    ag = next((a for a in store.get()["agents"] if a["id"] == c["agent_id"]), None)
    if not ag:
        raise ApiError(tr("Der Agent dieses Chats existiert nicht mehr"))
    ag = _attach_paths(h, ag, paths, images, files)
    try:
        run = agentmod.start(c, ag, text, remote=not h.loopback, images=images, files=files)
    except RuntimeError as e:
        raise ApiError(str(e), 409)
    except ValueError as e:
        raise ApiError(str(e))
    if not h.loopback:
        store.audit("remote_send", chat=cid, agent=ag["name"], client=h.client_address[0], text=text[:200])
    h.send_json({"run_id": run.id})


@route("GET", r"/api/runs/(\w+)/events")
def r_run_events(h, rid):
    run = agentmod.RUNS.get(rid)
    if not run:
        raise ApiError(tr("Lauf nicht gefunden"), 404)
    h.send_response(200)
    h.send_header("Content-Type", "text/event-stream")
    h.send_header("Cache-Control", "no-store")
    h.send_header("X-Accel-Buffering", "no")
    h.end_headers()
    i = int(h.query.get("from") or 0)
    try:
        while True:
            evs, done = run.wait(i)
            if evs:      # alles Wartende in einem Paket: Bei langen Antworten sind das Tausende kleiner Ereignisse
                h.wfile.write("".join("data: %s\n\n" % json.dumps(e, ensure_ascii=False) for e in evs).encode("utf-8", "replace"))
            i += len(evs)
            if not evs:
                if done:
                    break
                h.wfile.write(b": ping\n\n")
            h.wfile.flush()
    except (BrokenPipeError, ConnectionResetError, OSError):
        pass


@route("POST", r"/api/runs/(\w+)/approve")
def r_run_approve(h, rid):
    d = h.json_body()
    if not agentmod.approve(rid, str(d.get("call_id", "")), bool(d.get("allow")), bool(d.get("always"))):
        raise ApiError(tr("Keine offene Freigabe"), 404)
    h.send_json({"ok": True})


@route("POST", r"/api/runs/(\w+)/stop")
def r_run_stop(h, rid):
    run = agentmod.RUNS.get(rid)
    if run:
        run.stop.set()
    h.send_json({"ok": True})


@route("POST", r"/api/runs/(\w+)/answer")
def r_run_answer(h, rid):
    if not agentmod.answer_now(rid):
        raise ApiError(tr("Der Agent arbeitet nicht mehr."), 404)
    h.send_json({"ok": True})
