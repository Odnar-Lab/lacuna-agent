"""Suche in Dateien. Muster mit Wiederholungen laufen in einem eigenen Prozess: Python gibt beim Suchen die Sperre des
Interpreters nicht frei, ein ungünstiges Muster wie „(a+)+$“ hielte sonst das ganze Programm an und ließe sich nicht abbrechen."""

import json
import os
import re
import subprocess
import sys
import threading
import time

from . import plat

MAX_HITS = 60
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_NESTED = re.compile(r"[*+}]\??\)[*+{]")            # „(a+)+“


def is_simple(pattern: str) -> bool:
    """Ohne Wiederholungen ist der Aufwand linear, dann genügt die Suche im selben Prozess."""
    return not re.search(r"[*+{]|\(\?P=|\\\d", pattern)


def is_risky(pattern: str) -> bool:
    """Kann das Muster auch bei kurzen Texten ausufern? (verschachtelte oder viele Wiederholungen)"""
    return bool(_NESTED.search(pattern)) or len(re.findall(r"[*+]|\{\d*,", pattern)) > 3


def scan(rx, files, read, deadline: float, stop=None) -> tuple:
    """(Treffer, Grund für ein vorzeitiges Ende: "", "limit", "time" oder "stop")"""
    hits = []
    for path in files:
        if time.monotonic() > deadline:
            return hits, "time"
        if stop is not None and stop.is_set():
            return hits, "stop"
        try:
            text = read(path)
        except (OSError, ValueError):
            continue
        for i, line in enumerate(text.splitlines(), 1):
            if rx.search(line):
                hits.append("%s:%d: %s" % (path, i, line.strip()[:200]))
                if len(hits) >= MAX_HITS:
                    return hits, "limit"
    return hits, ""


def scan_apart(pattern: str, files: list, deadline: float, stop=None) -> tuple:
    """Wie scan(), aber in einem eigenen Prozess, der sich jederzeit beenden lässt."""
    proc = subprocess.Popen([sys.executable, "-X", "utf8", "-m", "lacuna.grep"], cwd=ROOT, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **plat.popen_kwargs())
    out, seconds = [], deadline - time.monotonic()
    deadline = time.monotonic() + 20      # Der Start zählt nicht zur Suchzeit: Auf einem ausgelasteten Rechner dauert er Sekunden

    def read() -> None:
        nonlocal deadline
        proc.stdout.readline()            # erste Zeile: Der Prozess ist bereit
        deadline = time.monotonic() + seconds
        out.extend(proc.stdout)
    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    why = ""
    try:
        try:
            proc.stdin.write(json.dumps({"pattern": pattern, "files": files, "seconds": seconds}).encode("ascii"))
            proc.stdin.close()
        except OSError:
            pass
        while proc.poll() is None:
            if stop is not None and stop.is_set():
                why = "stop"
            elif time.monotonic() > deadline + 0.5:
                why = "time"
            if why:
                proc.kill()
                break
            reader.join(0.05)
    finally:
        proc.wait()
        reader.join(5)
        proc.stdout.close()
    rows = [json.loads(x) for x in out if x.endswith(b"\n")]
    return [r["hit"] for r in rows if "hit" in r], why or next((r["why"] for r in rows if "why" in r), "time")


def main() -> None:
    from .tools import read_text
    job = json.load(sys.stdin)
    print("{}", flush=True)
    deadline = time.monotonic() + float(job["seconds"])
    rx, left = re.compile(job["pattern"], re.I), MAX_HITS
    why = ""
    for path in job["files"]:                # je Datei ausgeben: Bei einem Abbruch bleiben die bisherigen Treffer erhalten
        hits, why = scan(rx, [path], read_text, deadline)
        for x in hits[:left]:
            sys.stdout.write(json.dumps({"hit": x}) + "\n")
        sys.stdout.flush()
        left -= len(hits)
        if left <= 0:
            why = "limit"
        if why:
            break
    print(json.dumps({"why": why}))


if __name__ == "__main__":
    main()
