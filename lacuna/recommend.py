"""Modell-Empfehlungen passend zur Hardware (nur Standardbibliothek).

Die Kandidaten kommen aus den aktuell beliebten GGUF-Modellen auf Hugging Face (nur bekannte Anbieter, nur Anweisungs-
und Chat-Modelle). Ist Hugging Face nicht erreichbar, dient eine kleine feste Liste als Ersatz. Die Größen sind Näherungswerte
für Q4_K_M; die genaue Datei wird erst beim Herunterladen anhand der echten Dateigrößen gewählt (pick_quant).
Modelle, die nicht besser sind als bereits installierte, die gut passen, werden nicht empfohlen.
Es wird nichts ohne Klick heruntergeladen.
"""
import math
import re
import threading

from .i18n import lang, tr

GB = 1024 ** 3

# kind: "dense" (alle Parameter bei jedem Token) oder "moe" (nur ein Teil aktiv, läuft auch mit Teilen im RAM gut)
CATALOG = [
    {"repo": "unsloth/Qwen3-0.6B-GGUF", "name": "Qwen3 0.6B", "q4": 0.5, "kind": "dense", "vision": False,
     "text": "Winzig, läuft fast überall. Für kurze, einfache Fragen."},  # i18n
    {"repo": "unsloth/Qwen3-1.7B-GGUF", "name": "Qwen3 1.7B", "q4": 1.2, "kind": "dense", "vision": False,
     "text": "Sehr klein und flott, auch ohne Grafikkarte."},  # i18n
    {"repo": "unsloth/Qwen3-4B-Instruct-2507-GGUF", "name": "Qwen3 4B Instruct", "q4": 2.5, "kind": "dense", "vision": False,
     "text": "Sehr klein und schnell, auch auf schwachen Rechnern. Für einfache Aufgaben."},  # i18n
    {"repo": "unsloth/gemma-3-4b-it-GGUF", "name": "Gemma 3 4B", "q4": 2.5, "kind": "dense", "vision": True,
     "text": "Klein, versteht Bilder."},  # i18n
    {"repo": "unsloth/Qwen3-8B-GGUF", "name": "Qwen3 8B", "q4": 5.0, "kind": "dense", "vision": False,
     "text": "Guter Allrounder für Rechner mit 8 GB Grafikspeicher oder 16 GB RAM."},  # i18n
    {"repo": "unsloth/gemma-3-12b-it-GGUF", "name": "Gemma 3 12B", "q4": 7.3, "kind": "dense", "vision": True,
     "text": "Gute Antworten, versteht Bilder."},  # i18n
    {"repo": "unsloth/Qwen3-14B-GGUF", "name": "Qwen3 14B", "q4": 9.0, "kind": "dense", "vision": False,
     "text": "Deutlich stärker beim Schlussfolgern und bei Werkzeugen."},  # i18n
    {"repo": "unsloth/gpt-oss-20b-GGUF", "name": "gpt-oss 20B", "q4": 11.5, "kind": "moe", "vision": False, "params": 21, "active": 3.6,
     "text": "Mixture-of-Experts: nur ein Teil der Parameter ist aktiv, daher schnell. Gut für Werkzeuge."},  # i18n
    {"repo": "unsloth/Qwen3-30B-A3B-Instruct-2507-GGUF", "name": "Qwen3 30B-A3B", "q4": 18.6, "kind": "moe", "vision": False, "params": 30, "active": 3,
     "text": "Mixture-of-Experts mit sehr guter Qualität."},  # i18n
    {"repo": "unsloth/Qwen3-32B-GGUF", "name": "Qwen3 32B", "q4": 19.8, "kind": "dense", "vision": False,
     "text": "Hohe Qualität, braucht aber viel Grafikspeicher."},  # i18n
]

TRUSTED = {"unsloth", "bartowski", "lmstudio-community", "ggml-org", "qwen", "google", "meta-llama", "mistralai", "microsoft",
           "ibm-granite", "openai", "nvidia", "deepseek-ai"}
# Nur bekannte Modellfamilien der großen Hersteller (keine Community-Finetunes, keine Spezialmodelle)
FAMILIES = ("qwen", "gemma", "llama", "mistral", "ministral", "magistral", "devstral", "phi", "gpt-oss", "granite", "glm", "deepseek",
            "nemotron", "smollm", "minicpm", "olmo", "seed-oss")
_BAD = re.compile(r"(base|lora|embed|rerank|reward|draft|eagle|vocab|tiny|test|uncensored|abliterat|heretic|nsfw|roleplay|erp|"
                  r"coder|med|tune|style|math|guard|safeguard|translate|ocr|asr|tts|speech|audio|mtp|pruned|distill)", re.I)
_cache = {"items": None}                                   # einmal je Programmlauf geholt
_loading = threading.Lock()


def _parse_candidate(m: dict):
    """Aus einem Eintrag der Hugging-Face-Liste einen Katalogeintrag machen oder None."""
    rid = m.get("id", "")
    if "/" not in rid:
        return None
    owner, name = rid.split("/", 1)
    if owner.lower() not in TRUSTED or "gguf" not in name.lower() or _BAD.search(name):
        return None
    if not name.lower().startswith(FAMILIES):
        return None
    clean = re.sub(r"[-_.]?GGUF$", "", name, flags=re.I)
    act = re.search(r"(?<![\w.])A(\d+(?:\.\d+)?)B(?![a-z])", clean)
    tot = re.search(r"(?<![A-Za-z0-9.])E?(\d+(?:\.\d+)?)B(?![a-z])", clean)
    if not tot:
        return None
    params = float(tot.group(1))
    if params < 1 or params > 130:
        return None
    moe = bool(act) or bool(re.search(r"moe", clean, re.I))
    return {"repo": rid, "name": clean.replace("-", " ").replace("_", " "), "q4": round(params * 0.6, 1), "params": params,
            "active": float(act.group(1)) if act else None,
            "kind": "moe" if moe else "dense", "vision": m.get("pipeline_tag") == "image-text-to-text",
            "text": "Aktuell beliebt auf Hugging Face (%s Downloads)." % format(int(m.get("downloads") or 0), ",").replace(",", "."),
            "dl": int(m.get("downloads") or 0), "rank": 0}


def _fallback() -> list:
    return [dict(e, live=False) for e in CATALOG]


def candidates(fetch) -> list:
    """fetch(pipeline_tag) -> Liste von Modellen (Hugging-Face-Antwort). Nach dem ersten erfolgreichen Laden wird nichts
    mehr geholt. Schlägt es fehl, gilt vorerst die feste Liste. Während des Ladens wartet niemand darauf."""
    if _cache["items"] is not None:
        return _cache["items"]
    if not _loading.acquire(blocking=False):
        return _fallback()
    try:
        if _cache["items"] is None:
            items, seen = [], set()
            try:
                for tag in ("text-generation", "image-text-to-text"):
                    for i, m in enumerate(fetch(tag)):
                        c = _parse_candidate(m)
                        key = re.sub(r"[^a-z0-9.]", "", c["name"].lower()) if c else None
                        if c and key not in seen:
                            seen.add(key)
                            c["rank"] = i
                            items.append(c)
            except (OSError, ValueError):
                items = []
            _cache["items"] = items or None          # nur ein Erfolg wird gemerkt
        return _cache["items"] or _fallback()
    finally:
        _loading.release()


def preload(fetch) -> None:
    """Im Hintergrund holen (beim Programmstart und erneut, solange es noch nie geklappt hat)."""
    threading.Thread(target=candidates, args=(fetch,), daemon=True).start()


def current(fetch) -> list:
    """Für die Oberfläche: nie warten. Fehlt die Liste noch, wird nebenher ein neuer Versuch gestartet."""
    if _cache["items"] is not None:
        return _cache["items"]
    preload(fetch)
    return _fallback()


# Reihenfolge: bevorzugte Quantisierungen zuerst (Qualität gegen Größe).
QUANT_ORDER = ["Q5_K_M", "Q4_K_M", "IQ4_XS", "Q4_K_S", "Q4_0", "Q3_K_M", "IQ3_M", "Q3_K_S", "Q2_K"]
CONTEXT_RESERVE = 1.5 * GB      # Platz für Kontext (KV-Cache) und Arbeitsspeicher des Servers


def budgets(hw: dict) -> dict:
    """Wie viel Speicher steht für Modelle zur Verfügung?  gpu = rein auf der Grafikkarte, mix = Grafikkarte plus RAM."""
    gpu = hw.get("gpu")
    ram_total = (hw.get("ram") or {}).get("total") or 0
    if gpu:
        gpu_b = max(0, gpu["total"] * 0.92)
        return {"mode": "gpu", "gpu": gpu_b, "mix": gpu_b + ram_total * 0.5, "cpu": ram_total * 0.55}
    if hw.get("apple"):
        b = ram_total * 0.65         # Apple Silicon: einheitlicher Speicher, ein Teil bleibt dem System
        return {"mode": "apple", "gpu": b, "mix": b, "cpu": b}
    return {"mode": "cpu", "gpu": 0, "mix": ram_total * 0.55, "cpu": ram_total * 0.55}


def rate(entry: dict, hw: dict) -> dict:
    """Passt das Modell? fit: gut / geht / langsam / zu_gross."""
    b = budgets(hw)
    need = entry["q4"] * GB + CONTEXT_RESERVE
    text = entry.get("text", "")
    if entry.get("dl") is not None:
        n = format(int(entry["dl"]), ",")
        text = tr("Aktuell beliebt auf Hugging Face ({0} Downloads).", n.replace(",", ".") if lang() == "de" else n)
    elif text:
        text = tr(text)
    if need <= b["gpu"]:
        fit, why = "gut", tr("Passt komplett in den Grafikspeicher. Das ist die schnellste Variante.")
        if b["mode"] == "apple":
            why = tr("Passt in den gemeinsamen Speicher des Macs.")
    elif entry["kind"] == "moe" and need <= b["mix"]:
        fit, why = "geht", tr("Läuft mit Teilen im Arbeitsspeicher. Bei Mixture-of-Experts bleibt das erstaunlich schnell.")
    elif need <= b["cpu"] and b["mode"] in ("cpu", "gpu"):
        fit, why = "langsam", tr("Läuft nur mit dem Prozessor und dem Arbeitsspeicher. Das geht, aber deutlich langsamer.")
        if b["mode"] == "gpu":
            why = tr("Passt nicht ganz in den Grafikspeicher und läuft zum Teil über den Arbeitsspeicher. Spürbar langsamer.")
        if entry["kind"] == "moe":
            fit, why = "geht", tr("Läuft im Arbeitsspeicher. Bei Mixture-of-Experts bleibt das brauchbar schnell.")
    elif need <= b["mix"]:
        fit, why = "langsam", tr("Passt nur zum Teil in den Grafikspeicher, der Rest läuft über den Arbeitsspeicher. Langsam.")
    else:
        fit, why = "zu_gross", tr("Zu groß für diesen Rechner.")
    tps = speed(entry, hw) if fit != "zu_gross" else 0.0
    if tps:
        why += " " + tr("Geschätzt etwa {0} Token pro Sekunde.", int(round(tps)))
    return dict(entry, text=text, fit=fit, why=why, size=int(entry["q4"] * GB), tps=tps)


# Grobe Geschwindigkeitsschätzung: Pro Token muss der aktive Teil des Modells einmal aus dem Speicher gelesen werden.
# Das begrenzt die Geschwindigkeit (Speicherbandbreite), nicht die Rechenleistung. Es sind Näherungswerte, kein Messwert.
BW_RAM, BW_APPLE = 55.0, 200.0                          # GB/s
BW_UNKNOWN_DESKTOP, BW_UNKNOWN_LAPTOP = 150.0, 120.0    # unbekannte Karte: vorsichtig, lieber zu wenig versprechen
# Speicherbandbreite je Grafikkarte in GB/s (Herstellerangaben, gerundet). Schlüssel: Modellnummer samt Zusatz.
BW_DESKTOP = {
    "5090": 1792, "5080": 960, "5070 ti": 896, "5070": 672, "5060 ti": 448, "5060": 448, "5050": 320,
    "4090": 1008, "4080 super": 736, "4080": 716, "4070 ti super": 672, "4070 ti": 504, "4070 super": 504, "4070": 480,
    "4060 ti": 288, "4060": 272,
    "3090 ti": 1008, "3090": 936, "3080 ti": 912, "3080": 760, "3070 ti": 608, "3070": 448, "3060 ti": 448, "3060": 360, "3050": 224,
    "2080 ti": 616, "2080 super": 496, "2080": 448, "2070 super": 448, "2070": 448, "2060 super": 448, "2060": 336,
    "1660 super": 336, "1660 ti": 288, "1660": 192, "1650": 128, "1080 ti": 484, "1080": 320, "1070": 256, "1060": 192,
    "1050 ti": 112, "1050": 112,
    "9070 xt": 640, "9070": 640, "9060 xt": 320, "7900 xtx": 960, "7900 xt": 800, "7900": 576, "7800 xt": 624, "7700 xt": 432,
    "7600 xt": 288, "7600": 288, "6950 xt": 576, "6900 xt": 512, "6800 xt": 512, "6800": 512, "6750 xt": 432, "6700 xt": 384,
    "6650 xt": 280, "6600 xt": 256, "6600": 224,
    "b580": 456, "b570": 380, "a770": 512, "a750": 512, "a580": 512, "a380": 186,
}
BW_LAPTOP = {
    "5090": 896, "5080": 896, "5070 ti": 672, "5070": 384, "5060": 384, "5050": 384,
    "4090": 576, "4080": 432, "4070": 256, "4060": 256, "4050": 192,
    "3080 ti": 448, "3080": 384, "3070 ti": 256, "3070": 224, "3060": 192, "3050 ti": 192, "3050": 192,
    "2080": 384, "2070": 384, "2060": 264, "1660 ti": 288, "1650": 128, "1060": 192, "1050 ti": 112, "1050": 112,
}
EFFICIENCY = 0.7                # Wie viel der Bandbreite in der Praxis ankommt
TPS_USABLE, TPS_GOOD, TPS_FAST = 3.0, 15.0, 30.0    # ab 3 Token/s mit Wartezeit nutzbar, ab 15 flüssig, ab 30 schnell
GROUPS = ("schnell", "gut", "gruendlich")
PER_GROUP = 3


def params_of(e: dict) -> float:
    return float(e.get("params") or e["q4"] / 0.6)


def active_of(e: dict) -> float:
    """Aktive Parameter je Token (Milliarden): bei dichten Modellen alle, bei Mixture-of-Experts nur ein Teil."""
    if e.get("kind") != "moe":
        return params_of(e)
    return float(e.get("active") or params_of(e) * 0.15)


def card_bandwidth(name: str) -> float:
    """Speicherbandbreite einer Grafikkarte anhand ihres Namens. Unbekannte Karten bekommen einen vorsichtigen Wert."""
    n = re.sub(r"\((?:tm|r)\)", " ", str(name).lower())
    laptop = "laptop" in n or "max-q" in n
    table = BW_LAPTOP if laptop else BW_DESKTOP
    m = re.search(r"\b(?:rtx|gtx|rx|arc)\s*(\d{4}|[ab]\d{3})(?![0-9a-z])(?:\s*(ti super|ti|super|xtx|xt)\b)?", n)
    if m:
        bw = table.get(" ".join(x for x in m.groups() if x)) or table.get(m.group(1))
        if bw:
            return float(bw)
    return BW_UNKNOWN_LAPTOP if laptop else BW_UNKNOWN_DESKTOP


def gpu_bandwidth(gpu: dict) -> float:
    """Bei mehreren Karten bremst die langsamste."""
    return min(card_bandwidth(c.get("name", "")) for c in (gpu or {}).get("cards") or [gpu or {}])


def speed(e: dict, hw: dict) -> float:
    """Geschätzte Token pro Sekunde beim Erzeugen."""
    b = budgets(hw)
    need = e["q4"] * GB + CONTEXT_RESERVE
    on_gpu = min(1.0, b["gpu"] / need) if b["gpu"] else 0.0
    active_gb = active_of(e) * (e["q4"] / params_of(e))          # aktive Parameter in GB (gleiche Quantisierung wie das Modell)
    gpu_bw = BW_APPLE if b["mode"] == "apple" else gpu_bandwidth(hw.get("gpu"))
    if b["mode"] == "apple":
        on_gpu = 1.0
    t = active_gb * (on_gpu / gpu_bw + (1 - on_gpu) / BW_RAM)
    return round(EFFICIENCY / t, 1) if t > 0 else 0.0


def rate_local(m: dict, hw: dict) -> dict:
    """Bewertung eines vorhandenen Modells aus Dateigröße und Aufbau (Experten): {fit, tps}. Nur eine Schätzung."""
    q4 = (m.get("size") or 0) / GB
    if q4 <= 0:
        return {"fit": "", "tps": 0.0}
    e = {"q4": q4, "kind": "moe" if m.get("experts") else "dense"}
    if m.get("experts") and m.get("experts_used"):
        e["active"] = (q4 / 0.6) * min(1.0, m["experts_used"] / m["experts"] + 0.05)
    r = rate(e, hw)
    if r["fit"] == "zu_gross":              # liegt schon auf der Platte: läuft vermutlich über Auslagerung, nur sehr langsam
        return {"fit": "langsam", "tps": speed(e, hw)}
    return {"fit": r["fit"], "tps": r["tps"]}


def rate_file(name: str, total: int, hw: dict) -> dict:
    """Bewertung einer Datei auf Hugging Face (Gesamtgröße aller Teile). Mixture-of-Experts erkennt man am Namen („…-35B-A3B“)."""
    q4 = (total or 0) / GB
    if q4 <= 0:
        return {"fit": "", "tps": 0.0}
    e = {"q4": q4, "kind": "dense"}
    m = re.search(r"(?<![\w.])A(\d+(?:\.\d+)?)B(?![\w])", name, re.I)
    if m:
        e.update(kind="moe", active=float(m.group(1)))
    r = rate(e, hw)
    return {"fit": r["fit"], "tps": r["tps"]}


def quality(e: dict) -> float:
    """Grobes Maß für die Leistungsfähigkeit: dichte Modelle nach Größe, Mixture-of-Experts nach dem geometrischen Mittel aus
    Gesamt- und aktiven Parametern; die Beliebtheit (Downloads) entscheidet nur bei Gleichstand mit."""
    p = params_of(e)
    q = math.sqrt(p * active_of(e)) if e.get("kind") == "moe" else p
    return q * (1 + 0.01 * math.log10((e.get("dl") or 0) + 10))


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9.]", "", s.lower())


def _installed_best(hw: dict, installed: list) -> dict:
    """Größtes bereits installiertes Modell (in GB) und ob eines Bilder versteht."""
    best, vision = 0.0, False
    for m in installed or []:
        size = (m.get("size") or 0) / GB
        best = max(best, size)
        vision = vision or bool(m.get("mmproj"))
    return {"best": best, "vision": vision}


def group_of(tps: float):
    """Tempo-Gruppe zu einer Geschwindigkeit, oder None, wenn es zu zäh wäre."""
    if tps >= TPS_FAST:
        return "schnell"
    if tps >= TPS_GOOD:
        return "gut"
    return "gruendlich" if tps >= TPS_USABLE else None


def family(name: str) -> str:
    m = re.match(r"[a-z]+", name.lower())
    return m.group(0) if m else name.lower()


def version(name: str) -> float:
    """Versionsnummer der Familie („Qwen3.6 35B“ -> 3.6, „gemma 4 26B“ -> 4). Größenangaben zählen nicht."""
    m = re.match(r"[A-Za-z -]*?(\d+(?:\.\d+)?)(?![\d.]*[Bb])", name)
    return float(m.group(1)) if m else 0.0


def model_key(name: str) -> str:
    """Dateiname ohne Endung, Teilnummer und Quantisierung: „Qwen4-35B-A3B-IQ4_XS.gguf“ -> „qwen435ba3b“. Abgewandelte
    Fassungen („…-Uncensored-…“) behalten ihren Zusatz und gelten damit als eigenes Modell."""
    n = re.sub(r"(-\d{5}-of-\d{5})?(\.gguf)?$", "", str(name), flags=re.I)
    return _norm(re.sub(r"[-_. ](ud-)?(i?q\d\w*|b?f16|f32)$", "", n, flags=re.I))


def _superseded(r: dict, others: list) -> bool:
    """Gibt es dieselbe Familie in etwa gleicher Größe schon neuer?"""
    return any(o["group"] and family(o["name"]) == family(r["name"]) and version(o["name"]) > version(r["name"])
               and abs(params_of(o) - params_of(r)) <= 0.15 * params_of(r) for o in others)


def _rated(e: dict, hw: dict, installed: list) -> dict:
    """Bewertung samt Gruppe. Bei installierten Modellen zählt der gemessene Wert statt der Schätzung."""
    r = rate(e, hw)
    key = _norm(e["name"])
    mine = [m for m in installed or [] if key == model_key(m.get("name", ""))]
    measured = max((float(m.get("measured") or 0) for m in mine), default=0.0)
    r.update(installed=bool(mine), measured=bool(measured), score=round(quality(e), 2))
    if measured and r["fit"] != "zu_gross":
        r["tps"] = measured
    r["group"] = group_of(r["tps"]) if r["fit"] != "zu_gross" else None
    return r


def _pick(items: list) -> list:
    """Je Familie nur ein Eintrag (die neueste Version, darin das stärkste Modell), höchstens PER_GROUP."""
    best = {}
    for i in items:
        k = family(i["name"])
        if k not in best or (version(i["name"]), i["score"]) > (version(best[k]["name"]), best[k]["score"]):
            best[k] = i
    return sorted(best.values(), key=lambda i: -i["score"])[:PER_GROUP]


def recommend(hw: dict, cands=None, installed=None) -> dict:
    cands = CATALOG if cands is None else cands
    have = _installed_best(hw, installed)
    rated = [_rated(e, hw, installed) for e in cands]
    # Ist eine Gruppe leer (vor allem auf schwachen Rechnern), hilft die feste Liste mit kleinen Modellen aus.
    filled = {r["group"] for r in rated}
    seen = {r["repo"] for r in rated}
    newest = {}
    for r in rated:
        if r["group"]:
            newest[family(r["name"])] = max(version(r["name"]), newest.get(family(r["name"]), 0.0))
    rated += [r for r in (_rated(e, hw, installed) for e in CATALOG if e["repo"] not in seen)
              if r["group"] and r["group"] not in filled
              and version(r["name"]) >= newest.get(family(r["name"]), 0.0)]      # nichts Älteres, wenn Neueres schon dabei ist
    rated = [r for r in rated if not _superseded(r, rated)]
    items = [i for g in GROUPS for i in _pick([r for r in rated if r["group"] == g])]
    own = [i for i in items if i["repo"] in {e["repo"] for e in cands}] or items     # Ersatzmodelle nur, wenn es sonst nichts gibt
    easy = [i for i in own if i["group"] != "gruendlich"] or own
    best = max(easy, key=lambda i: i["score"], default=None)
    if best:
        best["recommended"] = True           # auch wenn es schon installiert ist: dann ist es eben das passende Modell
    b = budgets(hw)
    return {"items": items, "hidden": 0, "have_best": int(have["best"] * GB), "mode": b["mode"], "budget_gpu": int(b["gpu"]), "budget_mix": int(b["mix"]),
            "have_best_match": bool(best and best.get("installed")),
            "ram_total": (hw.get("ram") or {}).get("total") or 0,
            "low_ram": ((hw.get("ram") or {}).get("total") or 0) < 6 * GB}


def pick_quant(files: list, budget: float, order: list = None):
    """Wählt aus den Dateien eines Repositories die beste Quantisierung, die in budget (Byte) passt.
    Gibt (datei, mmproj_datei_oder_None) zurück oder (None, None)."""
    plain = [f for f in files if not f.get("mmproj")]
    mm = [f for f in files if f.get("mmproj")]
    chosen = None
    for q in order or QUANT_ORDER:
        rx = re.compile(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % q, re.I)
        c = [f for f in plain if rx.search(f["file"]) and f["size"] <= budget]
        if c:
            chosen = max(c, key=lambda f: f["size"] if "UD-" not in f["file"] else f["size"] - 1)
            break
    if not chosen:
        c = [f for f in plain if f["size"] <= budget]
        chosen = max(c, key=lambda f: f["size"]) if c else None
    mmproj = None
    if mm:
        for pref in ("f16", "bf16", "f32"):
            hit = [f for f in mm if pref in f["file"].lower()]
            if hit:
                mmproj = hit[0]
                break
        mmproj = mmproj or mm[0]
    return chosen, mmproj
