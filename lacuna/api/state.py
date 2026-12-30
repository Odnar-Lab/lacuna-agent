"""Zustand, Hardware und Lebenszeichen der Oberfläche."""

import time

from .. import __version__, hw, i18n, llama, plat, sandbox, skills, store, tools, updates, websearch
from ..i18n import tr
from .base import _HEARTBEAT, WINDOW_GONE, route

PERM_CLASSES = [
    {"id": 1, "name": "Nur lesen", "text": "Darf lesen, suchen und recherchieren. Kann nichts ändern oder ausführen."},  # i18n
    {"id": 2, "name": "Mit Rückfrage", "text": "Darf alles, aber jede Änderung und jeder Befehl braucht deine Freigabe."},  # i18n
    {"id": 3, "name": "Selbstständig", "text": "Arbeitet ohne Rückfrage. Gefährliche Befehle, Systempfade und Schreiben außerhalb der Ordner fragen trotzdem nach."},  # i18n
]
PRESETS = [
    {"name": "OpenAI", "base_url": "https://api.openai.com/v1", "keys_url": "https://platform.openai.com/api-keys",
     "hint": "ChatGPT-Abos enthalten keinen API-Zugang. Der API-Zugang wird getrennt nach Verbrauch abgerechnet."},  # i18n
    {"name": "Anthropic (Claude)", "base_url": "https://api.anthropic.com/v1", "keys_url": "https://console.anthropic.com/settings/keys",
     "hint": "Gebraucht wird ein API-Schlüssel (beginnt mit sk-ant-). Ein Claude-Abo (Pro oder Max) enthält keinen API-Zugang."},  # i18n
    {"name": "Google Gemini", "base_url": "https://generativelanguage.googleapis.com/v1beta/openai", "keys_url": "https://aistudio.google.com/apikey",
     "hint": "Es gibt eine kostenlose Stufe mit Begrenzungen. Dort können Eingaben zur Verbesserung der Dienste verwendet werden."},  # i18n
    {"name": "OpenRouter", "base_url": "https://openrouter.ai/api/v1", "keys_url": "https://openrouter.ai/keys",
     "hint": "Ein Schlüssel für viele Modelle verschiedener Hersteller. Du lädst Guthaben auf und kannst es begrenzen."},  # i18n
    {"name": "Mistral", "base_url": "https://api.mistral.ai/v1", "keys_url": "https://console.mistral.ai/api-keys", "hint": ""},
    {"name": "Groq", "base_url": "https://api.groq.com/openai/v1", "keys_url": "https://console.groq.com/keys", "hint": "Sehr schnell, mit Begrenzungen in der kostenlosen Stufe."},  # i18n
    {"name": "DeepSeek", "base_url": "https://api.deepseek.com/v1", "keys_url": "https://platform.deepseek.com/api_keys", "hint": ""},
    {"name": "LM Studio (lokal)", "base_url": "http://127.0.0.1:1234/v1", "local": True},
    {"name": "Ollama (lokal)", "base_url": "http://127.0.0.1:11434/v1", "local": True},
]


# ---------------------------------------------------------------- Zustand



@route("GET", "/api/ping")
def r_ping(h):
    if h.loopback and h.query.get("ui"):
        gone = h.query["ui"] == "0"          # „0“ beim Schließen. Es könnte ein Neuladen sein, deshalb noch 5 s Frist.
        _HEARTBEAT[0] = time.time() - (WINDOW_GONE - 5 if gone else 0)      # sonst meldet sich die Oberfläche regelmäßig
    h.send_json({"ok": True, "version": __version__})


def _perm_classes() -> list:
    """Rechteklassen in der aktiven Sprache (erst beim Senden übersetzt, die Tabelle bleibt deutsch)."""
    return [dict(p, name=tr(p["name"]), text=tr(p["text"])) for p in PERM_CLASSES]


def _presets() -> list:
    """Anbieter-Vorlagen in der aktiven Sprache."""
    return [dict(p, hint=tr(p["hint"])) if p.get("hint") else dict(p) for p in PRESETS]


@route("GET", "/api/state")
def r_state(h):
    cfg = store.get()
    pub = store.public(cfg)
    if not h.loopback:
        pub["remote"]["token"] = ""
    h.send_json({"version": __version__, "lang": i18n.lang(), "config": pub, "hw": {"os": plat.NAME},      # die Karten und Kerne holt die Seite Modelle über /api/hw: Die Abfrage dauert bis zu Sekunden
                 "llama": llama.MANAGER.status(), "tools": tools.catalog(), "perm_classes": _perm_classes(), "sandbox": dict(zip(("ok", "reason"), sandbox.status()), net=sandbox.net_status()[0], net_reason=sandbox.net_status()[1]),
                 "presets": _presets(), "websearch_providers": websearch.providers(),
                 "skills": skills.list_skills(),
                 "local": h.loopback, "os": plat.NAME, "datadir": store.APPDIR if h.loopback else "",
                 "update": updates.state() if h.loopback else {}})


@route("GET", "/api/hw")
def r_hw(h):
    h.send_json(hw.snapshot())
