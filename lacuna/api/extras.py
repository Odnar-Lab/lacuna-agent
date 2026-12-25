"""Websuche und Skills."""

from .. import skills, store, websearch
from ..i18n import tr
from .base import ApiError, route

# ---------------------------------------------------------------- Websuche

@route("PUT", "/api/websearch")
def r_ws_put(h):
    d = h.json_body()

    sealed = store.seal(str(d["api_key"]).strip()) if d.get("api_key") else ""

    def fn(c):
        w = c["websearch"]
        if d.get("provider") in websearch.PROVIDERS:
            w["provider"] = d["provider"]
        for k in ("searxng_url", "google_cx"):
            if k in d:
                w[k] = str(d[k]).strip()
        if sealed:
            w["api_key"] = sealed
        if d.get("clear_key"):
            w["api_key"] = ""
        if "max_results" in d:
            w["max_results"] = min(15, max(1, int(d["max_results"])))
        if "fetch_chars" in d:
            w["fetch_chars"] = min(50000, max(1000, int(d["fetch_chars"])))
        if "add_date" in d:
            w["add_date"] = bool(d["add_date"])
        if "blocklist" in d:
            bl = d["blocklist"]
            w["blocklist"] = [x.strip() for x in (bl.splitlines() if isinstance(bl, str) else bl) if x.strip()]
    store.update(fn)
    h.send_json({"ok": True})


@route("POST", "/api/websearch/test")
def r_ws_test(h):
    q = str(h.json_body().get("query") or tr("Wetter morgen"))
    try:
        h.send_json({"ok": True, "text": websearch.search(q)})
    except Exception as e:      # noqa: BLE001
        h.send_json({"ok": False, "text": str(e)})


# ---------------------------------------------------------------- Fähigkeiten

@route("GET", "/api/skills")
def r_skills(h):
    h.send_json({"skills": skills.list_skills()})


@route("GET", r"/api/skills/([a-z0-9-]+)")
def r_skill_get(h, slug):
    s = skills.get(slug)
    if not s:
        raise ApiError(tr("Skill nicht gefunden"), 404)
    h.send_json(s)


@route("POST", "/api/skills")
def r_skill_save(h):
    d = h.json_body()
    try:
        h.send_json(skills.save(d.get("name", ""), d.get("description", ""), d.get("body", ""), d.get("slug", "")))
    except ValueError as e:
        raise ApiError(str(e))


@route("DELETE", r"/api/skills/([a-z0-9-]+)")
def r_skill_del(h, slug):
    skills.delete(slug)
    h.send_json({"ok": True})


@route("POST", "/api/skills/import")
def r_skill_import(h):
    s = skills.parse(str(h.json_body().get("text", "")))
    if not s["name"]:
        raise ApiError(tr("In der Datei fehlt der Kopf mit „name:“"))
    try:
        h.send_json(skills.save(s["name"], s["description"], s["body"]))
    except ValueError as e:
        raise ApiError(str(e))


@route("GET", r"/api/skills/([a-z0-9-]+)/export")
def r_skill_export(h, slug):
    s = skills.get(slug)
    if not s:
        raise ApiError(tr("Skill nicht gefunden"), 404)
    h.send_bytes(skills.render(s["name"], s["description"], s["body"]).encode("utf-8"), "text/markdown; charset=utf-8",
                 200, {"Content-Disposition": 'attachment; filename="%s-SKILL.md"' % slug})
