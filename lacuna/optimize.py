"""Automatische Optimierung: findet die schnellste Einstellung für Modell und Gerät.

Vorgehen (wie von Hand erprobt):
1. Basismessung mit allen Experts bzw. Schichten im RAM.
2. Binäre Suche, wie viele Schichten auf die Grafikkarten passen (alle zusammen). Zu viel VRAM lässt die
   Geschwindigkeit einbrechen (Windows lagert aus), das erkennt die Suche an der Messung.
   Dabei bleibt eine Reserve für den Desktop frei. Bei mehreren Karten wird die Suche für die größte allein
   wiederholt. Ist sie etwa gleich schnell, gewinnt sie, und die übrigen bleiben für den Desktop frei.
3. Rechnet der Prozessor mit: Zahl der Threads, Bindung an die schnellen Kerne, eigene Threadzahl fürs Einlesen
   und größere Stapel prüfen. Danach MTP (falls gewünscht) und der Kontext. Nur Änderungen ab 3 % Gewinn zählen.
Ohne Grafikkarte entfällt Schritt 2.
"""

import json
import os
import statistics
import threading
import time
import urllib.request

from . import hw, llama, plat
from .i18n import tr

SENTENCE = "Der Rhein ist einer der längsten Flüsse Europas und prägt seit Jahrhunderten viele Städte. "  # i18n
GIB = 1024 ** 3
SEARCH_CTX = 16384            # Kontext während der Suche nach der besten Schichtverteilung
MAX_AUTO_CTX = 131072         # Obergrenze, wenn der Nutzer keine vorgibt
CTX_STEPS = (32768, 65536, 131072, 262144)
MAX_TRIALS = 44


def _kfmt(n: int) -> str:
    return "%dk" % round(n / 1024) if n >= 1024 else str(n)


class Cancelled(Exception):
    pass


class Optimizer:
    def __init__(self, manager=None):
        self.mgr = manager or llama.MANAGER
        self.state, self.log, self.result, self.error = "idle", [], None, ""
        self.model_id = ""
        self.cancel = threading.Event()
        self.thread = None
        self.lock = threading.Lock()
        self.trials = 0
        self.measure = self._measure      # austauschbar für Tests

    # ------------------------------------------------------------ Steuerung
    def say(self, text: str) -> None:
        self.log.append({"t": time.strftime("%H:%M:%S"), "text": text})

    def status(self) -> dict:
        return {"state": self.state, "log": self.log[-80:], "result": self.result,
                "error": self.error, "trials": self.trials, "model": self.model_id,
                "cancelling": self.state == "running" and self.cancel.is_set()}

    def start(self, model_id: str, ctx: int, reserve_mb: int = 900, try_mtp: bool = False) -> None:
        model = llama.find_model(model_id)
        if not model:
            raise RuntimeError(tr("Modell nicht gefunden."))
        with self.lock:                       # ein Doppelklick darf nicht zwei Läufe starten
            if self.state == "running":
                raise RuntimeError(tr("Die Optimierung läuft bereits."))
            self.state, self.log, self.result, self.error, self.trials = "running", [], None, "", 0
            self.model_id = model_id
            self.cancel.clear()

        def run():
            end = "error"
            try:
                self.result = self.optimize(model, ctx, reserve_mb * 1024 * 1024, try_mtp)
                end = "done"
            except Cancelled:
                end = "cancelled"
                self.say(tr("Abgebrochen. Es wurde nichts gespeichert."))
            except Exception as e:      # noqa: BLE001
                self.error = str(e)
                self.say(tr("Fehler: {0}", e))
            finally:
                try:
                    if self.cancel.is_set():
                        self.mgr.kill()       # falls er erst nach dem Klick gestartet ist
                    self.mgr.stop()
                finally:                      # erst melden, wenn der Server aus ist: Sonst beendete dieses stop() einen neu gestarteten
                    self.state = end

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()

    def stop(self) -> None:
        """Bricht sofort ab: Der Server wird mitten in der Messung beendet, statt deren Ende abzuwarten (das können Minuten sein)."""
        if self.state != "running":      # sonst träfe es ein Modell, das gerade für einen Chat läuft
            return
        self.cancel.set()
        self.mgr.kill()

    # ------------------------------------------------------------ Messung
    def _request(self, reps: int, max_tokens: int) -> dict:
        prompt = "[%s] %s\n%s" % (time.time_ns(), tr(SENTENCE) * reps, tr("Fasse den Text in wenigen Sätzen zusammen."))
        body = json.dumps({"model": "lokal", "temperature": 0, "max_tokens": max_tokens, "cache_prompt": False,
                           "messages": [{"role": "user", "content": prompt}]}).encode()
        req = urllib.request.Request(self.mgr.base_url() + "/chat/completions", data=body,
                                     headers={"Content-Type": "application/json", **self.mgr.auth()})
        with urllib.request.urlopen(req, timeout=900) as r:
            data = json.load(r)
        t = data.get("timings") or {}
        return {"gen": float(t.get("predicted_per_second") or 0), "pp": float(t.get("prompt_per_second") or 0)}

    def _measure(self, model: dict, prof: dict) -> dict:
        try:
            self.mgr.start(model["id"], prof)
            self.mgr.wait_ready(900, self.cancel)
        except RuntimeError as e:
            if self.cancel.is_set():
                raise Cancelled()
            return {"ok": False, "error": str(e).splitlines()[0][:200]}
        try:
            self._request(8, 8)                      # Aufwärmen: Experts in den RAM holen
            runs = [self._request(60, 96) for _ in range(3)]
        except Exception as e:      # noqa: BLE001
            return {"ok": False, "error": tr("Messung fehlgeschlagen: {0}", e)}
        if self.cancel.is_set():
            raise Cancelled()
        g = hw.gpu(fresh=True) or {}
        return {"ok": True, "gen": statistics.median(r["gen"] for r in runs),      # Median: ein Ausreißer zählt nicht
                "pp": statistics.median(r["pp"] for r in runs), "vram": llama.used_memory(),
                "throttle": bool(g.get("clock_max")) and g.get("clock", 0) < 0.55 * g["clock_max"]}

    # ------------------------------------------------------------ Ablauf
    def trial(self, model: dict, prof: dict, label: str, total: int, reserve: int) -> dict:
        if self.cancel.is_set():
            raise Cancelled()
        self.trials += 1
        self.say(tr("Test {0}: {1}", self.trials, label))
        res = self.measure(model, prof)
        if self.cancel.is_set():
            raise Cancelled()
        if not res["ok"]:
            res.update(good=False)
            self.say("   ✗ %s" % res["error"])
            return res
        res["good"] = res["vram"] <= total - reserve
        nums = ("%.1f" % res["gen"], "%.0f" % res["pp"], "%.1f" % (res["vram"] / GIB))
        if res["good"]:
            self.say(tr("   ✓ {0} Token/s beim Schreiben, {1} beim Einlesen, VRAM {2} GB", *nums))
        else:
            self.say(tr("   ✗ {0} Token/s beim Schreiben, {1} beim Einlesen, VRAM {2} GB (zu wenig Reserve)", *nums))
        return res

    def optimize(self, model: dict, ctx: int, reserve: int, try_mtp: bool) -> dict:
        devs = llama.devices()
        if self.cancel.is_set():
            raise Cancelled()
        own = llama.cards(devs)
        apple = plat.is_apple_silicon()
        g = None if apple else hw.combine(own) if devs else hw.graphics()
        if hw.power()["ac"] is False:
            raise RuntimeError(tr("Bitte das Netzteil anschließen: Im Akkubetrieb sind die Messungen nicht aussagekräftig."))
        if self.mgr.status()["state"] == "extern":
            raise RuntimeError(tr("Auf dem Port läuft ein fremder llama-Server. Bitte beenden und neu starten."))
        self.mgr.stop()
        total, size = g["total"] if g else 0, model["size"]
        if not total:
            reserve = 0
        blocks = model["blocks"] or 40
        moe = model["experts"] > 0
        # ctx ist die Obergrenze (0 = automatisch bis höchstens 128k). Die Schichtsuche läuft mit
        # einem mittleren Kontext, danach wird der Kontext so weit erhöht, wie Speicher und Tempo es zulassen.
        cap = int(ctx or 0) or MAX_AUTO_CTX
        if model.get("ctx_train"):
            cap = min(cap, int(model["ctx_train"]))
        cap = max(2048, cap)
        ctx = min(cap, SEARCH_CTX)
        base = llama.profile_for(model)      # eigene Werte wie Temperatur und Zusatzparameter bleiben erhalten
        cpu = hw.cpu()
        only = ",".join(d["id"] for d in own) if own and len(own) < len(devs) else ""
        base.update(ctx=ctx, ngl=99, ncmoe=0, mtp=False, threads=max(1, cpu["perf"]), threads_batch=0, pin=False, device=only)
        self.say(tr("Prozessor: {0} schnelle Kerne, {1} Kerne und {2} Threads insgesamt.", cpu["perf"], cpu["physical"], cpu["logical"]))
        if apple:
            self.say(tr("Apple-Chip: Die Grafikeinheit nutzt den Arbeitsspeicher, alle Schichten laufen auf ihr."))
        elif g:
            dev = (g["name"], "%.1f" % (total / GIB), "%.1f" % (size / GIB), blocks)
            if moe:
                self.say(tr("Gerät: {0} mit {1} GB VRAM, Modell {2} GB (Mixture-of-Experts, {3} Schichten).", *dev))
            else:
                self.say(tr("Gerät: {0} mit {1} GB VRAM, Modell {2} GB ({3} Schichten).", *dev))
        else:
            self.say(tr("Keine Grafikkarte nutzbar: Es wird nur der Prozessor eingestellt."))
            base.update(ngl=0)

        def prof_for(x: int) -> dict:        # x = Schichten (Experts) auf der GPU
            p = dict(base)
            if moe:
                p["ncmoe"] = blocks - x
            else:
                p["ngl"] = x
            return p

        def label(x: int) -> str:
            return tr("Experts von {0} Schichten im RAM", blocks - x) if moe else tr("{0} von {1} Schichten auf der GPU", x, blocks)

        def search(room: float, extra: float):
            """Beste Zahl von Schichten auf den Grafikkarten. room: deren Speicher, extra: Belegung der übrigen Karten."""
            best, x_best, ref, base_gen = None, 0, 0.0, None
            overhead = 1.4 * GIB + ctx / 65536 * 1.2 * GIB
            per_layer = size * (0.92 if moe else 1.0) / blocks
            fixed = 0.08 * size if moe else 0
            est = int((room - reserve - overhead - fixed) / per_layer)
            est = max(1, min(blocks, est))
            if size * 1.1 + 0.6 * GIB < room - reserve:       # passt voraussichtlich komplett
                full = self.trial(model, prof_for(blocks), label(blocks), room + extra, reserve)
                if full["good"]:
                    best, x_best = full, blocks
            if best is None:
                first = self.trials
                lo, hi = 0, blocks + 1
                if moe:
                    b = self.trial(model, prof_for(0), tr("{0} (Basismessung)", label(0)), room + extra, reserve)
                    if not b["ok"]:
                        raise RuntimeError(tr("Das Modell lässt sich nicht laden: {0}", b["error"]))
                    best, x_best, ref, base_gen = b, 0, b["gen"], b["gen"]
                x = max(lo + 1, min(hi - 1, est))
                seen = [(0, best["vram"])] if best else []      # (Schichten, belegter Speicher) der gelungenen Tests
                while hi - lo > 1 and self.trials - first < 9:
                    r = self.trial(model, prof_for(x), label(x), room + extra, reserve)
                    if r["good"] and r["gen"] >= 0.9 * max(ref, r["gen"] if best is None else best["gen"]):
                        lo = x
                        seen.append((x, r["vram"]))
                        ref = max(ref, r["gen"])
                        if best is None or r["gen"] >= best["gen"] * 0.99:
                            best, x_best = r, x
                    else:
                        hi = x
                    x = (lo + hi) // 2
                    if hi > blocks and len(seen) > 1 and seen[-1][1] > seen[-2][1]:
                        # Noch keine Obergrenze gefunden: aus dem Speicher je Schicht hochrechnen statt weit darüber zu springen.
                        # Ein überfüllter Grafikspeicher kostet sonst Minuten je Test.
                        (x0, v0), (x1, v1) = seen[-2:]
                        guess = lo + int((room + extra - reserve - v1) / ((v1 - v0) / (x1 - x0)))
                        x = max(lo + 1, min(blocks, guess))
                if best is None:
                    raise RuntimeError(tr("Das Modell passt in dieser Größe nicht auf das Gerät. "
                                       "Ein kleineres Modell oder kleinerer Kontext hilft."))
            return best, x_best, base_gen

        base_gen = None
        if not g:
            x_best = blocks if apple else 0
            prof = dict(base)
            best = self.trial(model, prof, tr("Ausgangswerte"), total, reserve)
            if not best["ok"]:
                raise RuntimeError(tr("Das Modell lässt sich nicht laden: {0}", best["error"]))
            base_gen = best["gen"]
        else:
            big = max(own, key=lambda d: d["total"]) if len(own) > 1 else None
            others = 0
            if big:      # was die übrigen Karten schon belegen (Desktop), zählt nicht gegen die große
                idle = list((hw.gpu(fresh=True) or {}).get("cards") or [])
                mine = next((c for c in idle if c["name"] == big["name"]), None)
                others = sum(c.get("used", 0) for c in idle if c is not mine)
            best, x_best, base_gen = search(total, 0)
            if big:
                self.say(tr("Zum Vergleich: nur die größte Grafikkarte ({0}).", big["name"]))
                base["device"] = big["id"]
                try:
                    alone, x_alone, _ = search(big["total"], others)
                except RuntimeError:
                    alone = None
                if alone and alone["gen"] >= best["gen"] * 0.97:
                    best, x_best, total, g = alone, x_alone, big["total"] + others, big
                    self.say(tr("→ Eine Karte genügt. Die übrigen bleiben für den Desktop frei."))
                else:
                    base["device"] = only
                    self.say(tr("→ Alle Karten zusammen sind schneller."))
            prof = prof_for(x_best)
            self.say(tr("→ Beste Verteilung: {0}.", label(x_best)))

        def attempt(change: dict, text: str, key: str = "gen") -> None:
            """Übernimmt die Änderung, wenn „key“ (Schreiben oder Einlesen) mindestens 3 % schneller wird."""
            nonlocal best, prof
            if all(prof.get(k) == v for k, v in change.items()) or self.trials >= MAX_TRIALS:
                return
            p = dict(prof, **change)
            r = self.trial(model, p, text, total, reserve)
            # Das Schreiben schwankt von Messung zu Messung um etwa 5 %. Ein klarer Gewinn beim Einlesen darf daran nicht scheitern.
            keep = 0.93 if key == "pp" and r["good"] and r["pp"] > best["pp"] * 1.1 else 0.97
            if r["good"] and r[key] > best[key] * 1.03 and r["gen"] >= best["gen"] * keep:
                best, prof = r, p

        on_cpu = not g and not apple or bool(g) and ((blocks - x_best > 0) if moe else (x_best < blocks))
        if on_cpu or apple:
            fast, every = max(1, cpu["perf"]), max(1, cpu["physical"])
            if llama.pin_mask(fast):
                attempt({"pin": True}, tr("Threads fest an die schnellen Kerne gebunden"))
            for th in sorted({fast - 2, (fast + every) // 2, every} - {fast}):
                if th >= 2:
                    attempt({"threads": th, "pin": prof["pin"] and th <= fast}, tr("{0} CPU-Threads (bisher {1})", th, prof["threads"]))
            for th in sorted({every, max(1, cpu["logical"])} - {prof["threads"]}):
                attempt({"threads_batch": th}, tr("{0} Threads nur zum Einlesen", th), "pp")
        if not prof["ubatch"]:
            attempt({"batch": 2048, "ubatch": 1024}, tr("Größere Stapel beim Einlesen"), "pp")
        if try_mtp and model.get("nextn", 0) > 0:
            attempt({"mtp": True, "mtp_n": 1}, tr("MTP mit 1 Entwurfs-Token"))

        # Kontext erhöhen: größter Wert, der mit Reserve in den VRAM passt und das Tempo kaum senkt.
        ref_gen = best["gen"]
        cands = [c for c in CTX_STEPS if ctx < c <= cap]
        if cap > ctx and cap not in cands and cap not in CTX_STEPS:
            cands.append(cap)
        for c in sorted(cands):
            if self.trials >= MAX_TRIALS:
                self.say(tr("Weitere Kontext-Tests übersprungen (Testlimit erreicht)."))
                break
            ok = None
            tries = [prof]
            if moe:                                   # notfalls bis zu 2 Schichten mehr in den RAM schieben
                tries += [dict(prof, ncmoe=min(blocks, prof["ncmoe"] + k)) for k in (1, 2) if prof["ncmoe"] + k <= blocks]
            elif prof["ngl"] < 99:
                tries += [dict(prof, ngl=max(0, prof["ngl"] - k)) for k in (1, 2) if prof["ngl"] - k >= 0]
            for p0 in tries:
                p = dict(p0, ctx=c)
                if p0 is prof:
                    lbl = tr("Kontext {0}", _kfmt(c))
                else:
                    lbl = tr("Kontext {0}, dafür {1} Schichten weniger auf der GPU", _kfmt(c),
                             abs((p0["ncmoe"] - prof["ncmoe"]) if moe else (prof["ngl"] - p0["ngl"])))
                r = self.trial(model, p, lbl, total, reserve)
                if r["good"] and r["gen"] >= 0.9 * ref_gen:
                    ok = (r, p)
                    break
            if not ok:
                self.say(tr("→ Größerer Kontext lohnt sich nicht (Speicher oder Tempo). Es bleibt bei {0}.", _kfmt(prof["ctx"])))
                break
            best, prof = ok
        ctx = prof["ctx"]
        self.say(tr("→ Kontext: {0} Token.", _kfmt(ctx)))

        info = {"gen": round(best["gen"], 1), "pp": round(best["pp"]), "vram": best["vram"],
                "baseline_gen": round(base_gen, 1) if base_gen else None, "ctx": ctx, "gpu": g["name"] if g else cpu["name"], "date": time.strftime("%Y-%m-%d"),
                "reserve_mb": reserve // (1024 * 1024), "throttle": bool(best.get("throttle"))}
        llama.save_profile(model["id"], prof, info)
        if base_gen:
            self.say(tr("Fertig: {0} Token/s beim Schreiben (Basis {1}, {2} %), VRAM {3} GB. Profil gespeichert.",
                        "%.1f" % best["gen"], "%.1f" % base_gen, "%+.0f" % ((best["gen"] / base_gen - 1) * 100),
                        "%.1f" % (best["vram"] / GIB)))
        else:
            self.say(tr("Fertig: {0} Token/s beim Schreiben, VRAM {1} GB. Profil gespeichert.",
                        "%.1f" % best["gen"], "%.1f" % (best["vram"] / GIB)))
        if best.get("throttle") or best["gen"] < 4:
            self.say(tr("Hinweis: Sehr niedrige Werte deuten auf Drosselung hin. Bitte mit dem Original-Netzteil statt am USB-C-Dock messen."))
        return {"profile": prof, "info": info}


OPTIMIZER = Optimizer()
