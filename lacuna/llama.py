"""llama.cpp-Verwaltung: Modelle finden, GGUF lesen, Profile, Server starten und stoppen."""

import atexit
import ctypes
import glob
import json
import math
import os
import re
import secrets
import shlex
import shutil
import struct
import subprocess
import threading
import time
import urllib.error
import urllib.request

from . import hw, plat, store
from .i18n import tr

NOWIN = plat.NOWIN
LOG_PATH = os.path.join(store.APPDIR, "llama-server.log")
PID_PATH = os.path.join(store.APPDIR, "llama-server.pid")    # damit ein übrig gebliebener Server später beendet werden kann


# ---------------------------------------------------------------- GGUF lesen

_FMT = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?",
        10: "<Q", 11: "<q", 12: "<d"}


def _rd(f, fmt):
    return struct.unpack(fmt, f.read(struct.calcsize(fmt)))[0]


def _text(f) -> str:
    n = _rd(f, "<Q")
    if n > 16_000_000:                     # eine beschädigte oder präparierte Datei darf nicht den Arbeitsspeicher füllen
        raise ValueError("unsinnige Länge")
    return f.read(n).decode("utf-8", "replace")


def _skip_str(f):
    f.seek(_rd(f, "<Q"), 1)


def _val(f, t):
    if t in _FMT:
        return _rd(f, _FMT[t])
    if t == 8:
        return _text(f)
    if t == 9:
        et, n = _rd(f, "<I"), _rd(f, "<Q")
        if et in _FMT:
            f.seek(n * struct.calcsize(_FMT[et]), 1)
        elif et == 8:
            for _ in range(n):
                _skip_str(f)
        else:
            for _ in range(n):
                _val(f, et)
        return None
    raise ValueError("unbekannter GGUF-Typ %d" % t)


def read_gguf_meta(path: str) -> dict:
    """Liest die Kopfdaten (ohne die großen Tokenizer-Listen)."""
    meta = {}
    try:
        with open(path, "rb") as f:
            if f.read(4) != b"GGUF":
                return {}
            _rd(f, "<I")
            _rd(f, "<Q")
            n = _rd(f, "<Q")
            for _ in range(n):
                key = _text(f)
                if key.startswith("tokenizer."):
                    break
                meta[key] = _val(f, _rd(f, "<I"))
    except (OSError, ValueError, OverflowError, RecursionError, struct.error):
        pass
    return meta


_info_cache = {}


def model_info(path: str) -> dict:
    st = os.stat(path)
    key = (path, st.st_mtime_ns, st.st_size)
    if key in _info_cache:
        return _info_cache[key]
    meta = read_gguf_meta(path)
    arch = str(meta.get("general.architecture", ""))

    def g(name):
        v = meta.get(f"{arch}.{name}")
        return v if isinstance(v, (int, float)) and math.isfinite(v) and abs(v) < 2 ** 40 else 0

    info = {"arch": arch, "label": str(meta.get("general.name") or os.path.basename(path)),
            "blocks": int(g("block_count")), "ctx_train": int(g("context_length")),
            "experts": int(g("expert_count")), "experts_used": int(g("expert_used_count")),
            "nextn": int(g("nextn_predict_layers"))}
    _info_cache[key] = info
    return info


# ---------------------------------------------------------------- Modelle suchen

_SHARD = re.compile(r"-(\d{5})-of-(\d{5})\.gguf$", re.I)


def model_dirs() -> list:
    cfg = store.get()["llama"]
    dirs = [d for d in cfg["models_dirs"] if d]
    dirs += [os.path.join(os.path.expanduser("~"), ".lmstudio", "models"),   # Modelle von LM Studio mitnutzen
             download_dir()]
    seen, out = set(), []
    for d in dirs:
        k = os.path.normcase(os.path.abspath(d))
        if k not in seen and os.path.isdir(d):
            seen.add(k)
            out.append(os.path.abspath(d))
    return out


def download_dir() -> str:
    return store.get()["llama"]["download_dir"] or os.path.join(plat.user_dir(), "Modelle")


def _best_mmproj(folder: str):
    cands = [os.path.join(folder, n) for n in os.listdir(folder)
             if n.lower().endswith(".gguf") and "mmproj" in n.lower()]
    if not cands:
        return None
    for pref in ("f16", "bf16", "f32"):
        for c in sorted(cands):
            if pref in os.path.basename(c).lower():
                return c
    return sorted(cands)[0]


def companion_files(path: str) -> list:
    """Zusatzdatei „ple-<Modellname>.gguf“ (zum Beispiel das n-Gramm-Embedding bei Qwen4), die llama.cpp mit --shard braucht."""
    folder, name = os.path.split(path)
    base = _SHARD.sub(".gguf", name)
    cand = os.path.join(folder, "ple-" + base)
    return [cand] if os.path.isfile(cand) else []


def _describe(root: str, folder: str, name: str):
    """Angaben zu einer Modelldatei oder None, wenn sie kein eigenes Modell ist (Bild-Datei, Zusatzdatei, weiterer Teil)."""
    low = name.lower()
    if not low.endswith(".gguf") or "mmproj" in low or low.startswith("ple-"):
        return None
    m = _SHARD.search(name)
    if m and int(m.group(1)) != 1:
        return None
    path = os.path.join(folder, name)
    try:
        parts, extra = shard_parts(path), companion_files(path)
        return {"id": path, "path": path, "name": name, "repo": os.path.relpath(folder, root).replace("\\", "/"),
                "size": sum(os.path.getsize(p) for p in parts + extra),
                "mmproj": _best_mmproj(folder), "shards_extra": extra,
                "missing_parts": max(0, int(m.group(2)) - len(parts)) if m else 0, **model_info(path)}
    except OSError:      # gerade gelöscht oder eine Verknüpfung, deren Ziel verschoben wurde
        return None


def scan_models() -> list:
    found = {}
    count = 0
    for root in model_dirs():
        for cur, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            count += len(files)
            if count > 20000:
                break
            for n in files:
                m = _describe(root, cur, n)
                if m:
                    found[os.path.normcase(m["path"])] = m
    return sorted(found.values(), key=lambda m: m["name"].lower())


def shard_parts(path: str) -> list:
    """Alle Teile eines mehrteiligen Modells (…-00001-of-00004.gguf usw.); bei einteiligen Modellen nur die Datei selbst."""
    sh = _SHARD.search(path)
    if not sh:
        return [path]
    pattern = glob.escape(path[:sh.start()]) + "-*-of-%s.gguf" % sh.group(2)
    return sorted(glob.glob(pattern)) or [path]


def model_files(m: dict) -> list:
    """Alle Dateien, die zu einem Modell gehören (bei mehrteiligen Modellen alle Teile)."""
    return shard_parts(m["path"])


def delete_model(model_id: str) -> dict:
    """Löscht ein Modell von der Festplatte (endgültig). Nur Dateien in den bekannten Modellordnern.
    Die Bild-Datei (mmproj) wird nur mitgelöscht, wenn im Ordner kein anderes Modell mehr liegt."""
    m = find_model(model_id)
    if not m:
        raise RuntimeError(tr("Modell nicht gefunden"))
    if MANAGER.status().get("model_id") == m["id"] and MANAGER.status().get("state") in ("ready", "loading"):
        raise RuntimeError(tr("Das Modell läuft gerade. Bitte zuerst den Modellserver stoppen."))
    roots = [os.path.realpath(d) for d in model_dirs()]
    folder = os.path.dirname(m["path"])
    files = model_files(m) + list(m.get("shards_extra") or [])
    others = [x for x in scan_models() if os.path.dirname(x["path"]) == folder and x["id"] != m["id"]]
    if not others and m.get("mmproj"):
        files.append(m["mmproj"])
    def inside(rf: str, r: str) -> bool:
        try:
            return os.path.commonpath([os.path.normcase(rf), os.path.normcase(r)]) == os.path.normcase(r) and rf != r
        except ValueError:          # anderes Laufwerk
            return False

    # Erst alles prüfen, dann löschen: Es darf nie ein halb gelöschtes Modell zurückbleiben.
    checked = []
    for f in files:
        rf = os.path.realpath(f)
        if not any(inside(rf, r) for r in roots):
            raise RuntimeError(tr("Die Datei liegt nicht in einem Modellordner und wird nicht gelöscht."))
        if not rf.lower().endswith(".gguf"):
            raise RuntimeError(tr("Nur .gguf-Dateien werden gelöscht."))
        checked.append(rf)
    freed, removed = 0, 0
    for rf in checked:
        try:
            size = os.path.getsize(rf)
            os.remove(rf)
            freed += size
            removed += 1
        except FileNotFoundError:
            pass
    try:
        if not os.listdir(folder) and os.path.realpath(folder) not in roots:
            os.rmdir(folder)       # leeren Modellordner aufräumen
    except OSError:
        pass
    return {"removed": removed, "freed": freed}


def find_model(model_id: str):
    if not model_id:
        return None
    if os.path.isabs(model_id) and os.path.normpath(model_id) == model_id and os.path.isfile(model_id):
        folder, name = os.path.split(model_id)      # Normalfall: Der Pfad ist bekannt, die Ordner müssen nicht durchsucht werden
        for root in model_dirs():
            rel = os.path.relpath(folder, root) if folder[:2].lower() == root[:2].lower() else ".."
            if rel == "." or not any(p.startswith(".") for p in rel.split(os.sep)):
                return _describe(root, folder, name)
    models = scan_models()
    for m in models:
        if m["id"] == model_id:
            return m
    for m in models:
        if m["name"] == model_id:
            return m
    return None


# ---------------------------------------------------------------- Profile

PROFILE_KEYS = ("ctx", "ngl", "ncmoe", "threads", "np", "flash", "kv", "mtp", "mtp_n",
                "mmproj", "temp", "batch", "ubatch", "extra", "threads_batch", "device", "pin")


_devices = (0.0, "", [])
_devices_lock = threading.Lock()      # gleichzeitige Anfragen teilen sich eine Abfrage, sie dauert beim ersten Mal Sekunden
_DEVICE_LINE = re.compile(r"^\s+([A-Za-z]+\d+):\s+(.*?)\s+\((\d+) MiB, (\d+) MiB free\)", re.M)


def parse_devices(text: str) -> list:
    """Ausgabe von „llama-server --list-devices“: die Rechengeräte, die dieses llama.cpp wirklich nutzen kann."""
    mib = 1024 * 1024
    return [{"id": i, "name": n, "total": int(t) * mib, "free": int(f) * mib, "integrated": hw.is_integrated(n)}
            for i, n, t, f in _DEVICE_LINE.findall(text)]


def devices() -> list:
    """Grafikgeräte aus Sicht von llama.cpp, 60 s zwischengespeichert. Leer ohne llama.cpp oder ohne passendes Gerät."""
    global _devices
    exe = find_exe()
    if not exe:
        return []
    with _devices_lock:
        if exe == _devices[1] and time.time() - _devices[0] < 60:
            return _devices[2]
        _code, out = hw.run([exe, "--list-devices"], 60)
        _devices = (time.time(), exe, parse_devices(out))
        return _devices[2]


def devices_cached() -> list:
    """Für die Oberfläche: sofort den letzten Stand liefern und einen veralteten nebenher erneuern."""
    at, exe, found = _devices
    if not exe or exe != find_exe():
        return devices()
    if time.time() - at >= 60 and not _devices_lock.locked():
        threading.Thread(target=devices, daemon=True).start()
    return found


def used_memory() -> int:
    """Belegter Grafikspeicher aller Karten. NVIDIA und AMD unter Linux melden ihn selbst, sonst zählt die Angabe von llama.cpp."""
    global _devices
    nv, other = hw.gpu(fresh=True) or {}, hw.other_cards()
    if plat.IS_LINUX and other or not other:
        return nv.get("used", 0) + sum(c["used"] for c in other)
    _devices = (0.0, "", [])      # frisch messen
    seen = {c["name"] for c in nv.get("cards") or []}
    return nv.get("used", 0) + sum(max(0, d["total"] - d["free"]) for d in cards(devices()) if d["name"] not in seen)


def cards(devs: list) -> list:
    """Geräte mit eigenem Speicher: nur auf sie werden Schichten verteilt."""
    return [d for d in devs if not d["integrated"]]


def default_profile(model: dict) -> dict:
    devs = devices()
    own = cards(devs)
    found = None if devs else hw.graphics()      # ohne llama.cpp (noch) zählt, was das Betriebssystem meldet
    vram = sum(d["total"] for d in own) if devs else found["total"] if found else 0
    # Ist auch die Grafikeinheit des Prozessors sichtbar, muss llama.cpp die echten Karten ausdrücklich genannt bekommen
    only = ",".join(d["id"] for d in own) if own and len(own) < len(devs) else ""
    cores = max(1, hw.cpu()["perf"])      # bei Hybrid-CPUs nur die schnellen Kerne
    ctx = 32768
    if model.get("ctx_train"):
        ctx = min(ctx, model["ctx_train"])
    p = {"ctx": ctx, "ngl": 99, "ncmoe": 0, "threads": cores, "np": 1, "flash": True,
         "kv": "f16", "mtp": False, "mtp_n": 1, "mmproj": False, "temp": 0.7,
         "batch": 0, "ubatch": 0, "extra": "",
         "threads_batch": 0, "device": only, "pin": False}
    if plat.is_apple_silicon():
        pass                                                # Metal: alle Schichten auf die GPU, Speicher wird geteilt
    elif vram:
        budget = vram - 1.6 * 1024 ** 3        # Platz für KV-Cache und Rechenpuffer
        size = model["size"]
        if size > budget:
            if model.get("experts") and model.get("blocks"):
                share = max(0.0, budget / size)
                p["ncmoe"] = min(model["blocks"], max(0, int(model["blocks"] * (1 - share * 0.9))))
            elif model.get("blocks"):
                p["ngl"] = max(0, int(model["blocks"] * budget / size))
    else:
        p["ngl"] = 0
    return p


def profile_for(model: dict) -> dict:
    default = default_profile(model)
    p = dict(default)
    saved = store.get()["llama"]["profiles"].get(model["id"], {})
    p.update({k: v for k, v in saved.items() if k in PROFILE_KEYS})
    if saved.get("device"):      # Grafikkarte ausgebaut oder andere llama.cpp-Variante: Der Server startete sonst nicht
        known = {d["id"] for d in devices()}
        if not set(p["device"].split(",")) <= known:
            p["device"] = default["device"]
    return p


def save_profile(model_id: str, profile: dict, optimized: dict = None) -> None:
    def fn(cfg):
        entry = {k: v for k, v in profile.items() if k in PROFILE_KEYS}
        old = cfg["llama"]["profiles"].get(model_id, {})
        if optimized is not None:
            entry["optimized"] = optimized
        elif "optimized" in old:
            entry["optimized"] = old["optimized"]
        cfg["llama"]["profiles"][model_id] = entry
    store.update(fn)


def pin_mask(threads: int) -> str:
    """Kernmaske für die schnellen Kerne (hexadezimal), leer wenn nicht genug davon da sind oder alle gleich schnell sind."""
    fast = hw.cpu().get("fast") or []
    if not fast or threads > len(fast):
        return ""
    return "%x" % sum(1 << i for i in fast[:threads])


def build_cmd(exe: str, model: dict, p: dict, port: int, idle: int) -> list:
    cmd = [exe, "-m", model["path"], "-c", str(int(p["ctx"])), "-ngl", str(int(p["ngl"])),
           "-fa", "on" if p["flash"] else "off", "-t", str(int(p["threads"])),
           "-np", str(int(p["np"])), "--jinja", "--alias", "lokal",
           "--host", "127.0.0.1", "--port", str(port)]
    for extra in model.get("shards_extra") or []:
        cmd += ["--shard", extra]
    if p["ncmoe"] > 0:
        cmd += ["-ncmoe", str(int(p["ncmoe"]))]
    if p["mmproj"] and model.get("mmproj"):
        cmd += ["--mmproj", model["mmproj"], "--no-mmproj-offload"]
    if p["mtp"]:
        cmd += ["--spec-type", "draft-mtp", "--spec-draft-n-max", str(int(p["mtp_n"]))]
    if p["kv"] and p["kv"] != "f16":
        cmd += ["-ctk", p["kv"], "-ctv", p["kv"]]
    if p["batch"]:
        cmd += ["-b", str(int(p["batch"]))]
    if p["ubatch"]:
        cmd += ["-ub", str(int(p["ubatch"]))]
    if p["temp"] is not None:
        cmd += ["--temp", str(p["temp"])]
    if p.get("threads_batch"):
        cmd += ["-tb", str(int(p["threads_batch"]))]
    if p.get("device"):
        cmd += ["--device", p["device"]]
    if p.get("pin"):
        mask = pin_mask(int(p["threads"]))
        if mask:
            cmd += ["--cpu-mask", mask, "--cpu-strict", "1"]
    if idle > 0:
        cmd += ["--sleep-idle-seconds", str(int(idle))]
    if "--cache-reuse" not in (p["extra"] or ""):
        cmd += ["--cache-reuse", "256"]      # gleiche Textblöcke im Prompt aus dem Cache nehmen, auch wenn davor etwas verschoben wurde
    if p["extra"]:
        # Unter Windows bleiben Rückwärtsstriche erhalten, dafür müssen die Anführungszeichen selbst entfernt werden.
        cmd += [a[1:-1] if plat.IS_WIN and len(a) > 1 and a[0] == a[-1] and a[0] in "\"'" else a
                for a in shlex.split(p["extra"], posix=not plat.IS_WIN)]
    return cmd


# ---------------------------------------------------------------- Server

_exe_cache = (0.0, None, "")


def find_exe() -> str:
    """Programmdatei von llama-server. Kurz gemerkt, denn die Oberfläche fragt den Status alle paar Sekunden ab."""
    global _exe_cache
    cfg = store.get()["llama"]["server_exe"]
    if cfg == _exe_cache[1] and time.monotonic() - _exe_cache[0] < 10 and os.path.isfile(_exe_cache[2]):
        return _exe_cache[2]
    exe = _search_exe(cfg)
    _exe_cache = (time.monotonic(), cfg, exe)
    return exe


def _search_exe(cfg: str) -> str:
    cands = [cfg, shutil.which("llama-server") or ""]
    if plat.IS_WIN:
        cands.append(os.path.expandvars(r"%LOCALAPPDATA%\Programs\llama.cpp\llama-server.exe"))
    else:
        cands += ["/opt/homebrew/bin/llama-server", "/usr/local/bin/llama-server", "/usr/bin/llama-server",
                  os.path.expanduser("~/.local/bin/llama-server")]
    for cur, _d, files in os.walk(os.path.join(store.APPDIR, "llama.cpp")):      # von Lacuna Agent installiert
        if plat.SERVER_NAME in files:
            cands.insert(1, os.path.join(cur, plat.SERVER_NAME))
    for c in cands:
        if c and os.path.isfile(c) and (plat.IS_WIN or os.access(c, os.X_OK)):
            return c
    return ""


def _make_job():
    """Windows-Jobobjekt: llama-server endet automatisch mit dieser App. (Andere Systeme: Beenden über atexit und Signalhandler.)"""
    if not plat.IS_WIN:
        return None
    try:
        from ctypes import wintypes

        class Basic(ctypes.Structure):
            _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("LimitFlags", wintypes.DWORD),
                        ("c", ctypes.c_size_t), ("d", ctypes.c_size_t), ("e", wintypes.DWORD),
                        ("f", ctypes.c_size_t), ("g", wintypes.DWORD), ("h", wintypes.DWORD)]

        class Io(ctypes.Structure):
            _fields_ = [(n, ctypes.c_uint64) for n in "abcdef"]

        class Ext(ctypes.Structure):
            _fields_ = [("Basic", Basic), ("Io", Io), ("a", ctypes.c_size_t), ("b", ctypes.c_size_t),
                        ("c", ctypes.c_size_t), ("d", ctypes.c_size_t)]

        k = ctypes.windll.kernel32
        k.CreateJobObjectW.restype = ctypes.c_void_p
        k.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        job = k.CreateJobObjectW(None, None)
        info = Ext()
        info.Basic.LimitFlags = 0x2000   # KILL_ON_JOB_CLOSE
        k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
        return job
    except Exception:
        return None


class Manager:
    def __init__(self):
        self.proc = None
        self.model_id = None
        self.profile = None
        self.error = ""
        self.lock = threading.RLock()
        self._probe = (0.0, None)
        self._seen = (0.0, None, None)          # letzte Antwort des Servers für die Oberfläche: (Zeit, Prozess und Port, Ergebnis)
        self._looking = threading.Lock()
        self.key = secrets.token_hex(24)     # Zugangsschlüssel des eigenen llama-server: Webseiten im Browser kennen ihn nicht
        self._job = _make_job()
        atexit.register(self.stop)          # normales Beenden (macOS und Linux): Server mitbeenden

    def port(self) -> int:
        return store.get()["llama"]["port"]

    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port()}/v1"

    def auth(self) -> dict:
        """Kopfzeile für Anfragen an den lokalen Server. (Ein fremder Server ohne Schlüssel ignoriert sie.)"""
        return {"Authorization": "Bearer " + self.key}

    def _health(self):
        # Windows braucht etwa 2 s, um eine Verbindung zu einem geschlossenen Port abzulehnen.
        # Ein laufender Server antwortet auf Loopback sofort, daher reicht ohne eigenen Prozess ein kurzes Limit.
        own = bool(self.proc and self.proc.poll() is None)
        timeout = 5 if own else 0.4
        if not own and time.time() - self._probe[0] < 3:      # Ergebnis ohne eigenen Prozess kurz merken
            return self._probe[1]
        res = self._probe_health(timeout)
        if not own:
            self._probe = (time.time(), res)
        return res

    def _probe_health(self, timeout):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port()}/health", timeout=timeout) as r:
                return "ok" if r.status == 200 else "loading"
        except urllib.error.HTTPError as e:
            return "loading" if e.code == 503 else None
        except (OSError, ValueError):
            return None

    def log_tail(self, n=12) -> str:
        try:
            with open(LOG_PATH, "rb") as f:
                f.seek(max(0, os.path.getsize(LOG_PATH) - 8000))
                return "\n".join(f.read().decode("utf-8", "replace").splitlines()[-n:])
        except OSError:
            return ""

    @staticmethod
    def explain(log: str) -> str:
        """Verständlicher Hinweis zu bekannten Ladefehlern (steht vor dem Protokoll)."""
        if re.search(r"tensor '[^']+' not found|check_tensor_dims|wrong number of tensors", log):
            return "\n" + tr("Ursache: Die Modelldatei passt nicht zu dem, was llama.cpp für diese Modellart erwartet (es fehlen Gewichte). "
                              "Das liegt an der Datei, nicht an Lacuna Agent, meist bei veränderten Community-Modellen oder fehlerhaft umgewandelten Dateien. "
                              "Versuche eine andere Quantisierung oder ein anderes Repository desselben Modells.")
        if re.search(r"unknown model architecture", log):
            return "\n" + tr("Ursache: Diese Modellart kennt die installierte llama.cpp-Version noch nicht. Unter „Modelle“ llama.cpp aktualisieren.")
        if re.search(r"out of memory|failed to allocate|cudaMalloc failed", log, re.I):
            return "\n" + tr("Ursache: Der Speicher reicht nicht. Kleineres Modell, kleinere Kontextgröße oder mehr Experten im Arbeitsspeicher wählen.")
        return ""

    def status(self) -> dict:
        with self.lock:
            if self.proc and self.proc.poll() is not None:
                code = self.proc.returncode
                # Beenden nach der Leerlaufzeit ist kein Fehler
                self.error = "" if code == 0 else tr("llama-server wurde beendet (Code {0}).", code) + self.explain(self.log_tail())
                self.proc, self.model_id = None, None
            h = self._health()
            self._seen = (time.time(), self._key(), h)
            return self._state(h)

    def _key(self) -> tuple:
        proc = self.proc
        return (proc.pid if proc else 0, self.port())

    def _state(self, h) -> dict:
        if self.proc:
            state = "ready" if h == "ok" else "loading"
        elif h:
            state = "extern"
        else:
            state = "error" if self.error else "stopped"
        return {"state": state, "model_id": self.model_id, "error": self.error, "has_log": bool(self.error) and os.path.exists(LOG_PATH),
                "port": self.port(), "exe": find_exe(), "profile": self.profile}

    def _look(self, key: tuple) -> None:
        if not self._looking.acquire(blocking=False):
            return
        try:
            res = self._probe_health(5 if key[0] else 0.4)
            if res is None and key[0] and self._seen[1:] == (key, "ok"):
                res = "ok"                      # beschäftigt, aber am Leben: nicht auf „lädt“ zurückspringen
            self._seen = (time.time(), key, res)
        finally:
            self._looking.release()

    def view(self) -> dict:
        """Status für die Oberfläche: wartet nie auf den Modellserver und nie auf die Sperre. Gezeigt wird die letzte
        Antwort, eine ältere als 2 s wird nebenher erneuert. Abläufe, die den genauen Stand brauchen, nutzen status()."""
        proc = self.proc
        if proc and proc.poll() is not None:
            return self.status()                # Server hat sich beendet: sofort aufräumen und Fehler melden
        key = self._key()
        at, seen, h = self._seen
        if seen != key:
            h = None
        if (seen != key or time.time() - at > 2) and not self._looking.locked():
            threading.Thread(target=self._look, args=(key,), daemon=True).start()
        return self._state(h)

    def start(self, model_id: str, profile: dict = None, vision: bool = False) -> None:
        with self.lock:
            self.stop()
            exe = find_exe()
            if not exe:
                raise RuntimeError(tr("llama-server wurde nicht gefunden. Unter „Modelle“ kann llama.cpp installiert werden."))
            model = find_model(model_id)
            if not model:
                raise RuntimeError(tr("Modell nicht gefunden: {0}", model_id))
            if self._health():
                raise RuntimeError(tr("Auf Port {0} läuft bereits ein anderer Server. Beende ihn oder ändere den Port.", self.port()))
            if model.get("missing_parts"):
                raise RuntimeError(tr("Das Modell ist unvollständig: {0} Teil(e) fehlen noch. Läuft der Download noch? Sonst die fehlenden Teile erneut laden.", model["missing_parts"]))
            prof = profile or profile_for(model)
            if vision and model.get("mmproj"):          # Bildverständnis: Bild-Projektor des Modells mitladen
                prof = dict(prof, mmproj=True)
            cmd = build_cmd(exe, model, prof, self.port(), store.get()["llama"]["idle_seconds"])
            os.makedirs(store.APPDIR, exist_ok=True)
            env = plat.server_env(exe, {"LLAMA_API_KEY": self.key})
            with open(LOG_PATH, "wb") as log:      # der Server behält seine eigene Kopie der offenen Datei
                log.write((" ".join(cmd) + "\n").encode("utf-8", "replace"))
                log.flush()
                self.proc = subprocess.Popen(cmd, cwd=os.path.dirname(exe), stdout=log, stderr=subprocess.STDOUT,
                                             stdin=subprocess.DEVNULL, env=env,
                                             **plat.popen_kwargs(own_group=True))
            if self._job:
                try:
                    ctypes.windll.kernel32.AssignProcessToJobObject(self._job, ctypes.c_void_p(self.proc._handle))
                except Exception:
                    pass
            self.model_id, self.profile, self.error = model["id"], prof, ""
            self._probe = (0.0, None)
            try:
                with open(PID_PATH, "w") as f:
                    f.write(str(self.proc.pid))
            except OSError:
                pass

    def stop(self) -> None:
        with self.lock:
            p, self.proc = self.proc, None
            if p and p.poll() is None:
                p.terminate()
                try:
                    p.wait(15)
                except subprocess.TimeoutExpired:
                    p.kill()
                    try:
                        p.wait(5)
                    except subprocess.TimeoutExpired:
                        pass
            elif not p:
                self._kill_leftover()
            self.model_id = None          # auch wenn der Server sich schon selbst beendet hatte
            try:
                os.remove(PID_PATH)
            except OSError:
                pass

    def kill(self) -> None:
        """Beendet den eigenen Server sofort und wartet auf nichts, auch nicht auf die Sperre: Sie kann gerade ein Start halten.
        Eine laufende Anfrage bricht damit ab. Aufräumen übernimmt danach stop()."""
        p = self.proc
        if p and p.poll() is None:
            try:
                p.kill()
            except OSError:      # hat sich im selben Moment selbst beendet
                pass

    def _kill_leftover(self) -> None:
        """Server, den ein früherer (abgestürzter) Lacuna Agent gestartet hat: nur beenden, wenn es wirklich llama-server ist."""
        try:
            with open(PID_PATH) as f:
                pid = int(f.read().strip())
        except (OSError, ValueError):
            return
        if pid > 0 and plat.process_name(pid).lower().startswith("llama-server"):
            plat.kill_pid(pid)

    def wait_ready(self, timeout=900, cancel=None) -> None:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if cancel is not None and cancel.is_set():
                raise RuntimeError(tr("Abgebrochen"))
            st = self.status()
            if st["state"] == "ready":
                return
            if st["state"] in ("error", "stopped"):
                raise RuntimeError((st["error"] or tr("llama-server ist nicht gestartet")) + " " + tr("Details: Modelle → Lokaler Modellserver → „Protokoll zeigen“."))
            time.sleep(0.25)
        raise RuntimeError(tr("Zeitüberschreitung beim Laden des Modells"))

    def warm_up(self) -> None:
        """Holt die Teile des Modells mit einer längeren Anfrage in den Arbeitsspeicher. Sonst dauert die erste echte Anfrage Minuten."""
        text = ("Das ist ein Aufwärmtext für das lokale Sprachmodell. Er enthält Sätze über Technik, Natur, Geschichte, "
                "Mathematik, Code und Alltag. ") * 120
        body = json.dumps({"model": "lokal", "max_tokens": 1, "cache_prompt": False,
                           "messages": [{"role": "user", "content": text}]}).encode()
        req = urllib.request.Request(self.base_url() + "/chat/completions", data=body,
                                     headers={"Content-Type": "application/json", **self.auth()})
        try:
            with urllib.request.urlopen(req, timeout=900) as r:
                r.read()
        except (OSError, ValueError):
            pass

    def preload(self) -> None:
        """Beim Start von Lacuna Agent: das eingestellte Modell laden und aufwärmen. Läuft schon ein Server (auch ein fremder), geschieht nichts."""
        mid = str(store.get()["llama"].get("preload_model") or "")
        try:
            if not plat.IS_WIN:      # nach einem Absturz kann der alte Server weiterlaufen (Windows beendet ihn selbst)
                self._kill_leftover()
            if not mid:
                return
            if self.status()["state"] != "stopped":
                return
            model = find_model(mid)
            if not model:
                return
            vision = any(a.get("vision") and (find_model(a.get("model") or "") or {}).get("id") == model["id"]
                         for a in store.get()["agents"])
            self.ensure(model["id"], vision=vision)
            self.warm_up()
        except Exception:      # noqa: BLE001 - ein Fehler beim Vorladen darf den Start nie stören; der Server startet dann erst bei Bedarf
            pass

    def ensure(self, model_id: str, cancel=None, vision: bool = False) -> None:
        """Stellt sicher, dass das Modell läuft (startet bzw. wechselt bei Bedarf, auch wenn Bildverständnis fehlt)."""
        with self.lock:
            st = self.status()
            if st["state"] == "extern":
                return
            running = st["state"] in ("ready", "loading") and (not model_id or st["model_id"] == model_id)
            if running and vision and not (self.profile or {}).get("mmproj"):
                m = find_model(model_id)
                running = not (m and m.get("mmproj"))      # läuft ohne Bild-Projektor, obwohl einer vorhanden ist: neu starten
            if not running:
                if not model_id:
                    raise RuntimeError(tr("Für diesen Agenten ist kein lokales Modell gewählt."))
                self.start(model_id, vision=vision)
        self.wait_ready(cancel=cancel)


MANAGER = Manager()
