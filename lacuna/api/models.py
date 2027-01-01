"""Anbieter, lokale Modelle und Downloads."""

import json
import os
import re
import urllib.error
import urllib.request

from .. import agent as agentmod, download, hw, llama, optimize, recommend, store, vision
from ..i18n import tr
from .base import ApiError, route

# ---------------------------------------------------------------- Anbieter

@route("POST", "/api/providers")
def r_prov_new(h):
    d = h.json_body()
    if not str(d.get("base_url", "")).startswith(("http://", "https://")):
        raise ApiError(tr("Die Adresse muss mit http:// oder https:// beginnen"))
    p = {"id": store.new_id(), "name": str(d.get("name") or tr("Online-Anbieter")).strip(), "type": "openai",
         "base_url": d["base_url"].strip().rstrip("/"), "api_key": store.seal(str(d.get("api_key", "")).strip()),
         "models": []}
    store.update(lambda c: c["providers"].append(p))
    h.send_json({"id": p["id"]})


@route("PUT", r"/api/providers/(\w+)")
def r_prov_put(h, pid):
    d = h.json_body()
    sealed = store.seal(str(d["api_key"]).strip()) if d.get("api_key") else ""

    def fn(c):
        p = next((x for x in c["providers"] if x["id"] == pid), None)
        if not p or p["type"] == "llama":
            raise ApiError(tr("Anbieter nicht gefunden"), 404)
        if "name" in d:
            p["name"] = str(d["name"]).strip() or p["name"]
        if "base_url" in d:
            p["base_url"] = str(d["base_url"]).strip().rstrip("/")
        if sealed:
            p["api_key"] = sealed
        if d.get("clear_key"):
            p["api_key"] = ""
    store.update(fn)
    h.send_json({"ok": True})


@route("DELETE", r"/api/providers/(\w+)")
def r_prov_del(h, pid):
    def fn(c):
        if pid == "lokal":
            raise ApiError(tr("Der lokale Anbieter kann nicht gelöscht werden"))
        c["providers"] = [p for p in c["providers"] if p["id"] != pid]
    store.update(fn)
    h.send_json({"ok": True})


@route("POST", r"/api/providers/(\w+)/models")
def r_prov_models(h, pid):
    prov = next((p for p in store.get()["providers"] if p["id"] == pid and p["type"] != "llama"), None)
    if not prov:
        raise ApiError(tr("Anbieter nicht gefunden"), 404)
    key = store.unseal(prov["api_key"])
    req = urllib.request.Request(prov["base_url"] + "/models", headers=agentmod.auth_headers(prov["base_url"], key, models=True))
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        hint = ""
        if e.code in (401, 403):
            hint = tr(" Tipp: Der Schlüssel wurde abgelehnt. Bei Anthropic wird ein API-Schlüssel (beginnt mit sk-ant-) aus der Entwicklerkonsole gebraucht. Ein Claude-Abo (Pro oder Max) enthält keinen API-Zugang.")
        raise ApiError(tr("Der Anbieter meldet Fehler {0}: {1}{2}", e.code, e.read().decode("utf-8", "replace")[:300], hint))
    except (OSError, ValueError) as e:
        raise ApiError(tr("Anbieter nicht erreichbar: {0}", e))
    items = data.get("data", data.get("models", [])) if isinstance(data, dict) else data
    ids = sorted({str(m.get("id") or m.get("name", "")).removeprefix("models/") for m in items if isinstance(m, dict)} - {""})

    def fn(c):
        for p in c["providers"]:
            if p["id"] == pid:
                p["models"] = ids
    store.update(fn)
    h.send_json({"models": ids})


def _local_models():
    out = []
    snap = hw.snapshot()
    for m in llama.scan_models():
        prof = llama.profile_for(m)
        try:
            est = recommend.rate_local(m, snap)
        except Exception:
            est = {"fit": "", "tps": 0.0}
        out.append(dict(m, profile=prof, est_fit=est["fit"], est_tps=est["tps"],
                        optimized=prof.pop("optimized", None) or
                        store.get()["llama"]["profiles"].get(m["id"], {}).get("optimized")))
    return out

# ---------------------------------------------------------------- Lokale Modelle

@route("GET", "/api/local/models")
def r_local_models(h):
    h.send_json({"models": _local_models(), "dirs": llama.model_dirs(), "download_dir": llama.download_dir(),
                 "devices": llama.devices_cached(),
                 "status": llama.MANAGER.view(),
                 "disk": {"models": hw.disk_free(llama.download_dir()), "app": hw.disk_free(store.APPDIR),
                          "app_dir": store.APPDIR}})


@route("PUT", "/api/local/profile")
def r_local_profile(h):
    d = h.json_body()
    model = llama.find_model(d.get("model", ""))
    if not model:
        raise ApiError(tr("Modell nicht gefunden"), 404)
    p = llama.profile_for(model)
    for k in llama.PROFILE_KEYS:
        if k in d.get("profile", {}):
            p[k] = d["profile"][k]
    for k in ("ctx", "ngl", "ncmoe", "threads", "np", "mtp_n", "batch", "ubatch", "threads_batch"):
        p[k] = max(0, int(p[k]))
    p["ctx"] = max(512, p["ctx"])
    p["threads"], p["np"] = max(1, p["threads"]), max(1, p["np"])
    known = [x["id"] for x in llama.devices()]
    p["device"] = ",".join(x for x in str(p.get("device") or "").split(",") if x in known)
    for k in ("flash", "mtp", "mmproj", "pin"):
        p[k] = bool(p[k])
    if p["kv"] not in ("f16", "q8_0", "q4_0"):
        p["kv"] = "f16"
    p["temp"] = None if p["temp"] in (None, "") else float(p["temp"])
    p["extra"] = str(p.get("extra") or "")
    llama.save_profile(model["id"], p)
    h.send_json({"ok": True})


@route("PUT", "/api/local/settings")
def r_local_settings(h):
    d = h.json_body()

    def fn(c):
        L = c["llama"]
        if "server_exe" in d:
            L["server_exe"] = str(d["server_exe"]).strip()
        if "models_dirs" in d:
            L["models_dirs"] = [str(x).strip() for x in d["models_dirs"] if str(x).strip()]
        if "download_dir" in d:
            L["download_dir"] = str(d["download_dir"]).strip()
        if "port" in d:
            L["port"] = min(65535, max(1024, int(d["port"])))
            if L["port"] == int(c.get("ui_port") or 0):
                raise ApiError(tr("Dieser Port wird schon von der Oberfläche von Lacuna Agent benutzt."))
        if "idle_seconds" in d:
            L["idle_seconds"] = max(0, int(d["idle_seconds"]))
        if "preload_model" in d:
            mid = str(d["preload_model"] or "")
            if mid and not llama.find_model(mid):
                raise ApiError(tr("Modell nicht gefunden: {0}", mid))
            L["preload_model"] = mid
    store.update(fn)
    h.send_json({"ok": True})


@route("POST", "/api/local/start")
def r_local_start(h):
    d = h.json_body()
    try:
        llama.MANAGER.start(d.get("model", ""))
    except RuntimeError as e:
        raise ApiError(str(e))
    h.send_json(llama.MANAGER.status())


@route("POST", "/api/local/delete")
def r_local_delete(h):
    """Modell endgültig löschen. Nur am Rechner selbst, nach Bestätigung in der Oberfläche."""
    mid = str(h.json_body().get("model", ""))
    try:
        r = llama.delete_model(mid)
    except RuntimeError as e:
        raise ApiError(str(e))
    except OSError as e:
        raise ApiError(tr("Löschen nicht möglich: {0}", e))
    store.audit("model_deleted", model=os.path.basename(mid), files=r["removed"], bytes=r["freed"])
    h.send_json(r)


@route("POST", "/api/local/stop")
def r_local_stop(h):
    llama.MANAGER.stop()
    h.send_json(llama.MANAGER.status())


@route("GET", "/api/local/status")
def r_local_status(h):
    h.send_json(llama.MANAGER.view())


@route("GET", "/api/local/log")
def r_local_log(h):
    h.send_json({"log": llama.MANAGER.log_tail(60)})


@route("POST", "/api/optimize/start")
def r_opt_start(h):
    d = h.json_body()
    try:
        optimize.OPTIMIZER.start(d.get("model", ""), int(d.get("ctx") or 0),
                                 int(d.get("reserve_mb") or 900), bool(d.get("try_mtp")))
    except RuntimeError as e:
        raise ApiError(str(e))
    h.send_json(optimize.OPTIMIZER.status())


@route("GET", "/api/optimize/status")
def r_opt_status(h):
    h.send_json(optimize.OPTIMIZER.status())


@route("POST", "/api/optimize/cancel")
def r_opt_cancel(h):
    optimize.OPTIMIZER.stop()
    h.send_json({"ok": True})


# ---------------------------------------------------------------- Downloads

def _net(fn, *a):
    try:
        return fn(*a)
    except ValueError as e:
        raise ApiError(str(e))
    except urllib.error.HTTPError as e:
        raise ApiError(tr("Der Server meldet Fehler {0}", e.code))
    except OSError as e:
        raise ApiError(tr("Keine Verbindung: {0}", e))


@route("GET", "/api/local/mmproj")
def r_mmproj(h):
    h.send_json(vision.check(h.query.get("model", "")))


@route("POST", "/api/local/mmproj/get")
def r_mmproj_get(h):
    h.send_json({"job": _net(vision.fetch, h.json_body().get("model", ""))})


@route("GET", "/api/hf/search")
def r_hf_search(h):
    h.send_json({"results": _net(download.hf_search, h.query.get("q", ""))})


@route("GET", "/api/hf/files")
def r_hf_files(h):
    files = _net(download.hf_files, h.query.get("repo", ""))
    snap = hw.snapshot()
    shard = re.compile(r"-\d{5}-of-\d{5}(?=\.gguf$)", re.I)
    groups = {}
    for f in files:
        groups[shard.sub("", f["file"])] = groups.get(shard.sub("", f["file"]), 0) + int(f.get("size") or 0)
    for f in files:
        if f.get("mmproj") or f["file"].lower().startswith("ple-"):
            continue
        total = groups[shard.sub("", f["file"])]
        try:
            f.update(total=total, **recommend.rate_file(f["file"], total, snap))
        except Exception:
            pass
    h.send_json({"files": files})


@route("POST", "/api/hf/download")
def r_hf_dl(h):
    d = h.json_body()
    h.send_json({"job": _net(download.hf_download, d.get("repo", ""), d.get("file", ""))})


@route("GET", "/api/recommend")
def r_recommend(h):
    cands = recommend.current(download.hf_trending)
    profiles = store.get()["llama"]["profiles"]
    mine = [dict(m, measured=((profiles.get(m["id"]) or {}).get("optimized") or {}).get("gen")) for m in llama.scan_models()]
    h.send_json(dict(recommend.recommend(hw.snapshot(), cands, mine), live=all(c.get("live", True) for c in cands)))


@route("POST", "/api/recommend/get")
def r_recommend_get(h):
    """Lädt das empfohlene Modell (beste passende Quantisierung, bei Bildmodellen samt mmproj) und bei Bedarf llama.cpp."""
    repo = str(h.json_body().get("repo", ""))
    pool = (recommend._cache["items"] or []) + recommend.CATALOG
    entry = next((e for e in pool if e["repo"] == repo), None)
    if not entry:
        raise ApiError(tr("Unbekanntes Modell. Bitte die Seite neu laden."))
    snap = hw.snapshot()
    rated = recommend.rate(entry, snap)
    b = recommend.budgets(snap)
    if rated["fit"] == "zu_gross":
        raise ApiError(tr("Dieses Modell ist zu groß für diesen Rechner."))
    # Dieselbe Grenze wie bei der Bewertung: Passt es ganz auf die Grafikkarte, zählt nur deren Speicher.
    # Sonst läuft es ohnehin teilweise im Arbeitsspeicher (Grafikkarte plus RAM), dann lieber Q4 statt Q5 (schneller).
    fast = rated["fit"] == "gut"
    budget = (b["gpu"] if fast else max(b["mix"], b["cpu"])) - recommend.CONTEXT_RESERVE
    files = _net(download.hf_files, repo)
    f, mm = recommend.pick_quant(files, budget, None if fast else recommend.QUANT_ORDER[1:])
    if not f:
        raise ApiError(tr("In diesem Repository wurde keine passende Datei gefunden."))
    jobs = []
    if not llama.find_exe():
        jobs.append(download.llama_install("auto"))
    jobs.append(_net(download.hf_download, repo, f["file"]))
    if entry["vision"] and mm:
        jobs.append(_net(download.hf_download, repo, mm["file"]))
    h.send_json({"jobs": jobs, "file": f["file"], "size": f["size"]})


@route("POST", "/api/llama/install")
def r_llama_install(h):
    h.send_json({"job": download.llama_install(h.json_body().get("backend", "auto"))})


@route("GET", "/api/jobs")
def r_jobs(h):
    h.send_json({"jobs": download.public_jobs()})


@route("POST", r"/api/jobs/(\w+)/remove")
def r_job_remove(h, jid):
    download.remove("" if jid == "all" else jid)
    h.send_json({"ok": True})


@route("POST", r"/api/jobs/(\w+)/cancel")
def r_job_cancel(h, jid):
    download.cancel(jid)
    h.send_json({"ok": True})
